const { app, BrowserWindow, dialog, ipcMain, Menu, session, shell } = require('electron');
const { spawn } = require('node:child_process');
const { randomBytes } = require('node:crypto');
const fs = require('node:fs/promises');
const path = require('node:path');
const { createInterface } = require('node:readline');
const updates = require('./updates.cjs');

const smoke = process.argv.includes('--pixnix-smoke');
const runtime = path.join(app.isPackaged ? process.resourcesPath : __dirname, 'runtime');
const key = randomBytes(32).toString('hex');
let child, origin, main, quitting = false, updating = false, installing = false;
app.setName('Pixnix');
if (smoke) {
  const temp = require('node:fs').mkdtempSync(path.join(app.getPath('temp'), 'pixnix-test-'));
  app.setPath('userData', temp);
  app.setPath('sessionData', temp);
}
const profile = path.join(app.getPath('userData'), 'library');
const version = app.getVersion();
app.commandLine.appendSwitch('disable-background-networking');
app.commandLine.appendSwitch('disable-component-update');

function startService() {
  const python = path.join(runtime, 'python', process.platform === 'win32' ? 'python.exe' : 'bin/python3.12');
  child = spawn(python, ['-I','-B','-X','utf8',path.join(runtime,'desktop','serve.py'),profile], {
    cwd:runtime, windowsHide:true, stdio:['pipe','pipe','pipe'],
  });
  child.stderr.on('data', data => { if (smoke) process.stderr.write(data); });
  child.stdin.on('error', () => {});
  child.stdin.write(key + '\n');
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(Error('timeout')), 90000);
    child.once('error', reject);
    child.once('exit', () => {
      clearTimeout(timer);
      if (!origin) reject(Error('startup'));
      else if (!quitting) {
        if (!smoke) dialog.showErrorBox('Pixnix', '本机服务意外停止，请重新打开应用。');
        app.exit(1);
      }
    });
    const lines = createInterface({input:child.stdout});
    lines.once('line', line => {
      clearTimeout(timer);
      try {
        const {port} = JSON.parse(line);
        if (!Number.isInteger(port) || port < 1024 || port > 65535) throw Error('invalid port');
        resolve(`http://127.0.0.1:${port}`);
      } catch (e) { reject(e); }
    });
  });
}

async function stopService() {
  if (!child?.pid || child.exitCode !== null || child.signalCode !== null) return;
  await new Promise(resolve => {
    const timer = setTimeout(() => child.kill(), 12000);
    child.once('exit', () => {clearTimeout(timer);resolve();});
    child.stdin.end();
  });
}

function local(url) {
  try { const u = new URL(url); return u.protocol === 'http:' && u.origin === origin; }
  catch { return false; }
}
function outside(url) {
  try {
    const u = new URL(url);
    if (['https:', 'http:'].includes(u.protocol) && !u.username && !u.password && !local(url))
      shell.openExternal(u.href).catch(() => {});
  } catch { /* Never delegate arbitrary schemes to the OS. */ }
}
function windowFor(url, primary = false) {
  const win = new BrowserWindow({ width:1380, height:900, minWidth:620, minHeight:460,
    show:false, autoHideMenuBar:true, title:'Pixnix', icon:path.join(runtime,'icon.png'),
    webPreferences:{sandbox:true,contextIsolation:true,nodeIntegration:false,webviewTag:false,
      ...(primary ? {preload:path.join(__dirname,'preload.cjs'),additionalArguments:[`--pixnix-version=${version}`]} : {})},
  });
  win.webContents.setWindowOpenHandler(({url}) => {
    if (local(url)) {
      if (/^\/api\/docs\/[^/]+\/file$/.test(new URL(url).pathname)) win.webContents.downloadURL(url);
      else windowFor(url);
    } else outside(url);
    return {action:'deny'};
  });
  win.webContents.on('will-navigate', (event, dest) => {
    if (!local(dest) || (primary && new URL(dest).pathname !== '/')) {
      event.preventDefault();
      if (local(dest)) win.webContents.downloadURL(dest); else outside(dest);
    }
  });
  win.webContents.on('will-redirect', (event, dest) => { if (!local(dest)) event.preventDefault(); });
  win.once('ready-to-show', () => win.show());
  win.loadURL(url).catch(() => { if (primary && !quitting) app.exit(1); });
  return win;
}

async function hasJobs() {
  const r = await fetch(origin + '/api/jobs', {redirect:'error',signal:AbortSignal.timeout(5000),
    headers:{'X-Pixnix-Session':key}});
  if (!r.ok) throw Error('jobs');
  return (await r.json()).some(x => ['running','queued','stopping'].includes(x.state));
}
async function confirm(message, detail, accept) {
  const result = await dialog.showMessageBox(main, {type:'question',buttons:['取消',accept],
    defaultId:0,cancelId:0,title:'Pixnix',message,detail});
  return result.response === 1;
}
async function update(event) {
  if (!main || main.isDestroyed() || event.sender !== main.webContents ||
      event.senderFrame !== main.webContents.mainFrame || !local(event.senderFrame.url) ||
      new URL(event.senderFrame.url).pathname !== '/') throw Error('Invalid sender');
  if (updating) return '正在处理更新，请稍候。';
  updating = true;
  try {
    const {platform,arch} = process;
    const format = platform === 'linux' ? await updates.linuxFormat(process.resourcesPath) : undefined;
    const item = await updates.check(version, platform, arch, fetch, format);
    if (item === undefined) return 'GitHub 暂未提供稳定版。';
    if (!item) return `当前已是最新稳定版 · ${version}`;
    const file = await updates.approvedDownload(item, app.getPath('temp'), confirm, value => {
      if (!event.sender.isDestroyed()) event.sender.send('pixnix:progress', value);
    });
    if (!file) return '已取消下载。';
    if (event.sender.isDestroyed()) return '已关闭更新窗口。';
    if (format === 'deb' || format === 'arch') {
      // Only the system package manager may replace files in /opt.
      const manager = format === 'deb' ? 'apt install' : 'pacman -U';
      shell.showItemInFolder(file);
      return `SHA-256 校验通过。请保存并退出 Pixnix，在下载目录运行 sudo ${manager} ./${item.name}`;
    }
    if (platform === 'linux') await fs.chmod(file, 0o755);
    if (await hasJobs()) {
      shell.showItemInFolder(file);
      return '已校验安装包。请在后台任务结束后退出并安装。';
    }
    const image = platform === 'linux' && process.env.APPIMAGE;
    if (platform === 'linux' && !image) {
      shell.showItemInFolder(file);return '已下载 AppImage，退出后可手动替换。';
    }
    if (!(await confirm('下载完成，校验通过', '请先保存所有窗口中的笔记和编辑。升级不替换文献库。' +
        (image ? '将替换当前 AppImage 并重启。' : '将退出应用并启动系统安装程序，请按提示完成安装。'),
        image ? '替换并重启' : '退出并安装'))) {
      shell.showItemInFolder(file); return '未安装。已在文件管理器中显示安装包。';
    }
    if (await hasJobs()) {shell.showItemInFolder(file);return '有后台任务运行中，请完成后再升级。';}
    await updates.verify(file, item);
    if (image) {
      await updates.installImage(file, image, item);
      app.relaunch({execPath:image,args:[]});
    } else {
      installing = true;
      // The installer needs the bundled Python executable unlocked on Windows.
      quitting = true;
      for (const win of BrowserWindow.getAllWindows()) win.hide();
      await stopService();
      const error = await shell.openPath(file);
      if (error) {shell.showItemInFolder(file);dialog.showErrorBox('Pixnix','无法自动启动安装程序，请手动打开已下载的安装包。');}
      app.exit(0);
    }
    app.quit();
    return '正在更新。';
  } catch {
    if (installing) { dialog.showErrorBox('Pixnix','启动安装失败，请重新打开应用。');app.exit(1); }
    return '更新未完成。请检查 GitHub 连接、磁盘权限和安装包完整性后重试。';
  } finally { updating = false; }
}

async function launch() {
  await app.whenReady();
  origin = await startService();
  const ses = session.defaultSession;
  ses.setPermissionRequestHandler((_wc,_permission,done) => done(false));
  ses.setPermissionCheckHandler(() => false);
  ses.webRequest.onBeforeSendHeaders((details, done) => {
    if (local(details.url)) details.requestHeaders['X-Pixnix-Session'] = key;
    else if (/^https?:/.test(details.url)) return done({cancel:true});
    done({requestHeaders:details.requestHeaders});
  });
  ipcMain.handle('pixnix:check',update);
  if (process.platform !== 'darwin') Menu.setApplicationMenu(null);
  main = windowFor(origin + '/',true);
  // Reference links open independent readers. Do not lose their unsaved edits
  // or stop their server when the library window closes first.
  app.on('window-all-closed', () => app.quit());
  if (smoke) {
    const wc = main.webContents;
    await new Promise(resolve => wc.once('did-finish-load',resolve));
    const ok = await wc.executeJavaScript(`(async () => {
      for(let i=0;i<150 && !document.querySelector('.library');i++) await new Promise(r=>setTimeout(r,100));
      document.querySelector('[title="设置"]')?.click();
      await new Promise(r=>setTimeout(r,350));
      const prefs=await (await fetch('/api/settings')).json();
      return !prefs.configured && !prefs.hasKey && document.body.innerText.includes('检查更新') &&
        typeof window.require==='undefined' && window.pixnixDesktop?.version;
    })()`);
    if (ok !== version || !main.isVisible()) throw Error('Desktop UI smoke failed');
    if (await hasJobs()) throw Error('Unexpected jobs in smoke profile');
    const reader = windowFor(origin + '/#/library');
    await new Promise(resolve => reader.webContents.once('did-finish-load',resolve));
    main.close();
    const stillOpen = await reader.webContents.executeJavaScript('fetch("/api/papers").then(r=>r.ok)');
    if (!stillOpen || quitting) throw Error('Closing the library also closed a reader');
    const format = process.platform === 'linux' ? await updates.linuxFormat(process.resourcesPath) : '';
    console.log('PIXNIX_DESKTOP_OK',version,process.platform,process.arch,format);
    app.quit();
  }
}
app.on('before-quit', e => {
  if (quitting) return;
  e.preventDefault();quitting = true;
  stopService().finally(() => app.exit(0));
});
if (!app.requestSingleInstanceLock()) app.exit(0);
else {
  app.on('second-instance', () => {
    if (!origin || quitting) return;
    if (!main || main.isDestroyed()) main = windowFor(origin + '/', true);
    main.show();main.focus();
  });
  launch().catch(async e => {
    quitting = true;
    if (smoke) console.error(e); else dialog.showErrorBox('Pixnix','无法打开本机文献库。请检查磁盘空间、文件权限和自定义目录。');
    await stopService();app.exit(1);
  });
}
