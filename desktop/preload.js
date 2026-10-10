'use strict'

const { contextBridge, ipcRenderer } = require('electron')

// Sandboxed preload: ask the main process for the core URL synchronously so it is
// available before any page script runs.
const coreUrl = ipcRenderer.sendSync('ruojing:get-core-url')

contextBridge.exposeInMainWorld('ruojing', {
  coreUrl,
  platform: process.platform,
  openPath: (p) => ipcRenderer.invoke('ruojing:open-path', String(p)),
})
