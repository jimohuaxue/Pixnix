const { contextBridge, ipcRenderer } = require('electron');

// A single operation. The main process supplies the target, asks for native
// confirmation, controls installation and never exposes the session secret.
contextBridge.exposeInMainWorld('pixnixDesktop', {
  version: process.argv.find(s => s.startsWith('--pixnix-version='))?.split('=')[1],
  check: () => ipcRenderer.invoke('pixnix:check'),
  onProgress: fn => {
    const handle = (_, value) => fn(value);
    ipcRenderer.on('pixnix:progress', handle);
    return () => ipcRenderer.off('pixnix:progress', handle);
  },
});
