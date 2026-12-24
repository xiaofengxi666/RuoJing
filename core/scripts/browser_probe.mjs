// Small CDP helper for opt-in browser acceptance; uses an installed Chromium and Node 22+.
import { spawn } from 'node:child_process'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import path from 'node:path'

export const sleep = ms => new Promise(resolve => setTimeout(resolve, ms))

export async function openBrowser({ executable, profile, width = 1440, height = 1000, extraArgs = [] }) {
  await mkdir(profile, { recursive: true })
  const child = spawn(executable, [
    '--headless=new', '--no-sandbox', '--disable-extensions', '--disable-gpu', '--use-gl=angle', '--use-angle=swiftshader-webgl',
    '--enable-webgl', '--enable-unsafe-swiftshader', '--no-first-run', '--no-default-browser-check',
    '--remote-debugging-port=0', `--user-data-dir=${profile}`, ...extraArgs, 'about:blank',
  ], { windowsHide: true, stdio: 'ignore' })
  let socket
  const pending = new Map(), errors = [], consoleErrors = []
  let sequence = 0
  const send = (method, params = {}, sessionId) => new Promise((resolve, reject) => {
    const id = ++sequence
    const timer = setTimeout(() => { pending.delete(id); reject(Error(`CDP timeout: ${method}`)) }, 20000)
    pending.set(id, { resolve, reject, timer })
    socket.send(JSON.stringify({ id, method, params, sessionId }))
  })
  const close = async () => {
    if (socket?.readyState === WebSocket.OPEN) {
      try { await send('Browser.close') } catch { /* process may have exited */ }
    }
    socket?.close()
    child.kill()
    for (const item of pending.values()) { clearTimeout(item.timer); item.reject(Error('Browser closed')) }
    pending.clear()
  }
  try {
    let target
    for (let attempt = 0; attempt < 80; attempt++) {
      try {
        const port = (await readFile(path.join(profile, 'DevToolsActivePort'), 'utf8')).split('\n')[0]
        const targets = await fetch(`http://127.0.0.1:${port}/json/list`).then(r => r.json())
        target = targets.find(item => item.type === 'page')
        if (target) break
      } catch { /* wait for this profile to finish starting */ }
      // Edge on Windows may hand off to the browser process before CDP is ready.
      if (child.exitCode !== null && child.exitCode !== 0) throw Error(`Chromium exited: ${child.exitCode}`)
      await sleep(150)
    }
    if (!target) throw Error('Chromium did not start')
    socket = new WebSocket(target.webSocketDebuggerUrl)
    await new Promise((resolve, reject) => { socket.onopen = resolve; socket.onerror = reject })
    const mainWorlds = new Map()
    socket.onmessage = ({ data }) => {
      const message = JSON.parse(data)
      if (message.id) {
        const item = pending.get(message.id)
        if (item) {
          clearTimeout(item.timer)
          pending.delete(message.id)
          message.error ? item.reject(Error(JSON.stringify(message.error))) : item.resolve(message.result)
        }
      } else if (message.method === 'Runtime.executionContextCreated') {
        const { id, auxData } = message.params.context
        if (auxData?.isDefault && auxData.frameId) mainWorlds.set(auxData.frameId, id)
      } else if (message.method === 'Runtime.executionContextsCleared') mainWorlds.clear()
      else if (message.method === 'Runtime.executionContextDestroyed') {
        for (const [frame, id] of mainWorlds) if (id === message.params.executionContextId) mainWorlds.delete(frame)
      } else if (message.method === 'Runtime.exceptionThrown') errors.push(message.params.exceptionDetails)
      else if (message.method === 'Runtime.consoleAPICalled' && message.params.type === 'error') {
        consoleErrors.push(message.params.args.map(arg => arg.value ?? arg.description).join(' '))
      }
    }
    await send('Runtime.enable')
    await send('Page.enable')
    await send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: false })
    const evaluate = async expression => {
      const result = await send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true, userGesture: true })
      if (result.exceptionDetails) throw Error(JSON.stringify(result.exceptionDetails))
      return result.result.value
    }
    const waitFor = async (expression, label = expression, timeout = 10000) => {
      const deadline = Date.now() + timeout
      while (Date.now() < deadline) {
        if (await evaluate(expression)) return
        await sleep(100)
      }
      throw Error(`Browser assertion timed out: ${label}\n${await evaluate('document.body.innerText')}`)
    }
    return { send, evaluate, waitFor, errors, consoleErrors, close,
      // CustomEvent.detail may contain callbacks which do not cross isolated worlds.
      async evaluateInFrame(frameId, expression) {
        const contextId = mainWorlds.get(frameId)
        if (!contextId) throw Error('Frame has no active main world')
        const result = await send('Runtime.evaluate', { expression, contextId, awaitPromise: true, returnByValue: true })
        if (result.exceptionDetails) throw Error(JSON.stringify(result.exceptionDetails))
        return result.result.value
      },
      async reload() {
        const { frameTree } = await send('Page.getFrameTree')
        const { loaderId } = frameTree.frame
        await send('Page.reload', { loaderId })
        const deadline = Date.now() + 10000
        while (Date.now() < deadline) {
          const { frameTree: current } = await send('Page.getFrameTree')
          if (current.frame.loaderId !== loaderId) return
          await sleep(100)
        }
        throw Error('Browser did not reload the document')
      },
      async screenshot(filename) {
        const shot = await send('Page.captureScreenshot', { format: 'png' })
        await writeFile(filename, Buffer.from(shot.data, 'base64'))
      },
      async confirm(accepted = true) {
        const selector = '.confirm-dialog[open]'
        await waitFor(`!!document.querySelector('${selector}')`, 'confirmation dialog')
        const message = await evaluate(`document.querySelector('${selector} .modal-body').textContent`)
        await this.click(`${selector} .modal-footer button${accepted ? '.primary' : ':not(.primary)'}`)
        await waitFor(`!document.querySelector('${selector}')`, 'confirmation resolved')
        return message
      },
      async click(selector, touch = false) {
        // Centering an already visible toolbar can scroll its containing canvas.
        // The editor translates that scroll into a pan, invalidating the click point.
        const point = await evaluate(`(async () => {
          const el = document.querySelector(${JSON.stringify(selector)})
          if (!el) throw Error('Missing control')
          const center = () => {
            const r = el.getBoundingClientRect()
            return { x: r.x + r.width / 2, y: r.y + r.height / 2 }
          }
          const p = center()
          if (el.contains(document.elementFromPoint(p.x, p.y))) return p
          el.scrollIntoView({ block: 'center' })
          await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))
          return center()
        })()`)
        if (touch) {
          await send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ ...point, id: 1 }] })
          await send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] })
        } else {
          await send('Input.dispatchMouseEvent', { type: 'mousePressed', ...point, button: 'left', clickCount: 1 })
          await send('Input.dispatchMouseEvent', { type: 'mouseReleased', ...point, button: 'left', clickCount: 1 })
        }
      },
    }
  } catch (error) {
    await close()
    throw error
  }
}
