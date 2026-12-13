import { spawn } from 'node:child_process'
import { readFile, writeFile, mkdir, mkdtemp } from 'node:fs/promises'
import { createServer } from 'node:http'
import { stripTypeScriptTypes } from 'node:module'
import { setTimeout as wait } from 'node:timers/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

export const home = fileURLToPath(new URL('..', import.meta.url))
export const root = path.dirname(home)
export const cache = path.join(root, '.validation', 'ruojing-film')
export const ffmpeg = process.env.FFMPEG || 'D:/ffmpeg/bin/ffmpeg.exe'
const core = path.join(root, 'core/ruojing')
const starter = id => path.join(core, 'game_starters/tpl_00000000' + id, 'game')
const paths = {
  src: path.join(home, 'src'), art: path.join(root, 'web/public'), fx: path.join(root, 'web/src/effects'),
  shots: path.join(cache, 'shots'), ui: path.join(root, 'docs/screenshots'),
  meadow: starter('ead0'), rush: starter('cb01'), courier: starter('d311'),
  drop: path.join(core, 'examples/merge-drop/game'), tiles: path.join(core, 'examples/tile-stack/game'),
  assets: path.join(core, 'game_assets'), vendor: path.join(core, 'engines/vendor'), three: path.join(root, 'web/node_modules/three'),
}
const mime = { '.js': 'text/javascript', '.mjs': 'text/javascript', '.ts': 'text/javascript', '.html': 'text/html', '.css': 'text/css', '.json': 'application/json', '.png': 'image/png', '.jpg': 'image/jpeg', '.webp': 'image/webp', '.glb': 'model/gltf-binary', '.ttf': 'font/ttf' }

async function resource(url) {
  if (url === '/effects-2d.ts') return readFile(path.join(root, 'web/src/effects-2d.ts'))
  if (url === '/heavy.ttf') return readFile('C:/Windows/Fonts/NotoSansSC-VF.ttf')
  if (url === '/impact.ttf') return readFile('C:/Windows/Fonts/impact.ttf')
  const [area, ...keys] = url.slice(1).split('/')
  if (!Object.hasOwn(paths, area) || keys.some(key => !/^[\w@.\u4e00-\u9fff-]+$/.test(key) || key.startsWith('.'))) throw Error('Unknown resource')
  const file = path.join(paths[area], ...keys)
  return readFile(file).catch(error => {
    if (keys[0] === 'vendor') return readFile(path.join(paths.vendor, ...keys.slice(1)))
    throw error
  })
}

export async function studio({ width = 1920, height = 1080, patch, receive, label = 'film' } = {}) {
  await mkdir(paths.shots, { recursive: true })
  const profile = await mkdtemp(path.join(cache, label + '-'))
  const server = createServer(async (request, response) => {
    const url = decodeURIComponent(new URL(request.url, 'http://localhost').pathname)
    try {
      if (request.method === 'POST' && receive && url.startsWith('/take/')) {
        const chunks = []
        for await (const chunk of request) chunks.push(chunk)
        await receive(url.slice(6), Buffer.concat(chunks))
        response.writeHead(200).end()
        return
      }
      if (url === '/favicon.ico') return response.writeHead(204).end()
      const ext = path.extname(url)
      let data = await resource(url)
      if (ext === '.ts') data = stripTypeScriptTypes(data.toString())
      if (patch && ['.js', '.html'].includes(ext)) data = patch(url, data.toString())
      response.writeHead(200, { 'content-type': (mime[ext] || 'application/octet-stream') + '; charset=utf-8', 'cache-control': 'no-store' }).end(data)
    } catch (error) {
      console.error(url, error.message)
      response.writeHead(404).end()
    }
  })
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve))
  const origin = 'http://127.0.0.1:' + server.address().port
  const child = spawn(process.env.RUOJING_BROWSER || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe', [
    '--headless=new', '--no-first-run', '--no-default-browser-check', '--disable-extensions', '--mute-audio',
    '--ignore-gpu-blocklist', '--enable-webgl', '--enable-unsafe-swiftshader', '--disable-background-timer-throttling',
    '--disable-renderer-backgrounding', '--disable-background-networking', '--remote-debugging-port=0',
    `--user-data-dir=${profile}`, 'about:blank',
  ], { windowsHide: true, stdio: 'ignore' })
  const calls = new Map()
  let sequence = 0, socket
  const send = (method, params = {}) => new Promise((resolve, reject) => {
    const id = ++sequence
    const alarm = setTimeout(() => { calls.delete(id); reject(Error('Timeout: ' + method)) }, 90000)
    calls.set(id, message => {
      clearTimeout(alarm)
      if (message.error) reject(Error(JSON.stringify(message.error)))
      else resolve(message.result)
    })
    socket.send(JSON.stringify({ method, params, id }))
  })
  async function close() {
    if (socket?.readyState === 1) socket.send(JSON.stringify({ method: 'Browser.close', id: ++sequence }))
    await wait(250)
    socket?.close()
    server.closeAllConnections()
    server.close()
    if (child.exitCode === null) child.kill()
  }
  const evaluate = async expression => {
    const value = await send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true, userGesture: true })
    if (value.exceptionDetails) throw Error(value.exceptionDetails.exception?.description || value.exceptionDetails.text)
    return value.result.value
  }
  const until = async test => {
    const start = Date.now()
    while (!await evaluate(test)) {
      if (Date.now() - start > 60000) throw Error(test + ' timed out: ' + await evaluate('document.body?.innerText.slice(0, 260)'))
      await wait(80)
    }
  }
  const resize = (width, height, deviceScaleFactor = 1) => send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor, mobile: false })
  async function navigate(route) {
    await send('Page.navigate', { url: origin + route })
    await until(`location.pathname === '${route}' && document.readyState === 'complete'`)
  }
  try {
    let page
    for (let attempt = 0; attempt < 100 && !page; attempt++) {
      await wait(120)
      try {
        const port = (await readFile(path.join(profile, 'DevToolsActivePort'), 'utf8')).split('\n')[0].trim()
        page = (await fetch(`http://127.0.0.1:${port}/json/list`).then(res => res.json())).find(item => item.type === 'page')
      } catch {}
    }
    if (!page) throw Error('Headless browser did not start')
    socket = new WebSocket(page.webSocketDebuggerUrl)
    await new Promise((resolve, reject) => { socket.onopen = resolve; socket.onerror = reject })
    socket.onmessage = event => {
      const message = JSON.parse(event.data)
      if (message.id) {
        calls.get(message.id)?.(message)
        calls.delete(message.id)
      } else if (message.method === 'Runtime.exceptionThrown') console.error(message.params.exceptionDetails.exception?.description)
      else if (message.method === 'Runtime.consoleAPICalled' && ['error', 'log'].includes(message.params.type)) console.log(...message.params.args.map(arg => arg.value ?? arg.description))
    }
    await send('Page.enable')
    await send('Runtime.enable')
    await resize(width, height)
    await send('Emulation.setScrollbarsHidden', { hidden: true })
    console.log(label, await evaluate(`(() => { const gl = document.createElement('canvas').getContext('webgl2'); return gl && gl.getParameter(gl.getExtension('WEBGL_debug_renderer_info').UNMASKED_RENDERER_WEBGL) })()`))
    return { send, evaluate, navigate, until, close, resize }
  } catch (error) {
    await close()
    throw error
  }
}

export async function saveShot(name, data) {
  if (!/^[a-z\d-]+\.(jpg|png)$/.test(name)) throw Error('Invalid take name: ' + name)
  await writeFile(path.join(paths.shots, name), data)
}
