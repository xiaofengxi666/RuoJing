'use strict'

const { contextBridge, ipcRenderer } = require('electron')

// Sandboxed preload: ask the main process for the core URL synchronously so it is
// available before any page script runs.
const connection = process.isMainFrame ? ipcRenderer.sendSync('ruojing:get-connection') : {}

contextBridge.exposeInMainWorld('ruojing', {
  coreUrl: connection.coreUrl,
  authToken: connection.authToken,
  platform: process.platform,
  openPath: (p) => ipcRenderer.invoke('ruojing:open-path', String(p)),
  selectDirectory: (defaultPath = '') => ipcRenderer.invoke('ruojing:select-directory', String(defaultPath)),
})
