// Exercise both entry points against an isolated real Web project with model calls disabled.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { randomUUID } from 'node:crypto'
import { mkdir, readFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', 'world-source-' + Date.now())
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
  '--output', home, '--port', String(port), ...(process.argv.includes('--engines') ? ['--world-engines'] : [])], {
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
  const { project_id: pid, dsl_id, godot_id } = JSON.parse(await readFile(path.join(home, 'manifest.json'), 'utf8'))
  const api = async (route, body, id = pid) => {
    const response = await fetch(`${base}/api/projects/${id}/${route}`, {
      method: body ? 'POST' : 'GET', body: JSON.stringify(body),
      headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
    })
    if (!response.ok) throw Error(await response.text())
    return response.json()
  }
  const { revision } = await api('world-model')
  const { item } = await api('playtest-baselines/record', {
    name: '向右移动一格', expected_revision: revision, seed: 0,
    events: [{ kind: 'click', selector: '[data-action="start"]' }, { kind: 'key', code: 'ArrowRight' }],
    expect: { area: 'progress', path: 'moves', value: 1 },
  })
  const original = await api('world-model')
  browser = await openBrowser({ executable, profile: path.join(output, 'edge'), width: 1440, height: 1080 })
  const { send, evaluate, waitFor, click } = browser
  await send('Page.navigate', { url: base })
  await waitFor('document.readyState === "complete"')
  await evaluate(`sessionStorage.setItem('ruojing.session:${base}', '${token}'); history.replaceState(null, '', '#/projects/${pid}/gamemind')`)
  await browser.reload()
  async function selectMoves(selector) {
    await waitFor(`!!document.querySelector('${selector}:enabled')`, 'world control', 30000)
    await click(selector)
    await waitFor('!!document.querySelector(".world-list button")')
    await evaluate(`[...document.querySelectorAll('.world-list button')].find(b => b.querySelector('span').textContent === 'moves').click()`)
    await waitFor('document.querySelector(".world-focus strong span")?.textContent === "moves"')
  }
  const fromMind = '.mind-tools [data-tool=world]'
  async function selectPhase() {
    await selectMoves(fromMind)
    await evaluate(`[...document.querySelectorAll('.world-list button')].find(b => b.querySelector('span').textContent === 'phase').click()`)
    await waitFor('document.querySelector(".world-focus strong span")?.textContent === "phase"')
    await click('.world-binding-open')
  }
  await selectMoves(fromMind)
  await sleep(300)
  await browser.screenshot(path.join(output, 'graph.png'))
  await evaluate('document.querySelector(".world-list [aria-pressed=true]").focus()')
  for (const [key, code, index] of [['End', 35, -1], ['Home', 36, 0], ['ArrowDown', 40, 1]]) {
    for (const type of ['keyDown', 'keyUp']) await send('Input.dispatchKeyEvent', { type, key, code: key, windowsVirtualKeyCode: code })
    await waitFor(`(() => { const item = [...document.querySelectorAll('.world-list button')].at(${index})
      return item === document.activeElement && item.getAttribute('aria-pressed') === 'true' &&
        item.querySelector('span').textContent === document.querySelector('.world-focus strong span').textContent })()`)
  }
  await click('.world-filters input')
  await send('Input.insertText', { text: 'missing-name' })
  await waitFor('!!document.querySelector(".world-empty button")')
  await click('.world-empty button')
  await click('.world-list button[title="state:moves"]')
  await send('Emulation.setDeviceMetricsOverride', { width: 320, height: 844, deviceScaleFactor: 1, mobile: false })
  await sleep(250)
  assert.ok(await evaluate(`['.world-model', '.world-model .modal-body', '.world-model .modal-footer', '.world-map']
    .every(selector => { const el = document.querySelector(selector); return el.scrollWidth <= el.clientWidth + 1 })`))
  await browser.screenshot(path.join(output, 'graph-narrow.png'))
  await send('Emulation.clearDeviceMetricsOverride')
  await sleep(150)
  await click('.world-binding-open')
  const write = '.world-binding-site [data-site=write]'
  await waitFor(`[...document.querySelectorAll('${write}')].some(el => el.textContent.includes('src/main.js:20:'))`)
  assert.match(await evaluate('document.querySelector(".world-transitions").innerText'), /ArrowRight[\s\S]*0 → 1[\s\S]*第 2 步/)
  await evaluate('document.querySelector(".world-bindings").scrollIntoView({block:"center"})')
  await sleep(200)
  await browser.screenshot(path.join(output, 'bindings.png'))
  await send('Emulation.setDeviceMetricsOverride', { width: 320, height: 844, deviceScaleFactor: 1, mobile: false })
  await sleep(250)
  await evaluate('document.querySelector(".world-transitions").scrollIntoView({block:"center"})')
  await sleep(150)
  assert.equal(await evaluate(`['.world-bindings', '.world-transitions', '.world-model .modal-body'].every(selector => {
    const el = document.querySelector(selector); return el.scrollWidth <= el.clientWidth + 1
  })`), true)
  await browser.screenshot(path.join(output, 'bindings-narrow.png'))
  await send('Emulation.clearDeviceMetricsOverride')
  await evaluate(`[...document.querySelectorAll('${write}')].find(el => el.textContent.includes('src/main.js:20:')).click()`)
  await waitFor(`(() => { const el = document.querySelector('textarea.file-editor-input')
    return el?.value.slice(el.selectionStart).startsWith('moves++') })()`, 'write location in editor')
  assert.deepEqual(await api('world-model'), original)
  console.log('PASS: static write, recorded conditions, narrow screen, editor position and unchanged graph')
  await evaluate(`location.hash = '#/projects/${pid}/gamemind'`)
  async function inspect(selector) {
    await selectMoves(selector)
    await click('.world-source-open')
    await waitFor('!!document.querySelector(".world-source .source-candidates, .world-source [role=alert]")', 'action and idle', 120000)
    const text = await evaluate('document.querySelector(".world-source").innerText')
    assert.match(text, /move\b/)
    assert.match(text, /src\/main.js:16:10/)
    assert.match(text, /src\/main.js:20:/)
    assert.match(text, /输入线索 · keydown/)
    assert.deepEqual(await evaluate(`[...document.querySelectorAll('.source-outcome dd')].map(node => node.textContent)`), ['0', '1', '0'])
    await waitFor(`document.querySelectorAll('.source-frames img').length > 0 && [...document.querySelectorAll('.source-frames img')].every(img => img.naturalWidth > 0)`)
  }
  await inspect(fromMind)
  await browser.screenshot(path.join(output, 'desktop.png'))
  await click('.source-candidates details summary')
  await waitFor('!!document.querySelector(".source-candidates details[open] button")')
  for (const width of [390, 320]) {
    await send('Emulation.setDeviceMetricsOverride', { width, height: 844, deviceScaleFactor: 1, mobile: false })
    await sleep(250)
    const overflow = await evaluate(`[...document.querySelectorAll('.world-source, .world-source .modal-body, .world-source .modal-footer, .source-candidates article')]
      .filter(el => el.scrollWidth > el.clientWidth + 1).map(el => el.className)`)
    assert.deepEqual(overflow, [])
    await browser.screenshot(path.join(output, 'narrow-' + width + '.png'))
  }
  await send('Emulation.clearDeviceMetricsOverride')
  await click('.source-candidates article:first-of-type header button')
  await waitFor(`location.hash.includes('/workspace') && document.querySelector('textarea.file-editor-input')?.value.includes('function move')`)
  await waitFor(`(() => { const el = document.querySelector('textarea.file-editor-input')
    return el.value.slice(el.selectionStart).startsWith('move(dx, dy)') })()`, 'editor cursor')
  await evaluate(`location.hash = '#/projects/${pid}/play'`)
  await inspect('.play-preview-column .panel-toolbar button:has(.lucide-orbit)')
  await click('.world-source .modal-footer .primary')
  await waitFor(`[...document.querySelectorAll('textarea')].some(el => el.value.includes('${item.evidence_id}') && el.value.includes('goto_references'))`,
    'editable analysis draft')
  assert.deepEqual(await api('world-model'), original)
  // One recording is enough. No second route is available to infer the other outcome from.
  assert.equal(original.routes.length, 1)
  await evaluate(`location.hash = '#/projects/${pid}/gamemind'`)
  await selectPhase()
  await waitFor('!!document.querySelector(".world-experiment select")', 'generated numeric boundary')
  assert.equal(await evaluate('!!document.querySelector(".world-check-pair")'), false)
  await evaluate(`(() => {
    const el = document.querySelector('.world-experiment select')
    el.selectedIndex = [...el.options].findIndex(o => o.text.includes('ArrowRight') && o.text.includes('y === 1'))
    if (el.selectedIndex < 0) throw Error('missing y boundary')
    el.dispatchEvent(new Event('change', {bubbles:true}))
  })()`)
  await waitFor('document.querySelector(".world-experiment p").innerText.includes("y 从 0 调到 1")')
  assert.equal(await evaluate('document.querySelector(".world-experiment-option input").checked'), false)
  await click('.world-experiment-option input')
  await waitFor('document.querySelector(".world-experiment-option input").checked')
  await click('.world-experiment-run')
  await waitFor('!!document.querySelector(".world-experiment-result, .world-experiment [role=alert]")', 'eight real trials', 120000)
  assert.equal(await evaluate('document.querySelector(".world-experiment-result")?.dataset.status'), 'changed',
    await evaluate('document.querySelector(".world-experiment").innerText'))
  assert.deepEqual(await evaluate(`[...document.querySelectorAll('.world-experiment-result code')].map(el => el.textContent)`),
    ['y=0 → phase="playing"', 'y=1 → phase="lost"'])
  assert.equal(await evaluate('document.querySelector(".world-experiment-result [data-idle]")?.dataset.idle'), 'supported')
  assert.deepEqual(await evaluate(`[...document.querySelectorAll('.world-experiment-idle span')].map(el =>
    el.textContent.includes('phase="playing"') && el.textContent.includes('真 0 / 假 0'))`), Array(4).fill(true))
  assert.deepEqual(await api('world-model'), original)
  for (const width of [1440, 320]) {
    await send('Emulation.setDeviceMetricsOverride', { width, height: width === 320 ? 844 : 1080, deviceScaleFactor: 1, mobile: false })
    await sleep(250)
    await evaluate('document.querySelector(".world-experiment").scrollIntoView({block:"center"})')
    await sleep(150)
    assert.equal(await evaluate(`['.world-experiment', '.world-bindings', '.world-model .modal-body'].every(selector => {
      const el = document.querySelector(selector); return el.scrollWidth <= el.clientWidth + 1
    })`), true)
    await browser.screenshot(path.join(output, 'experiment-' + width + '.png'))
  }
  await send('Emulation.clearDeviceMetricsOverride')
  await click('.world-binding-open')
  await waitFor('!document.querySelector(".world-experiment")')
  await click('.world-binding-open')
  await waitFor('!!document.querySelector(".world-experiment-result[data-status=changed]")', 'saved boundary result')
  assert.ok(await evaluate('!!document.querySelector(".world-experiment-result [data-idle=supported]")'))
  await click('.world-experiment-source button')
  await waitFor(`(() => { const el = document.querySelector('textarea.file-editor-input')
    return el?.value.slice(el.selectionStart).startsWith('y === 1') })()`, 'condition location in editor')
  console.log('PASS: single recording, real boundary intervention, persistence, mobile layout and source link')
  const start = { kind: 'click', selector: '[data-action="start"]' }
  const right = { kind: 'key', code: 'ArrowRight', duration_ms: 100 }
  const down = { kind: 'key', code: 'ArrowDown', duration_ms: 100 }
  for (const [name, events, value] of [['左侧通道', [start, down], 'playing'], ['中间障碍', [start, right, down], 'lost']]) {
    await api('playtest-baselines/record', { name, expected_revision: revision, seed: 0, events,
      expect: { area: 'progress', path: 'phase', value } })
  }
  await evaluate(`location.hash = '#/projects/${pid}/gamemind'`)
  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1080, deviceScaleFactor: 1, mobile: false })
  await selectPhase()
  await waitFor('!!document.querySelector(".world-check-pair")', 'one-variable contrast')
  const pair = await evaluate('document.querySelector(".world-check-pair").innerText')
  assert.match(pair, /建议复验 x/)
  assert.match(pair, /ArrowDown/)
  assert.match(pair, /x=1 → "lost"/)
  assert.match(pair, /x=0 → "playing"/)
  await evaluate('document.querySelector(".world-check-pair").scrollIntoView({block:"center"})')
  await sleep(200)
  await browser.screenshot(path.join(output, 'contrast.png'))
  const ordinary = await api('playtests', { name: '普通试玩 · 右移', seed: 0, steps: [
    { action: 'click', selector: '[data-action="start"]', label: '开始' },
    { action: 'key', key: 'ArrowRight', label: '右移', expect: { area: 'progress', path: 'moves', value: 1 } },
  ] })
  assert.ok(ordinary.ok, JSON.stringify(ordinary.errors))
  const refreshed = await api('world-model')
  assert.deepEqual(refreshed.routes.filter(route => route.source === 'diagnostic').map(route => route.id), [ordinary.id])
  assert.equal(refreshed.revision, revision)
  await click('.world-model .modal-footer .secondary')
  await selectMoves(fromMind)
  await waitFor('document.querySelector(".world-graph .world-note")?.textContent.includes("1 份本版普通试玩")')
  await waitFor('document.querySelector(".world-graph").innerText.includes("普通试玩 · 仅诊断")')
  await browser.screenshot(path.join(output, 'diagnostic.png'))
  console.log('PASS: ordinary play appears on refresh with a separate diagnostic source')
  const openGraph = async id => {
    const { revision } = await api('world-model', undefined, id)
    await evaluate(`location.hash = '#/projects/${id}/gamemind'`)
    await waitFor(`document.querySelector('.mind-heading small')?.title === '${revision}' && !!document.querySelector('[data-tool=world]:enabled')`)
    await click('[data-tool=world]')
    await waitFor(`document.querySelector('.world-revision')?.title === '${revision}'`)
  }
  await click('.world-model .modal-header .icon-btn')
  const remix = await fetch(base + '/api/templates/tpl_00000000ec01/remix', {
    method: 'POST', body: JSON.stringify({name: '潮汐货栈 · 扩容验证'}),
    headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
  })
  if (!remix.ok) throw Error(await remix.text())
  const {project: dock} = await remix.json()
  const purchase = await api('playtests', { name: '初次试购', seed: 42, steps: [
    { action: 'click', selector: '#upgrade', label: '办理扩容', duration_ms: 100 },
  ] }, dock.id)
  assert.ok(purchase.ok)
  const dockGraph = await api('world-model', undefined, dock.id)
  // The API created this project after the app fetched its project list.
  await evaluate(`history.replaceState(null, '', '#/projects/${dock.id}/gamemind')`)
  await browser.reload()
  await waitFor('document.readyState === "complete"')
  await openGraph(dock.id)
  await click('.world-list button[title="state:expanded"]')
  await waitFor('document.querySelector(".world-focus strong span")?.textContent === "expanded"')
  await click('.world-binding-open')
  await waitFor('document.querySelector(".world-experiment p")?.innerText.includes("freight < price")')
  await click('.world-experiment-option input')
  await click('.world-experiment-run')
  await waitFor('!!document.querySelector(".world-experiment-result, .world-experiment [role=alert]")', 'dock intervention', 120000)
  assert.equal(await evaluate('document.querySelector(".world-experiment-result [data-idle]")?.dataset.idle'), 'supported',
    await evaluate('document.querySelector(".world-experiment").innerText'))
  const [rejected, accepted] = await evaluate(`[...document.querySelectorAll('.world-experiment-group')].map(el => el.innerText)`)
  assert.match(rejected, /expanded=false[\s\S]*入口 真 1 \/ 假 0 · 规则比较未执行/)
  assert.match(accepted, /expanded=true[\s\S]*入口 真 0 \/ 假 1 · 规则 真 0 \/ 假 1/)
  assert.deepEqual(await api('world-model', undefined, dock.id), dockGraph)
  await evaluate('document.querySelector(".world-experiment").scrollIntoView({block:"center"})')
  await sleep(200)
  await browser.screenshot(path.join(output, 'dock.png'))
  await click('.world-experiment-source:nth-of-type(2) button')
  await waitFor(`(() => { const el = document.querySelector('textarea.file-editor-input')
    return el?.value.slice(el.selectionStart).startsWith('ship.balance < book.price) return book') })()`, 'rule module source')
  console.log('PASS: browser gate, separate rule counts, unchanged dock graph and module source')
  if (process.argv.includes('--engines')) {
    assert.ok(dsl_id)
    const coin = await api('playtests', { name: '向右拾币', seed: 0, steps: [
      { action: 'key', key: 'ArrowRight', duration_ms: 650, label: '向右' },
    ] }, dsl_id)
    assert.ok(coin.ok)
    await openGraph(dsl_id)
    await click('.world-list button[title="state:states.score"]')
    await waitFor('!!document.querySelector(".world-source-open:enabled")')
    await click('.world-source-open')
    await waitFor('document.querySelector(".source-candidates")?.innerText.includes("main.rj:6:")', 'authored DSL position', 30000)
    assert.equal(await evaluate(`[...document.querySelectorAll('.source-candidates button')].some(b => b.textContent.includes('export/'))`), false)
    await browser.screenshot(path.join(output, 'world-dsl.png'))
    await evaluate(`[...document.querySelectorAll('.source-candidates button')].find(b => b.textContent.includes('main.rj:6:')).click()`)
    await waitFor(`document.querySelector('.dsl-monaco-host[aria-label="编辑 main.rj"] .active-line-number')?.textContent.trim() === '6'
      && document.querySelector('[title="已保存源码的位置"]')?.textContent.includes('第 6 行')`, 'DSL source editor line')
    console.log('PASS: DSL control replay, mapped authoring line and editor')
    if (godot_id) {
      await openGraph(godot_id)
      await click('.world-godot-open')
      await waitFor('!!document.querySelector(".world-godot-alternative summary")', 'Godot routes', 180000)
      await click('.world-godot details summary')
      await click('.world-godot-alternative summary')
      const observed = await evaluate('document.querySelector(".world-godot").innerText')
      assert.match(observed, /按键 Enter[\s\S]*score[\s\S]*0 → 1/)
      assert.match(observed, /不按回车[\s\S]*首次差异在第 2 步[\s\S]*主路线 1，此路线 0/)
      assert.match(await evaluate('document.querySelector(".world-godot-difference").innerText'), /0 → 0/)
      const graph = await api('world-model', undefined, godot_id)
      assert.equal(graph.native.alternatives[0].first_difference, 2)
      assert.deepEqual(graph.routes, [])
      assert.deepEqual(graph.action_stats, {})
      await browser.screenshot(path.join(output, 'world-godot.png'))
      console.log('PASS: native Godot observation, step details and browser evidence separation')
    } else console.log('SKIP: Godot 4 executable unavailable')
  }
  assert.deepEqual(browser.errors, [])
  assert.deepEqual(browser.consoleErrors, [])
  console.log('PASS: two entry points, real action/control replays, frames, positions, mobile layouts, editor and draft')
} catch (error) {
  if (browser) await browser.screenshot(path.join(output, 'failure.png')).catch(() => {})
  if (log) console.error(log.slice(-2000))
  throw error
} finally {
  if (browser) await browser.close()
  server.kill()
}
