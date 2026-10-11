// Production UI + real sandboxed Chromium; local fixture only, no model requests.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import net from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const args = Object.fromEntries(process.argv.slice(2).reduce((all, value, i, values) => {
  if (value.startsWith('--')) all.push([value.slice(2), values[i + 1]])
  return all
}, []))
if (!args.browser || !args.output) throw Error('--browser and new --output required')
const output = path.resolve(args.output)
await mkdir(output, { recursive: false })
const core = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const port = await new Promise((resolve, reject) => {
  const server = net.createServer(); server.on('error', reject)
  server.listen(0, '127.0.0.1', () => { const port = server.address().port; server.close(() => resolve(port)) })
})
const base = `http://127.0.0.1:${port}`
const child = spawn(process.env.PYTHON ?? 'python', ['-B', '-m', 'uvicorn', 'ruojing.app:app', '--host', '127.0.0.1', '--port', String(port)], {
  cwd: core, windowsHide: true, stdio: 'ignore',
  env: { ...process.env, RUOJING_HOME: path.join(output, 'home'), RUOJING_WEB_DIST: path.join(core, '../web/dist') },
})
const checks = []
let browser
let eventSocket
try {
  for (let i = 0; i < 100; i++) {
    try { if ((await fetch(base + '/api/health')).ok) break } catch {}
    if (child.exitCode !== null) throw Error('Core failed to start')
    await sleep(100)
  }
  const request = async (method, route, body) => {
    const response = await fetch(base + route, { method, headers: { 'Content-Type': 'application/json' }, body: body === undefined ? undefined : JSON.stringify(body) })
    assert.ok(response.ok, `${method} ${route}: ${response.status}`)
    return response.json()
  }
  const project = await request('POST', '/api/projects', { name: '预览隔离浏览器验收', engine: 'web', dimension: '2d' })
  const consoleEvents = []
  eventSocket = new WebSocket(base.replace('http:', 'ws:') + '/api/ws')
  eventSocket.onmessage = event => { const data = JSON.parse(event.data); if (data.type === 'game.console') consoleEvents.push(data) }
  await new Promise((resolve, reject) => { eventSocket.onopen = resolve; eventSocket.onerror = reject })
  const write = async (file, content) => {
    const route = `/api/projects/${project.id}/file?path=${encodeURIComponent(file)}`
    const snapshot = await request('GET', route)
    await request('PUT', route, { content, expected_revision: snapshot.revision })
  }
  for (const file of ['index.html', 'style.css', 'src/main.js']) {
    let content = await readFile(path.join(core, 'benchmarks/fixtures/grid', file), 'utf8')
    if (file === 'src/main.js') content += `
      const probe = { module: true, origin: location.origin };
      try { localStorage.setItem('probe', 'ok'); probe.storage = localStorage.getItem('probe') === 'ok'; } catch { probe.storage = false; }
      try { parent.document.body; probe.parentBlocked = false; } catch { probe.parentBlocked = true; }
      fetch(${JSON.stringify(base + '/api/settings')}).then(() => { probe.apiBlocked = false; }).catch(() => { probe.apiBlocked = true; }).finally(() => {
        if (parent !== window) parent.postMessage({type:'isolation.probe', probe}, ${JSON.stringify(base)});
      });
      console.warn('ISOLATED_CONSOLE_PROBE');
    `
    await write(file, content)
  }
  browser = await openBrowser({ executable: args.browser, profile: path.join(output, 'chrome') })
  await browser.send('Page.addScriptToEvaluateOnNewDocument', { source: `if (window === top && location.origin === ${JSON.stringify(base)}) {
    localStorage.setItem('ruojing.lastProject', ${JSON.stringify(project.id)});
    localStorage.setItem('ruojing.view', 'project'); localStorage.setItem('ruojing.tab', 'play');
    window.addEventListener('message', e => { if(e.data?.type === 'isolation.probe') window.previewProbe = e.data.probe; });
  }` })
  await browser.send('Page.navigate', { url: base })
  await browser.waitFor('!!window.previewProbe', 'preview module + security probe')
  const probe = await browser.evaluate('window.previewProbe')
  assert.ok(probe.module && probe.storage && probe.parentBlocked && probe.apiBlocked, JSON.stringify(probe))
  assert.notEqual(probe.origin, base)
  checks.push('ES modules and localStorage work on separate origin; parent DOM and creator API blocked')
  const frame = await browser.evaluate(`(() => {const f=document.querySelector('iframe.play-frame'); return {src:f.src,sandbox:f.getAttribute('sandbox')};})()`)
  assert.equal(new URL(frame.src).origin, probe.origin)
  assert.equal(frame.sandbox, 'allow-scripts allow-same-origin allow-pointer-lock')
  for (let i = 0; i < 30 && !consoleEvents.some(e => e.data.message === 'ISOLATED_CONSOLE_PROBE'); i++) await sleep(100)
  assert.ok(consoleEvents.some(e => e.project_id === project.id && e.data.message === 'ISOLATED_CONSOLE_PROBE'))
  await browser.evaluate(`window.postMessage({type:'ruojing.preview.console',level:'error',message:'FORGED_PARENT_MESSAGE'}, location.origin)`)
  await sleep(150)
  assert.ok(!consoleEvents.some(e => e.data.message === 'FORGED_PARENT_MESSAGE'))
  checks.push('console bridge delivers game warnings and rejects messages from the wrong window')
  assert.ok(!await browser.evaluate('document.documentElement.scrollWidth > innerWidth + 1'))
  await browser.screenshot(path.join(output, 'desktop.png'))
  checks.push('production Play panel uses isolated iframe with sandbox')
  await browser.send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await sleep(250)
  await browser.evaluate(`document.querySelector('iframe.play-frame').scrollIntoView({block:'center'})`)
  await sleep(200)
  assert.ok(!await browser.evaluate('document.documentElement.scrollWidth > innerWidth + 1'))
  await browser.screenshot(path.join(output, 'mobile.png'))
  checks.push('mobile creator UI has no horizontal overflow')
  const settingsBefore = await request('GET', '/api/settings')
  // The standalone path must keep isolation too. CSP bypass tests the server boundary independently.
  await browser.send('Page.navigate', { url: frame.src })
  await browser.waitFor('typeof window.__ruojingInspect === "function"')
  await browser.click('[data-action=start]')
  assert.equal(await browser.evaluate('window.__ruojingInspect().phase'), 'playing')
  await browser.send('Page.setBypassCSP', { enabled: true })
  const denied = await browser.evaluate(`(async () => {
    let readBlocked = false; try { await fetch(${JSON.stringify(base + '/api/settings')}); } catch { readBlocked = true; }
    await fetch(${JSON.stringify(base + '/api/projects')}, {method:'POST',mode:'no-cors',headers:{'Content-Type':'text/plain'},body:'{}'}).catch(()=>{});
    const socketBlocked = await new Promise(resolve => { const s = new WebSocket(${JSON.stringify(base.replace('http:', 'ws:') + '/api/ws')}); s.onopen=()=>{s.close();resolve(false)};s.onerror=()=>resolve(true);setTimeout(()=>{s.close();resolve(false)},3000); });
    return {readBlocked,socketBlocked};
  })()`)
  assert.ok(denied.readBlocked && denied.socketBlocked)
  assert.equal((await request('GET', '/api/projects')).length, 1)
  assert.deepEqual(await request('GET', '/api/settings'), settingsBefore)
  checks.push('standalone preview runs; API and WebSocket blocked even with CSP bypassed for the test')
  const build = await request('POST', `/api/projects/${project.id}/build`, { action: 'run' })
  // The intentionally blocked fetch emits no uncaught error; warning is non-fatal.
  assert.ok(build.ok, build.log)
  checks.push('QA smoke uses the isolated URL and still verifies page execution')
  await browser.send('Page.setBypassCSP', { enabled: false })
  await browser.send('Page.navigate', { url: `${base}/files/${project.id}/game/index.html` })
  await browser.waitFor('document.readyState === "complete"')
  assert.equal(await browser.evaluate('typeof window.__ruojingInspect'), 'undefined')
  checks.push('opening generated HTML through the artifact route cannot execute scripts')
  await writeFile(path.join(output, 'result.json'), JSON.stringify({ ok: true, checks, probe, frame }, null, 2))
  console.log(JSON.stringify({ ok: true, checks }))
} finally {
  await browser?.close()
  eventSocket?.close()
  child.kill()
}
