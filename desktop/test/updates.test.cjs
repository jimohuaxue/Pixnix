const test = require('node:test');
const assert = require('node:assert/strict');
const { createHash } = require('node:crypto');
const fs = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const { selectUpdate, download, check, approvedDownload, installImage, allowedRedirect } = require('../updates.cjs');

const payload = Buffer.from('local test payload');
const digest = 'sha256:' + createHash('sha256').update(payload).digest('hex');
function release(name = 'Pixnix-linux-x64.AppImage') {
  return { tag_name: 'v1.10.0', draft: false, prerelease: false, assets: [{
    name, digest, state: 'uploaded', size: payload.length,
    browser_download_url: `https://github.com/jimohuaxue/Pixnix/releases/download/v1.10.0/${name}`,
  }] };
}
const select = data => selectUpdate(data, '1.6.1', 'linux', 'x64');

test('system installs keep their package format and never fall back to AppImage', async t => {
  const {linuxFormat} = require('../updates.cjs');
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), 'pixnix-format-'));
  t.after(() => fs.rm(dir, { recursive: true, force: true }));
  assert.equal(await linuxFormat(dir), 'appimage');
  for (const [format, name] of [['deb','Pixnix-linux-x64.deb'], ['arch','Pixnix-linux-x64.pkg.tar.zst']]) {
    await fs.writeFile(path.join(dir, 'linux-format'), format + '\n');
    assert.equal(await linuxFormat(dir), format);
    const data = release();
    data.assets.push(release(name).assets[0]);
    const item = await check('1.7.0', 'linux', 'x64', async () => Response.json(data), format);
    assert.equal(item.name, name);
    assert.throws(() => selectUpdate(release(), '1.7.0', 'linux', 'x64', format));
    assert.throws(() => selectUpdate(data, '1.7.0', 'linux', 'arm64', format));
    data.assets.push(data.assets[1]);
    assert.throws(() => selectUpdate(data, '1.7.0', 'linux', 'x64', format));
  }
  await fs.writeFile(path.join(dir, 'linux-format'), 'other');
  await assert.rejects(linuxFormat(dir));
});

test('no stable release is distinct from a network error', async () => {
  assert.equal(await check('1.7.0','linux','x64', async () => new Response(null, {status:404})), undefined);
  await assert.rejects(check('1.7.0','linux','x64', async () => new Response(null, {status:403})));
});

test('stable releases only, numeric ordering, strict repository and architecture', () => {
  for (const [os, cpu, file] of [['darwin', 'arm64', 'Pixnix-mac-arm64.pkg'], ['darwin', 'x64', 'Pixnix-mac-x64.pkg'],
    ['win32', 'x64', 'Pixnix-windows-x64.exe'], ['linux', 'x64', 'Pixnix-linux-x64.AppImage']]) {
    assert.equal(selectUpdate(release(file), '1.9.99', os, cpu).name, file);
  }
  for (const v of ['1.10.0', '2.0.0']) assert.equal(selectUpdate(release(), v, 'linux', 'x64'), null);
  for (const patch of [{ prerelease: true }, { draft: true }, { tag_name: 'v2.0.0-rc' }, { tag_name: 'v2.0.0/other' }]) {
    assert.throws(() => select({ ...release(), ...patch }));
  }
  for (const patch of [{ size: -1 }, { size: 8e9 }, { digest: null }, { state: 'new' },
    { browser_download_url: 'https://github.com/other/repo' }]) {
    const data = release();Object.assign(data.assets[0], patch);assert.throws(() => select(data));
  }
  assert.throws(() => select(release('Pixnix-mac-x64.pkg')));
  assert.throws(() => selectUpdate(release(), '1.0.0', 'linux', 'arm64'));
  for (const url of ['http://release-assets.githubusercontent.com/abc', 'https://example.org/',
    'https://github.com@somewhere.invalid/a', 'https://release-assets.githubusercontent.com.fake.org/']) assert.equal(allowedRedirect(url), false);
});

test('no requests before explicit check and no download after decline', async () => {
  const calls = [];
  const fetcher = async url => { calls.push(url);return Response.json(release()); };
  assert.equal(calls.length, 0);
  const item = await check('1.0.0', 'linux', 'x64', fetcher);
  assert.equal(item.version, '1.10.0');
  let asked = false;
  const result = await approvedDownload(item, os.tmpdir(), async (message, detail) => {
    assert.match(message, /1\.10\.0/);
    assert.match(detail, /Pixnix-linux-x64\.AppImage/);
    asked = true;
    return false;
  }, () => assert.fail('unexpected progress'), fetcher);
  assert.ok(asked);
  assert.equal(result, null);
  assert.deepEqual(calls, ['https://api.github.com/repos/jimohuaxue/Pixnix/releases/latest']);
});

test('verify size and digest before replacing AppImage; never clobber on failure', async t => {
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), 'px-test-'));
  t.after(() => fs.rm(dir, {recursive:true,force:true}));
  const item = select(release());
  const active = path.join(dir, 'current.AppImage');await fs.writeFile(active, 'old');
  for (const bad of [payload.subarray(1), Buffer.concat([payload,payload]), Buffer.alloc(payload.length)]) {
    await assert.rejects(download(item,dir,async () => new Response(bad)));
    assert.deepEqual(await fs.readdir(dir), ['current.AppImage']);
  }
  const file = await download(item,dir,async () => new Response(payload));
  assert.deepEqual(await fs.readFile(file),payload);
  assert.equal(await fs.readFile(active,'utf8'),'old');
  if (process.platform !== 'win32') {
    await installImage(file,active,item);
    assert.deepEqual(await fs.readFile(active),payload);
    assert.ok((await fs.stat(active)).mode & 0o100);
    await fs.writeFile(file,'bad');
    await assert.rejects(installImage(file,active,item));
    assert.deepEqual(await fs.readFile(active),payload);
  }
});
