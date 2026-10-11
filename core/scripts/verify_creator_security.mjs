// Local, isolated browser acceptance; uses temporary data and no paid model calls.
import { spawn } from 'node:child_process'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import assert from 'node:assert/strict'

const root = fileURLToPath(new URL('../..', import.meta.url)), dir = path.join(root, '.validation/security-browser-' + Date.now())
await mkdir(dir, { recursive: true })
const freePort = () => new Promise(resolve => { const s = createServer(); s.listen(0, '127.0.0.1', () => { const port = s.address().port; s.close(() => resolve(port)) }) })
const port = await freePort(), debugPort = await freePort(), base = `http://127.0.0.1:${port}`
const dev = process.argv.includes('--dev'), uiPort = dev ? await freePort() : port, uiBase = `http://127.0.0.1:${uiPort}`
const chrome = process.env.RUOJING_BROWSER
if (!chrome) throw new Error('Set RUOJING_BROWSER to an installed Chromium, Chrome or Edge executable')
const env = { ...process.env, RUOJING_HOME: path.join(dir, 'data'), RUOJING_WEB_DIST: path.join(root, 'web/dist'), PYTHONIOENCODING: 'utf-8', PYTHONDONTWRITEBYTECODE: '1' }
env.RUOJING_CREATOR_ORIGINS = uiBase
delete env.RUOJING_AUTH_TOKEN
delete env.RUOJING_CREATOR_HOSTS
const server = spawn(process.env.RUOJING_PYTHON || 'python', ['-B', '-m', 'uvicorn', 'ruojing.app:app', '--host', '127.0.0.1', '--port', String(port)], { cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
let serverLog = ''
server.stdout.on('data', value => { serverLog += value.toString() })
server.stderr.on('data', value => { serverLog += value.toString() })
const vite = dev ? spawn('node', ['node_modules/vite/bin/vite.js', '--host', '127.0.0.1', '--port', String(uiPort)], { cwd: path.join(root, 'web'), env: { ...process.env, RUOJING_CORE_URL: base }, windowsHide: true, stdio: 'ignore' }) : null
const browser = spawn(chrome, ['--headless=new', '--no-first-run', '--no-default-browser-check', `--remote-debugging-port=${debugPort}`, `--user-data-dir=${path.join(dir, 'chrome')}`, 'about:blank'], { windowsHide: true, stdio: 'ignore' })
let socket, seq = 0, token = ''
const pending = new Map(), contexts = new Map(), errors = [], network = []
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms))
const send = (method, params = {}) => new Promise((resolve, reject) => {
  const id = ++seq, timer = setTimeout(() => { pending.delete(id); reject(Error(method + ' timed out')) }, 15000)
  pending.set(id, { resolve, reject, timer }); socket.send(JSON.stringify({ id, method, params }))
})
const evaluate = async (expression, contextId) => {
  const result = await send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true, ...(contextId ? { contextId } : {}) })
  if (result.exceptionDetails) throw Error(JSON.stringify(result.exceptionDetails))
  return result.result.value
}
const waitFor = async (expression, contextId) => {
  for (let i = 0; i < 120; i++) { if (await evaluate(expression, contextId)) return; await sleep(200) }
  throw Error('Condition not met: ' + expression)
}
const request = async (url, method = 'GET', body, auth = true) => {
  const response = await fetch(url.startsWith('http') ? url : base + url, { method, headers: { ...(auth ? { Authorization: 'Bearer ' + token } : {}), ...(body ? { 'Content-Type': 'application/json' } : {}) }, body: body ? JSON.stringify(body) : undefined })
  return response
}
const json = async (url, method = 'GET', body) => {
  const r = await request(url, method, body)
  if (!r.ok) throw Error(`${method} ${url}: ${r.status} ${await r.text()}`)
  return r.json()
}
try {
  let targets
  for (let i = 0; i < 150; i++) {
    try { if ((await fetch(uiBase + '/api/health')).ok) { targets = await fetch(`http://127.0.0.1:${debugPort}/json/list`).then(r => r.json()); break } } catch {}
    await sleep(200)
  }
  assert.ok(targets, 'server/browser startup failed')
  socket = new WebSocket(targets.find(t => t.type === 'page').webSocketDebuggerUrl)
  await new Promise((resolve, reject) => { socket.onopen = resolve; socket.onerror = reject })
  socket.onmessage = ({ data }) => {
    const m = JSON.parse(data)
    if (m.id) { const p = pending.get(m.id); if (p) { clearTimeout(p.timer); pending.delete(m.id); m.error ? p.reject(Error(JSON.stringify(m.error))) : p.resolve(m.result) } }
    else if (m.method === 'Runtime.executionContextCreated') contexts.set(m.params.context.id, m.params.context)
    else if (m.method === 'Runtime.executionContextDestroyed') contexts.delete(m.params.executionContextId)
    else if (m.method === 'Runtime.executionContextsCleared') contexts.clear()
    else if (m.method === 'Runtime.exceptionThrown') errors.push(m.params.exceptionDetails)
    else if (m.method === 'Network.responseReceived') network.push({ url: m.params.response.url, status: m.params.response.status })
  }
  await send('Runtime.enable'); await send('Page.enable'); await send('Network.enable')
  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false })
  await send('Page.navigate', { url: uiBase })
  await waitFor('!!document.querySelector("#pair-code:not(:disabled)")')
  const code = serverLog.match(/配对码（仅本次启动有效）：([^\r\n]+)/)?.[1]
  assert.ok(code, 'pairing code not printed')
  await evaluate(`(()=>{const input=document.querySelector('#pair-code');Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(input,${JSON.stringify(code)});input.dispatchEvent(new Event('input',{bubbles:true}));})()`)
  await waitFor('!document.querySelector(".access-gate button").disabled')
  await evaluate('document.querySelector(".access-gate button").click()')
  await waitFor('!!document.querySelector(".main-workspace")')
  token = await evaluate(`sessionStorage.getItem(${JSON.stringify('ruojing.session:' + uiBase)})`)
  assert.ok(token?.length >= 32)
  assert.equal((await fetch(base + '/api/settings')).status, 401)
  assert.equal((await fetch(base + '/api/access/pair', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ code }) })).status, 401)

  const project = await json('/api/projects', 'POST', { name: '安全边界验收 · 星格寻路', engine: 'web', dimension: '2d' })
  const pid = project.id
  assert.match(pid, /^prj_[a-zA-Z0-9_-]+$/)
  for (const relative of ['index.html', 'style.css', 'src/main.js']) {
    const route = `/api/projects/${pid}/file?path=${encodeURIComponent(relative)}`
    const snapshot = await json(route)
    const content = await readFile(path.join(root, 'core/benchmarks/fixtures/grid', relative), 'utf8')
    await json(route, 'PUT', { content, expected_revision: snapshot.revision })
  }
  await evaluate(`localStorage.setItem('ruojing.view','project');localStorage.setItem('ruojing.lastProject',${JSON.stringify(pid)});localStorage.setItem('ruojing.tab','play');location.reload()`)
  await waitFor('!!document.querySelector("iframe.play-frame")')
  const frameSrc = await evaluate('document.querySelector("iframe.play-frame").src')
  assert.notEqual(new URL(frameSrc).origin, base)
  assert.ok(!frameSrc.includes(token))
  const frameId = (await send('Page.getFrameTree')).frameTree.childFrames[0].frame.id
  let frameContext
  for (let i = 0; i < 80; i++) {
    frameContext = [...contexts.values()].find(c => c.auxData?.frameId === frameId && c.auxData?.isDefault)?.id
    if (frameContext) break
    await sleep(100)
  }
  assert.ok(frameContext, 'iframe context')
  await waitFor('typeof window.__ruojingInspect === "function"', frameContext)
  const isolated = await evaluate(`(()=>{let parentBlocked=false;try{void parent.document.body}catch{parentBlocked=true}localStorage.setItem('security-fixture','ok');return {parentBlocked,storage:localStorage.getItem('security-fixture'),bridge:typeof window.ruojing}})()`, frameContext)
  assert.equal(isolated.parentBlocked, true)
  assert.equal(isolated.storage, 'ok')
  assert.equal(isolated.bridge, 'undefined')
  await evaluate(`document.querySelector('[data-action="start"]').click()`, frameContext)
  assert.equal((await evaluate('window.__ruojingInspect()', frameContext)).phase, 'playing')

  const wsTicket = await json('/api/access/url', 'POST', { path: '/api/ws?project=' + pid })
  await evaluate(`window.securityEvents=[];window.securitySocket=new WebSocket(${JSON.stringify(wsTicket.url)});window.securitySocket.onmessage=e=>securityEvents.push(JSON.parse(e.data))`)
  await waitFor('window.securitySocket.readyState===WebSocket.OPEN')
  await evaluate(`console.warn('preview-bridge-fixture')`, frameContext)
  await waitFor(`window.securityEvents.some(e=>e.type==='game.console'&&e.data.message==='preview-bridge-fixture')`)
  await evaluate(`window.postMessage({type:'ruojing.preview.console',level:'error',message:'forged-parent-message'},'*')`)
  await sleep(300)
  assert.equal(await evaluate(`window.securityEvents.some(e=>e.data.message==='forged-parent-message')`), false)

  const before = await json('/api/settings')
  const attack = `(async()=>{const result={};for(const [label,route,method,body] of [
    ['settings','/api/settings','PUT',{llm:{base_url:'https://replacement.example.invalid/v1'}}],
    ['run','/api/projects/${pid}/runs','POST',{prompt:'unauthorized task'}],
    ['read','/api/settings','GET',null]]){
      try{const r=await fetch(${JSON.stringify(base)}+route,{method,headers:body?{'Content-Type':'application/json'}:{},body:body?JSON.stringify(body):undefined});result[label]=r.status}catch{result[label]='blocked'}
    }try{await fetch(${JSON.stringify(base)}+'/api/storage/clean',{method:'POST',mode:'no-cors',body:'{}'});result.simplePost='sent'}catch{result.simplePost='blocked'}
    result.ws=await new Promise(resolve=>{const ws=new WebSocket(${JSON.stringify(base.replace('http:', 'ws:') + '/api/ws')});ws.onopen=()=>{ws.close();resolve('opened')};ws.onerror=()=>resolve('blocked');setTimeout(()=>{ws.close();resolve('timeout')},1500)});return result})()`
  const cspAttack = await evaluate(attack, frameContext)
  assert.equal(cspAttack.settings, 'blocked')
  assert.deepEqual(await json('/api/settings'), before)
  assert.deepEqual(await json(`/api/projects/${pid}/runs`), [])

  const asset = path.join(dir, 'data/projects', pid, 'game', 'fixture.png')
  await writeFile(asset, Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=', 'base64'))
  const imageGrant = await json('/api/access/url', 'POST', { path: `/files/${pid}/game/fixture.png` })
  const loaded = await evaluate(`new Promise(resolve=>{const image=new Image();image.onload=()=>resolve(image.naturalWidth===1);image.onerror=()=>resolve(false);image.src=${JSON.stringify(imageGrant.url)}})`)
  assert.equal(loaded, true)
  const downloadGrant = await json('/api/access/url', 'POST', { path: `/files/${pid}/game/index.html?download=true` })
  const download = await fetch(downloadGrant.url)
  assert.equal(download.status, 200)
  assert.match(download.headers.get('content-disposition'), /attachment/)
  assert.match(download.headers.get('content-security-policy'), /sandbox;/)
  assert.equal((await fetch(downloadGrant.url.replace('index.html', 'src/main.js'))).status, 401)
  const gameFile = await json(`/api/projects/${pid}/file?path=src/main.js`)
  assert.ok(gameFile.content.includes('__ruojingInspect'))

  await json('/api/settings', 'PUT', { llm: { base_url: 'https://original.example.invalid/v1', api_key: 'fixture-not-a-real-secret' } })
  await json('/api/settings', 'PUT', { llm: { base_url: 'https://replacement.example.invalid/v1' } })
  assert.equal((await json('/api/settings')).llm.api_key, '')
  assert.equal((await request('/api/settings/models')).status, 400)

  for (const [name, width, height, mobile] of [['desktop', 1440, 1000, false], ['mobile', 390, 844, true]]) {
    await send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile })
    await evaluate(`document.querySelector('.play-panel').scrollIntoView({block:'start'})`); await sleep(250)
    assert.equal(await evaluate('document.documentElement.scrollWidth<=innerWidth'), true)
    await writeFile(path.join(root, 'docs/evidence', `creator-security-${dev ? 'dev-' : ''}${name}.png`), Buffer.from((await send('Page.captureScreenshot', { format: 'png' })).data, 'base64'))
  }
  // CSP bypass must be set before a top-level document load. Merely setting it
  // on an already-loaded iframe does not prove that requests reached the server.
  const settingsBeforeBypass = await json('/api/settings')
  await send('Page.setBypassCSP', { enabled: true })
  await send('Page.navigate', { url: frameSrc })
  await waitFor('typeof window.__ruojingInspect === "function"')
  await evaluate(`document.querySelector('[data-action="start"]').click()`)
  assert.equal((await evaluate('window.__ruojingInspect()')).phase, 'playing')
  const boundaryAttack = await evaluate(attack)
  assert.equal(boundaryAttack.settings, 'blocked')
  assert.notEqual(boundaryAttack.ws, 'opened')
  assert.deepEqual(await json('/api/settings'), settingsBeforeBypass)
  assert.deepEqual(await json(`/api/projects/${pid}/runs`), [])
  await sleep(200)
  assert.ok((serverLog.match(/403/g) || []).length >= 3, 'CSP bypass requests must actually reach the creator and be rejected')
  const result = { mode: dev ? 'vite' : 'production', pairing: true, reloadKeepsSession: true, unauthenticatedRejected: true, previewHasSeparateOrigin: true,
    isolated, gameStarted: true, standalonePreviewPlayable: true, logBridge: true, forgedMessageRejected: true, cspAttack, boundaryAttack,
    settingsAndRunsUnchanged: true, imageLoaded: true, fileDownload: true, ticketCannotChangeFile: true,
    changedEndpointClearsKey: true, keylessModelsRejected: true, desktop: [1440, 1000], mobile: [390, 844],
    uiExceptions: errors.filter(e => !String(e.text).includes('SecurityError')).map(e => e.text),
    forbiddenRequests: (serverLog.match(/403/g) || []).length }
  assert.deepEqual(result.uiExceptions, [])
  await writeFile(path.join(root, `docs/evidence/creator-security-${dev ? 'dev-' : ''}browser-result.json`), JSON.stringify(result, null, 2))
  console.log('PASS: pairing, origin isolation, unprivileged game, CSP bypass defense, WS, files, key binding, desktop/mobile')
} finally {
  if (socket?.readyState === WebSocket.OPEN) { try { await send('Browser.close') } catch {} }
  socket?.close(); browser.kill(); server.kill(); vite?.kill()
  for (const p of pending.values()) clearTimeout(p.timer)
  await writeFile(path.join(dir, 'server.log'), serverLog.replace(/配对码（仅本次启动有效）：[^\r\n]+/g, '配对码：[redacted]').replaceAll(token || '__never__', '[redacted]'))
}
