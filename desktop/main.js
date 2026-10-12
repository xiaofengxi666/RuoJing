// 若境 desktop shell: starts the Python core, waits for it, then shows the web UI.
'use strict'

const { app, BrowserWindow, dialog, ipcMain, shell, Menu } = require('electron')
const { spawn, spawnSync } = require('child_process')
const path = require('path')
const net = require('net')
const fs = require('fs')
const { randomBytes } = require('crypto')
const connectionPolicy = require('./connection-policy')

const IS_WIN = process.platform === 'win32'
const DEV_URL = process.env.RUOJING_DEV_URL || ''
// Use an already running core instead of spawning one (e.g. `uvicorn --reload` during development).
const EXTERNAL_CORE = (process.env.RUOJING_CORE_URL || '').replace(/\/+$/, '')
const HEALTH_TIMEOUT_MS = 30_000
const STDERR_TAIL = 60

let mainWindow = null
let coreProc = null
let coreBase = ''
let coreUrlForRenderer = ''
let authToken = ''
const coreLog = []

if (!app.requestSingleInstanceLock()) {
  app.quit()
} else {
  app.on('second-instance', () => {
    if (!mainWindow) return
    if (mainWindow.isMinimized()) mainWindow.restore()
    mainWindow.focus()
  })
  app.whenReady().then(main)
}

// ---------- paths ----------

function coreDir() {
  return app.isPackaged ? path.join(process.resourcesPath, 'core') : path.join(__dirname, '..', 'core')
}

/** 安装包内置的 Python（scripts/prepare-python.mjs 生成）；开发时使用 desktop/python-runtime。 */
function bundledPython() {
  const dir = app.isPackaged ? path.join(process.resourcesPath, 'python') : path.join(__dirname, 'python-runtime')
  const exe = path.join(dir, IS_WIN ? 'python.exe' : 'python3')
  return fs.existsSync(exe) ? exe : null
}

function webDistDir() {
  return app.isPackaged ? path.join(process.resourcesPath, 'web', 'dist') : path.join(__dirname, '..', 'web', 'dist')
}

// ---------- core process ----------

function findFreePort() {
  return new Promise((resolve, reject) => {
    const srv = net.createServer()
    srv.unref()
    srv.on('error', reject)
    srv.listen(0, '127.0.0.1', () => {
      const { port } = srv.address()
      srv.close(() => resolve(port))
    })
  })
}

/** Resolve the python command as [cmd, ...prefixArgs]: override → bundled runtime → system Python. */
function findPython() {
  if (process.env.RUOJING_PYTHON) return [process.env.RUOJING_PYTHON]
  const bundled = bundledPython()
  if (bundled) return [bundled]
  const candidates = IS_WIN ? [['python'], ['py', '-3']] : [['python3'], ['python']]
  for (const [cmd, ...args] of candidates) {
    try {
      const r = spawnSync(cmd, [...args, '--version'], { windowsHide: true, timeout: 10_000 })
      if (r.status === 0) return [cmd, ...args]
    } catch {
      /* try next */
    }
  }
  return null
}

function pushLog(chunk) {
  const lines = chunk.toString('utf8').split(/\r?\n/).filter(Boolean)
  coreLog.push(...lines)
  if (coreLog.length > 500) coreLog.splice(0, coreLog.length - 500)
}

function startCore(port) {
  const py = findPython()
  if (!py) {
    throw new Error(app.isPackaged
      ? '安装包内置的 Python 运行时缺失，请重新安装若境；也可设置环境变量 RUOJING_PYTHON 指向已安装依赖的 Python 3.11+。'
      : '未找到 Python。请运行 npm run prepare:python 准备内置运行时，或安装 Python 3.11+，或设置环境变量 RUOJING_PYTHON。')
  }
  const [cmd, ...prefix] = py
  const cwd = coreDir()
  if (!fs.existsSync(cwd)) throw new Error(`核心目录不存在：${cwd}`)

  // --app-dir 把 core 加入 sys.path：内置的 embeddable Python 不会自动加入当前目录。
  const args = [...prefix, '-m', 'uvicorn', 'ruojing.app:app', '--app-dir', cwd, '--host', '127.0.0.1', '--port', String(port)]
  const env = { ...process.env }
  if (cmd === bundledPython()) {
    // 不让用户机器上的 Python 环境变量干扰内置运行时。
    delete env.PYTHONPATH
    delete env.PYTHONHOME
    env.PYTHONNOUSERSITE = '1'
  }
  coreProc = spawn(cmd, args, {
    cwd,
    windowsHide: true,
    detached: !IS_WIN, // own process group on POSIX so we can kill the whole tree
    env: {
      ...env,
      RUOJING_WEB_DIST: webDistDir(),
      RUOJING_HOME: app.getPath('userData'),
      RUOJING_AUTH_TOKEN: authToken,
      RUOJING_BASE_URL: coreBase,
      RUOJING_CREATOR_ORIGINS: [coreBase, DEV_URL].filter(Boolean).join(','),
      PYTHONUNBUFFERED: '1',
      PYTHONIOENCODING: 'utf-8',
      PYTHONUTF8: '1',
    },
  })
  coreProc.stdout.on('data', (d) => {
    pushLog(d)
    if (!app.isPackaged) process.stdout.write(d)
  })
  coreProc.stderr.on('data', (d) => {
    pushLog(d)
    if (!app.isPackaged) process.stderr.write(d)
  })
  coreProc.on('error', (err) => coreLog.push(`[spawn error] ${err.message}`))
  coreProc.on('exit', (code, signal) => {
    coreLog.push(`[core exited] code=${code} signal=${signal}`)
    coreProc = null
  })
}

function killCore() {
  const proc = coreProc
  coreProc = null
  if (!proc || proc.exitCode !== null) return
  try {
    if (IS_WIN) {
      spawnSync('taskkill', ['/pid', String(proc.pid), '/T', '/F'], { windowsHide: true })
    } else {
      process.kill(-proc.pid, 'SIGTERM')
    }
  } catch {
    try {
      proc.kill('SIGKILL')
    } catch {
      /* already gone */
    }
  }
}

async function waitForHealth(base) {
  const deadline = Date.now() + HEALTH_TIMEOUT_MS
  while (Date.now() < deadline) {
    if (!EXTERNAL_CORE && !coreProc) throw new Error('核心进程已退出')
    try {
      const res = await fetch(`${base}/api/health`, { signal: AbortSignal.timeout(2000) })
      if (res.ok) {
        const j = await res.json()
        if (j && j.ok) return j
      }
    } catch {
      /* not up yet */
    }
    await new Promise((r) => setTimeout(r, 300))
  }
  throw new Error(`等待核心服务超时（${HEALTH_TIMEOUT_MS / 1000}s）`)
}

// ---------- window ----------

const SPLASH = `<!doctype html><meta charset="utf-8"><body style="margin:0;height:100vh;display:flex;
align-items:center;justify-content:center;flex-direction:column;background:#0f1115;color:#9aa3b2;
font-family:'Microsoft YaHei UI','PingFang SC',sans-serif"><div style="font-size:40px;font-weight:700;
letter-spacing:.1em;color:#c9d4ff">若境</div><div style="margin-top:12px;font-size:13px">正在启动核心服务…</div></body>`

function isAppUrl(url) {
  return connectionPolicy.isAppUrl(url, [coreBase, DEV_URL])
}

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1440,
    height: 900,
    minWidth: 1000,
    minHeight: 640,
    title: '若境',
    backgroundColor: '#0f1115',
    show: false,
    autoHideMenuBar: true,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  })
  mainWindow.once('ready-to-show', () => mainWindow.show())
  mainWindow.on('closed', () => (mainWindow = null))

  // New windows / target=_blank links open in the default browser.
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:/i.test(url)) shell.openExternal(url)
    return { action: 'deny' }
  })
  // Never navigate the app window away from the app itself.
  mainWindow.webContents.on('will-navigate', (e, url) => {
    if (isAppUrl(url)) return
    e.preventDefault()
    if (/^https?:/i.test(url)) shell.openExternal(url)
  })
  mainWindow.webContents.on('will-redirect', (event, url, _inPlace, isMainFrame) => {
    if (isMainFrame && !isAppUrl(url)) event.preventDefault()
  })
  mainWindow.webContents.session.setPermissionRequestHandler((_contents, permission, callback) => {
    callback(permission === 'pointerLock')
  })
  // DevTools: F12 / Ctrl+Shift+I.
  mainWindow.webContents.on('before-input-event', (_e, input) => {
    if (input.type !== 'keyDown') return
    if (input.key === 'F12' || (input.control && input.shift && input.key.toLowerCase() === 'i')) {
      mainWindow.webContents.toggleDevTools()
    }
  })

  mainWindow.loadURL('data:text/html;charset=utf-8,' + encodeURIComponent(SPLASH))
}

// ---------- IPC ----------

ipcMain.on('ruojing:get-connection', (e) => {
  e.returnValue = connectionPolicy.trustedSender(e, mainWindow, [coreBase, DEV_URL])
    ? { coreUrl: coreUrlForRenderer, authToken } : {}
})

ipcMain.handle('ruojing:open-path', async (event, p) => {
  if (!connectionPolicy.trustedSender(event, mainWindow, [coreBase, DEV_URL])) throw new Error('不允许的调用来源')
  if (typeof p !== 'string' || !p) return 'invalid path'
  return shell.openPath(path.resolve(p))
})

ipcMain.handle('ruojing:select-directory', async (event, defaultPath) => {
  if (!connectionPolicy.trustedSender(event, mainWindow, [coreBase, DEV_URL])) throw new Error('不允许的调用来源')
  const result = await dialog.showOpenDialog(mainWindow, {
    title: '选择项目文件夹',
    properties: ['openDirectory', 'createDirectory'],
    ...(typeof defaultPath === 'string' && path.isAbsolute(defaultPath) ? { defaultPath } : {}),
  })
  return result.canceled ? null : result.filePaths[0] ?? null
})

// ---------- lifecycle ----------

async function main() {
  Menu.setApplicationMenu(null)
  createWindow()

  try {
    if (DEV_URL) connectionPolicy.localUrl(DEV_URL)
    if (EXTERNAL_CORE) {
      coreBase = connectionPolicy.localUrl(EXTERNAL_CORE)
      authToken = process.env.RUOJING_AUTH_TOKEN || ''
    } else {
      // In dev the Vite proxy targets 8765 by default, so prefer it there.
      const port = Number(process.env.RUOJING_PORT) || (DEV_URL ? 8765 : await findFreePort())
      coreBase = `http://127.0.0.1:${port}`
      authToken = randomBytes(32).toString('base64url')
      startCore(port)
    }
    await waitForHealth(coreBase)
  } catch (err) {
    const tail = coreLog.slice(-STDERR_TAIL).join('\n')
    dialog.showErrorBox('若境核心服务启动失败', `${err.message}\n\n${tail || '（无输出）'}`)
    killCore()
    app.exit(1)
    return
  }

  // Use the actual backend port even with Vite or an externally managed core.
  coreUrlForRenderer = coreBase
  if (mainWindow) mainWindow.loadURL(DEV_URL || `${coreBase}/`)
}

app.on('window-all-closed', () => app.quit())
app.on('before-quit', killCore)
app.on('will-quit', killCore)
process.on('exit', killCore)
