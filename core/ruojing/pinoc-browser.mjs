// Loaded only for the PINOC bridge. Leave browser selection to mcp-remote when Chrome is absent.
import { spawn } from 'node:child_process'
import { existsSync } from 'node:fs'
import * as nodeModule from 'node:module'
import path from 'node:path'

const chrome = [process.env.LOCALAPPDATA, process.env.ProgramFiles, process.env['ProgramFiles(x86)']]
  .filter(Boolean)
  .map(directory => path.join(directory, 'Google', 'Chrome', 'Application', 'chrome.exe'))
  .find(existsSync)

if (process.platform === 'win32' && chrome && nodeModule.registerHooks) {
  nodeModule.registerHooks({
    resolve(specifier, context, nextResolve) {
      if (specifier === 'open' && context.parentURL?.includes('/node_modules/mcp-remote/dist/')) {
        return { url: import.meta.url, shortCircuit: true }
      }
      return nextResolve(specifier, context)
    },
  })
}

export default function openPinocAuthorization(url) {
  const target = new URL(url)
  if (target.origin !== 'https://auth.viggle.ai' || target.pathname !== '/oauth/authorize') {
    throw new Error('Unexpected PINOC authorization URL')
  }
  const browser = spawn(chrome, ['--new-tab', target.href], { detached: true, stdio: 'ignore' })
  browser.on('spawn', () => browser.unref())
  return browser
}
