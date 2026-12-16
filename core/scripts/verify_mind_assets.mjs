// Isolated WebGL recording, regression and production UI. This fixture never calls a model.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { randomUUID } from 'node:crypto'
import { mkdir, readFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', 'mind-assets-' + Date.now())
await mkdir(output, { recursive: true })
const port = await new Promise(resolve => {
  const socket = createServer().listen(0, '127.0.0.1', () => {
    const number = socket.address().port
    socket.close(() => resolve(number))
  })
})
const base = `http://127.0.0.1:${port}`
const token = randomUUID()
const home = path.join(output, 'data')
const executable = process.env.RUOJING_BROWSER || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'
const server = spawn(process.env.RUOJING_PYTHON || 'python', ['-B', 'scripts/serve_iteration_acceptance.py',
  '--mind-assets', '--output', home, '--port', String(port)], {
  cwd: path.join(root, 'core'), windowsHide: true, stdio: ['ignore', 'ignore', 'pipe'],
  env: { ...process.env, RUOJING_AUTH_TOKEN: token, RUOJING_CREATOR_ORIGINS: base, RUOJING_HOME: home,
    RUOJING_WEB_DIST: process.env.RUOJING_WEB_DIST || path.join(root, 'web/dist'),
    RUOJING_BROWSER: executable, PYTHONIOENCODING: 'utf-8' },
})
let browser, log = ''
server.stderr.on('data', chunk => { log += chunk })
console.log('OUTPUT:', output)
try {
  for (let attempt = 0; attempt < 150; attempt++) {
    try { if ((await fetch(base + '/api/health')).ok) break } catch {}
    if (server.exitCode !== null || attempt === 149) throw Error(log || 'Core failed to start')
    await sleep(200)
  }
  const { flight_id: pid, measured } = JSON.parse(await readFile(path.join(home, 'manifest.json'), 'utf8'))
  const api = async (route, body, method = body ? 'POST' : 'GET') => {
    const response = await fetch(`${base}/api/projects/${pid}/${route}`, {
      method, body: JSON.stringify(body),
      headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
    })
    if (!response.ok) throw Error(await response.text())
    return response.json()
  }
  const { revision } = await api('game-mind')
  const initial = await api('game-mind/assets?expected_revision=' + revision)
  assert.equal(initial.routes.length, 0)
  const asset_id = initial.assets.find(a => a.path === 'kite.glb').asset_id
  const canvas = await api('canvas', { expected_revision: (await api('canvas')).revision, doc: {
    nodes: [
      { id: 'kite', type: 'model3d', name: '风筝', x: 0, y: 0, data: { asset_id } },
      { id: 'keys', type: 'input', name: '按键', x: 0, y: 360, data: { actions: [{ id: 'lift', label: '升空', key: 'Space' }] } },
      { id: 'motion', type: 'animation', name: '飞行', x: 400, y: 50, data: {
        states: [{ id: 'rise', name: '升空', clip: 'Rise' }],
        transitions: [{ from_state: 'rise', to_state: 'rise', input_ref: { node_id: 'keys', item_id: 'lift' } }],
      } },
    ], edges: [{ id: 'model', from: 'kite', to: 'motion', kind: 'influence' }],
  } }, 'PUT')
  await api('playtest-baselines/record', { name: '起飞', expected_revision: revision, seed: 0,
    events: [{ kind: 'key', code: 'Space', duration_ms: 1700 }], expect: { area: 'progress', path: 'score', value: 1 } })
  await api('playtest-regression', { expected_revision: revision })
  const graph = await api('game-mind/assets?expected_revision=' + revision + '&fps=60')
  assert.deepEqual(graph.routes.map(r => r.source), ['regression', 'recorded'])
  assert.equal(graph.routes[0].steps[1].events[0].marker, 'matched')
  assert.equal(graph.assets[0].origin, 'current')
  assert.equal(graph.canvas_revision, canvas.revision)
  assert.equal(graph.animations[0].source_id, asset_id)
  if (measured) {
    assert.deepEqual(graph.assets[0].budgets.map(b => [b.measured, b.status]), [[1, 'within'], [1, 'within']])
    console.log('BLENDER', graph.assets[0].budgets)
  }
  console.log('FRAME SAMPLE', graph.routes[0].performance, graph.routes[0].comparison.reasons)
  browser = await openBrowser({ executable, profile: path.join(output, 'edge'), width: 1440, height: 1000 })
  const { send, evaluate, waitFor, click } = browser
  await send('Page.navigate', { url: base })
  await waitFor('document.readyState === "complete"')
  await evaluate(`sessionStorage.setItem('ruojing.session:${base}', '${token}'); history.replaceState(null, '', '#/projects/${pid}/gamemind')`)
  await browser.reload()
  const checkImage = () => waitFor('document.querySelector(".ma-evidence img")?.naturalWidth > 0', 'authenticated screenshot')
  const fit = async width => {
    await send('Emulation.setDeviceMetricsOverride', { width, height: width > 690 ? 1000 : 844, deviceScaleFactor: 1, mobile: false })
    await sleep(280)
    const overflowing = await evaluate(`[...document.querySelectorAll('.mind-assets, .mind-assets :is(.modal-body,.modal-footer,.ma-grid,.ma-list,.ma-stack,.ma-row,nav)')]
      .filter(el => el.scrollWidth > el.clientWidth + 1).map(el => [el.className,el.clientWidth,el.scrollWidth,el.innerText.slice(0,40)])`)
    assert.deepEqual(overflowing, [])
  }
  await waitFor('!!document.querySelector("[data-tool=assets]:enabled")', 'GameMind', 30000)
  await click('[data-tool=assets]')
  await waitFor('document.querySelector(".mind-assets")?.innerText.includes("来源一致")', 'asset receipt')
  if (measured) {
    await waitFor('!!document.querySelector(".mind-assets .ma-grid a[href]")', 'authorized measurement link')
    assert.equal(await evaluate(`fetch(document.querySelector('.mind-assets .ma-grid a[href]').href)
      .then(r => r.json()).then(report => report.models[0].facts.triangles)`), 1)
  }
  await fit(1440)
  await browser.screenshot(path.join(output, 'assets.png'))
  await click('[data-view=animation]')
  await waitFor('document.querySelector(".mind-assets")?.innerText.includes("标记一致")', 'marker match')
  assert.ok((await evaluate('document.querySelector(".mind-assets").innerText')).includes('飞行 / 升空'))
  assert.ok((await evaluate('document.querySelector(".ma-clip").innerText')).includes('250 ms'))
  await browser.screenshot(path.join(output, 'motion.png'))
  await click('.ma-grid section:nth-child(2) button.text-button')
  await checkImage()
  await waitFor('document.querySelector(".ma-evidence")?.innerText.includes("score")', 'jump from event to observed step')
  await waitFor('!!document.querySelector(".mind-assets a[href*=report]")', 'authorized replay report')
  assert.equal(await evaluate(`fetch(document.querySelector('.mind-assets a[href*=report]').href)
    .then(r => r.json()).then(report => report.revision)`), revision)
  assert.equal(await evaluate('document.querySelector(".ma-evidence select").value'), '1')
  await browser.screenshot(path.join(output, 'evidence.png'))
  await click('.ma-evidence .secondary')
  await checkImage()
  assert.equal(await evaluate('document.querySelector(".ma-evidence select").value'), '0')
  await click('.ma-evidence .secondary:enabled')
  await evaluate(`(() => {const s=document.querySelector('.ma-budget select');s.value='30';s.dispatchEvent(new Event('change',{bubbles:true}))})()`)
  await waitFor('document.querySelector(".ma-budget")?.innerText.includes("33.3 ms")', 'updated budget')
  await checkImage()
  await evaluate("document.documentElement.dataset.theme='dark'")
  for (const width of [390, 320]) {
    await fit(width)
    await browser.screenshot(path.join(output, 'evidence-' + width + '.png'))
    await click('[data-view=animation]')
    await fit(width)
    await click('[data-view=assets]')
    await fit(width)
    await browser.screenshot(path.join(output, 'assets-' + width + '.png'))
    await click('[data-view=routes]')
    await checkImage()
  }
  await fit(1440)
  await click('[data-view=assets]')
  await click('.ma-grid section:nth-child(2) button.text-button')
  await waitFor(`location.hash.includes('/workspace') && document.querySelector('textarea.file-editor-input')?.value.includes('kite.glb')`, 'source jump')
  assert.deepEqual(await api('runs'), [])
  assert.equal((await api('game-mind')).revision, revision)
  assert.deepEqual(browser.errors, [])
  assert.deepEqual(browser.consoleErrors, [])
  console.log('PASS: GLB receipt, animation event, recording, regression, frames, FPS, editor, mobile and dark mode')
} catch (error) {
  if (browser) await browser.screenshot(path.join(output, 'failure.png')).catch(() => {})
  if (log) console.error(log.slice(-2000))
  throw error
} finally {
  if (browser) await browser.close()
  server.kill()
}
