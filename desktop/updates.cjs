// The renderer gets no URL, file path or general-purpose IPC. Trust GitHub's
// release API over TLS, not arbitrary links or checksums in release notes.
const { createHash } = require('node:crypto');
const fs = require('node:fs/promises');
const { createReadStream, createWriteStream, constants } = require('node:fs');
const { pipeline } = require('node:stream/promises');
const { Readable, Transform } = require('node:stream');
const path = require('node:path');

const repo = 'jimohuaxue/Pixnix';
const endpoint = `https://api.github.com/repos/${repo}/releases/latest`;
const targets = {
  'darwin-arm64': 'Pixnix-mac-arm64.pkg',
  'darwin-x64': 'Pixnix-mac-x64.pkg',
  'win32-x64': 'Pixnix-windows-x64.exe',
  'linux-x64': 'Pixnix-linux-x64.AppImage',
  'linux-x64-deb': 'Pixnix-linux-x64.deb',
  'linux-x64-arch': 'Pixnix-linux-x64.pkg.tar.zst',
};
// Read the marker from the installed resources, never guess from the host OS:
// a user may run an AppImage on the same machine as a system package.
async function linuxFormat(resources) {
  let format;
  try { format = (await fs.readFile(path.join(resources, 'linux-format'), 'utf8')).trim(); }
  catch (e) { if (e.code === 'ENOENT') return 'appimage'; throw e; }
  if (format !== 'deb' && format !== 'arch') throw Error('未知的 Linux 安装格式');
  return format;
}
const version = /^(0|[1-9]\d{0,7})\.(0|[1-9]\d{0,7})\.(0|[1-9]\d{0,7})$/;
function selectUpdate(data, current, platform, arch, format = 'appimage') {
  const next = data.tag_name?.slice(1);
  if (data.draft !== false || data.prerelease !== false || !data.tag_name?.startsWith('v') ||
      !version.test(next) || !version.test(current)) throw Error('无效的稳定版');
  const parts = current.split('.').map(Number);
  if (!(next.split('.').map((n,i) => Number(n)-parts[i]).find(Boolean) > 0)) return null;
  const suffix = platform === 'linux' && format !== 'appimage' ? `-${format}` : '';
  const name = targets[`${platform}-${arch}${suffix}`];
  const url = `https://github.com/${repo}/releases/download/v${next}/${name}`;
  const candidates = data.assets.filter(a => a.name === name);
  const asset = candidates[0];
  if (!name || candidates.length !== 1 || asset.state !== 'uploaded' || asset.browser_download_url !== url ||
      !Number.isSafeInteger(asset.size) || asset.size < 1 || asset.size > 1024 ** 3 ||
      !/^sha256:[0-9a-f]{64}$/.test(asset.digest)) throw Error('缺少可核验的安装包');
  return Object.freeze({ version: next, current, name, url, size: asset.size, digest: asset.digest });
}

async function check(current, platform, arch, fetcher = fetch, format) {
  const response = await fetcher(endpoint, { redirect: 'error', signal: AbortSignal.timeout(20000),
    headers: { Accept: 'application/vnd.github+json', 'User-Agent': 'Pixnix-Desktop' } });
  if (response.status === 404) return undefined;
  if (!response.ok) throw Error('无法获取版本');
  return selectUpdate(await response.json(), current, platform, arch, format);
}

function allowedRedirect(location) {
  const u = new URL(location);
  return u.protocol === 'https:' && !u.username && !u.password && !u.port &&
    ['release-assets.githubusercontent.com', 'objects.githubusercontent.com', 'github-releases.githubusercontent.com'].includes(u.hostname);
}

async function verify(file, item) {
  const stat = await fs.lstat(file);
  if (!stat.isFile() || stat.size !== item.size) throw Error('安装包大小不符');
  const hash = createHash('sha256');
  for await (const chunk of createReadStream(file)) hash.update(chunk);
  if (`sha256:${hash.digest('hex')}` !== item.digest) throw Error('安装包校验失败');
}

async function approvedDownload(item, directory, confirm, progress, fetcher = fetch) {
  const size = (item.size / 1048576).toFixed(1);
  const detail = `当前版本 ${item.current} · ${size} MiB\n从 GitHub 下载 ${item.name}，并校验 SHA-256。`;
  if (!(await confirm(`发现新版本 ${item.version}`, detail, '确认下载'))) return null;
  return download(item, directory, fetcher, progress);
}

async function download(item, directory, fetcher = fetch, progress = () => {}) {
  const signal = AbortSignal.timeout(15 * 60 * 1000);
  const options = { signal, redirect: 'manual', headers: { 'User-Agent': 'Pixnix-Desktop' } };
  let response = await fetcher(item.url, options);
  if ([302, 303, 307, 308].includes(response.status)) {
    const next = response.headers.get('location');
    await response.body?.cancel();
    if (!next || !allowedRedirect(next)) throw Error('不可信的下载地址');
    response = await fetcher(next, options);
  }
  if (response.status !== 200 || !response.body) throw Error('无法下载更新');
  const folder = await fs.mkdtemp(path.join(directory, 'pixnix-'));
  const file = path.join(folder, item.name);
  let bytes = 0, percent = -1;
  try {
    const meter = new Transform({ transform(chunk, enc, done) {
      bytes += chunk.length;
      if (bytes > item.size) return done(Error('安装包过大'));
      const value = Math.floor(100 * bytes / item.size);
      if (value !== percent) progress(percent = value);
      done(null, chunk);
    }});
    await pipeline(Readable.fromWeb(response.body), meter, createWriteStream(file, { flags:'wx', mode:0o600 }), {signal});
    await verify(file, item);
    return file;
  } catch (e) {
    await fs.rm(folder, {recursive:true,force:true});
    throw e;
  }
}

async function installImage(file, active, item) {
  if (!path.isAbsolute(active) || !active.endsWith('.AppImage') || !(await fs.lstat(active)).isFile())
    throw Error('请手动安装 AppImage');
  // Stage on the same filesystem as the old image. A failed copy or check
  // cannot damage the executable currently in use, even on a full disk.
  const stage = await fs.mkdtemp(path.join(path.dirname(active), '.pixnix-'));
  try {
    const candidate = path.join(stage, item.name);
    await fs.copyFile(file, candidate, constants.COPYFILE_EXCL);
    await verify(candidate, item);
    await fs.chmod(candidate, 0o755);
    await fs.rename(candidate, active);
  } finally { await fs.rm(stage, {recursive:true,force:true}); }
}
module.exports = { selectUpdate, check, approvedDownload, download, installImage, verify, allowedRedirect, targets, linuxFormat };
