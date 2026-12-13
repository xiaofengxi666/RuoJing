// Isolated Edge acceptance for the canvas → AI suggestion → source sync → playtest → undo path.
// Run after `npm --prefix web run build`: node core/scripts/verify_canvas_iteration.mjs
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { existsSync } from 'node:fs'
import { cp, mkdir, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const args = new Map()
for (let index = 2; index < process.argv.length; index += 2) args.set(process.argv[index], process.argv[index + 1])
const output = path.resolve(args.get('--output') || path.join(tmpdir(), `ruojing-canvas-iteration-${Date.now()}`))
const executable = args.get('--browser') || process.env.RUOJING_BROWSER ||
  'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'
const venvPython = process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python'
const python = args.get('--python') || process.env.RUOJING_PYTHON ||
  [path.join(root, '.venv', venvPython), path.join(root, 'core/.venv', venvPython)].find(existsSync) || 'python'
await mkdir(output, { recursive: false })
const webDist = path.join(output, 'web')
await cp(path.join(root, 'web', 'dist'), webDist, { recursive: true })
const port = await new Promise(resolve => {
  const server = createServer().listen(0, '127.0.0.1', () => {
    const value = server.address().port
    server.close(() => resolve(value))
  })
})
const base = `http://127.0.0.1:${port}`
const token = 'canvas-iteration-fixture-credential-0123456789abcdef'
const env = { ...process.env, RUOJING_HOME: path.join(output, 'data'), RUOJING_AUTH_TOKEN: token,
  RUOJING_CREATOR_ORIGINS: base, RUOJING_WEB_DIST: webDist, PYTHONIOENCODING: 'utf-8' }
delete env.RUOJING_CREATOR_HOSTS
const core = spawn(python, ['-B', 'scripts/serve_canvas_creation_acceptance.py', '--port', String(port), '--hold-runs'], {
  cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'],
})
let log = ''
let browser
const checks = []
const mark = label => { checks.push(label); console.log('PASS: ' + label) }
core.stdout.on('data', chunk => { log += chunk.toString() })
core.stderr.on('data', chunk => { log += chunk.toString() })

async function call(method, endpoint, body) {
  const response = await fetch(base + endpoint, {
    method,
    headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  assert.ok(response.ok, `${method} ${endpoint}: ${await response.clone().text()}`)
  return response.json()
}

async function waitUntil(predicate, label, timeoutMs = 10_000) {
  const deadline = Date.now() + timeoutMs
  while (Date.now() < deadline) {
    if (await predicate()) return
    await sleep(100)
  }
  throw Error(`Timed out waiting for ${label}`)
}

async function waitCanvas(pid, predicate, label) {
  let latest
  await waitUntil(async () => {
    latest = (await call('GET', `/api/projects/${pid}/canvas`)).doc
    return predicate(latest)
  }, label)
  return latest
}

async function pressGame(inspect, selector) {
  const { send, evaluate } = browser
  const outer = await evaluate(`(() => {
    const frame = document.querySelector('.st-frame')
    frame.scrollIntoView({ block: 'center', behavior: 'instant' })
    const rect = frame.getBoundingClientRect()
    return { x: rect.left + frame.clientLeft, y: rect.top + frame.clientTop }
  })()`)
  const inner = await inspect(`(() => {
    const control = document.querySelector(${JSON.stringify(selector)})
    if (!control) return null
    control.scrollIntoView({ block: 'nearest', behavior: 'instant' })
    const rect = control.getBoundingClientRect()
    return { x: rect.x + rect.width / 2, y: rect.y + rect.height / 2 }
  })()`)
  assert.ok(inner, `Missing game control ${selector}`)
  const point = { x: outer.x + inner.x, y: outer.y + inner.y, button: 'left', clickCount: 1 }
  for (const type of ['mousePressed', 'mouseReleased']) await send('Input.dispatchMouseEvent', { type, ...point })
}

async function openGameFrame() {
  const { send, evaluate, waitFor } = browser
  await waitFor('!!document.querySelector(".st-frame")', 'stage iframe')
  const frameUrl = await evaluate('document.querySelector(".st-frame").src')
  const isGameFrame = candidate => candidate.url === frameUrl || candidate.url.split('#')[0] === frameUrl.split('#')[0]
  for (let attempt = 0; attempt < 80; attempt++) {
    const { frameTree } = await send('Page.getFrameTree')
    let frame = frameTree.childFrames?.find(item => isGameFrame(item.frame))?.frame
    let session
    if (!frame) {
      const { targetInfos } = await send('Target.getTargets')
      const target = targetInfos.find(info => info.type === 'iframe' && isGameFrame(info))
      if (target) {
        session = (await send('Target.attachToTarget', { targetId: target.targetId, flatten: true })).sessionId
        frame = (await send('Page.getFrameTree', {}, session)).frameTree.frame
      }
    }
    if (frame) {
      const { executionContextId } = await send('Page.createIsolatedWorld',
        { frameId: frame.id, worldName: 'canvas-iteration-acceptance' }, session)
      const inspect = async expression => {
        const result = await send('Runtime.evaluate',
          { expression, contextId: executionContextId, returnByValue: true }, session)
        assert.equal(result.exceptionDetails, undefined, JSON.stringify(result.exceptionDetails))
        return result.result.value
      }
      for (let trial = 0; trial < 80; trial++) {
        if (await inspect('!!document.querySelector("#start, #right") && !!document.querySelector(".ice-board")')) return inspect
        await sleep(100)
      }
      throw Error(`Game controls did not render: ${await inspect('document.body.innerText')}`)
    }
    await sleep(100)
  }
  throw Error('Game iframe did not load')
}

try {
  let ready = false
  for (let attempt = 0; attempt < 100; attempt++) {
    try { if ((await fetch(base + '/api/health')).ok) { ready = true; break } } catch { /* Wait for the isolated server. */ }
    if (core.exitCode !== null) break
    await sleep(150)
  }
  assert.ok(ready, log)

  await call('PUT', '/api/settings', { creation: { engine: 'web', dimension: '2d', mode: 'agent',
    project_directory: path.join(output, 'projects') } })
  const { id: batchPid } = await call('POST', '/api/projects', { name: '多节点建议验收', engine: 'web', dimension: '2d' })
  await call('POST', '/api/acceptance/canvas-workflow', { pid: batchPid, assist_behaviors: {
    '快规则': { delay_ms: 150 },
    '慢规则': { delay_ms: 2200 },
    '失败规则': { delay_ms: 350, failures: 1 },
  } })
  const rules = ['快规则', '慢规则', '失败规则'].map((name, index) => ({
    id: `rule_${index}`, type: 'rule', name, x: 200 + index * 360, y: 420,
    data: { when: '玩家滑行', then: '记录一次滑行', enabled: true },
    synced: { when: '玩家滑行', then: '记录一次滑行', enabled: true },
  }))
  await call('PUT', `/api/projects/${batchPid}/canvas`, { doc: { nodes: rules, edges: [] }, expected_revision: null })
  const { project } = await call('POST', '/api/templates/tpl_00000000100e/remix', { name: '冰湖滑行 · 画布链路验收' })
  const pid = project.id

  browser = await openBrowser({ executable, profile: path.join(output, 'edge'), width: 1600, height: 1050 })
  const { send, screenshot } = browser
  const evaluate = async expression => {
    const result = await send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true, userGesture: true })
      .catch(error => { throw Error(`Browser evaluation failed for ${expression}: ${error.message}`) })
    if (result.exceptionDetails) throw Error(`Browser evaluation failed for ${expression}: ${JSON.stringify(result.exceptionDetails)}`)
    return result.result.value
  }
  const waitFor = (expressionOrCheck, label, timeoutMs = 10_000) => waitUntil(
    () => typeof expressionOrCheck === 'string' ? evaluate(expressionOrCheck) : expressionOrCheck(), label, timeoutMs)
  const click = async (selector, touch = false) => {
    const point = await evaluate(`(() => {
      const element = document.querySelector(${JSON.stringify(selector)})
      if (!element) throw Error('Missing control ' + ${JSON.stringify(selector)})
      element.scrollIntoView({ block: 'center' })
      const rect = element.getBoundingClientRect()
      return { x: rect.x + rect.width / 2, y: rect.y + rect.height / 2 }
    })()`)
    if (touch) {
      await send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ ...point, id: 1 }] })
      await send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] })
    } else {
      await send('Input.dispatchMouseEvent', { type: 'mousePressed', ...point, button: 'left', clickCount: 1 })
      await send('Input.dispatchMouseEvent', { type: 'mouseReleased', ...point, button: 'left', clickCount: 1 })
    }
  }
  await send('Page.addScriptToEvaluateOnNewDocument', { source: `
    sessionStorage.setItem(${JSON.stringify('ruojing.session:' + base)}, ${JSON.stringify(token)});
  ` })
  await send('Page.navigate', { url: base + '/#/canvas/' + batchPid })
  await waitFor(`!!document.querySelector('.cv-node[data-node="rule_0"]')`, 'batch proposal canvas')
  const header = id => `.cv-node[data-node="${id}"] .cv-node-head strong`
  const clickModified = async (selector, modifiers) => {
    const point = await evaluate(`(() => {
      const element = document.querySelector(${JSON.stringify(selector)})
      if (!element) throw Error('Missing control ' + ${JSON.stringify(selector)})
      element.scrollIntoView({ block: 'center' })
      const rect = element.getBoundingClientRect()
      return { x: rect.x + rect.width / 2, y: rect.y + rect.height / 2 }
    })()`)
    for (const type of ['mousePressed', 'mouseReleased'])
      await send('Input.dispatchMouseEvent', { type, ...point, button: 'left', clickCount: 1, modifiers })
  }

  await click(header('rule_0'))
  await clickModified(header('rule_1'), 8)
  await clickModified(header('rule_2'), 8)
  await waitFor(`document.querySelectorAll('.cv-selection-frame').length === 1`, 'three-node selection')
  await click('.cv-selection-toolbar [aria-label="AI 编辑所选节点"]')
  await waitFor(`document.querySelectorAll('.cv-chosen > span').length === 3`, 'three selected rules attached to the composer')
  await evaluate(`document.querySelector('.cv-instruction').focus()`)
  await send('Input.insertText', { text: '统一整理这三条规则的触发条件' })
  await click('.cv-assistant-composer > button.primary')
  await waitFor(`!!document.querySelector('.cv-proposal') && !!document.querySelector('.cv-assist-card.status-failed') && !!document.querySelector('.cv-assist-card.status-drawing')`,
    'completed suggestion appears while another node is drawing and a third has failed', 5000)
  assert.ok(await evaluate(`document.querySelector('.cv-node[data-node="rule_0"]').innerText.includes('持有两把钥匙')`))
  mark('A fast node proposal is visible while the slower response is still running; the failed node has its own status')
  await waitFor(`!!document.querySelector('.cv-ai-failures button') && document.querySelector('.cv-node[data-node="rule_1"]').innerText.includes('持有两把钥匙')`,
    'successful results and isolated failure retained')
  await click('.cv-ai-failures button')
  await waitFor(`!document.querySelector('.cv-ai-failures') && document.querySelectorAll('.cv-proposal .cv-pending > li').length === 3`,
    'only the failed suggestion retried')
  await evaluate(`document.querySelector('.cv-proposal-review').open = true`)
  assert.equal(await evaluate(`document.querySelector('[aria-label="采纳快规则"]').disabled`), false)
  await evaluate(`document.querySelector('[aria-label="采纳快规则"]').click()`)
  await waitFor(`!document.querySelector('[aria-label="采纳快规则"]').checked`, 'deselect individual proposal')
  await evaluate(`document.querySelector('[aria-label="采纳慢规则"]').click()`)
  await waitFor(`!document.querySelector('[aria-label="采纳快规则"]').checked && !document.querySelector('[aria-label="采纳慢规则"]').checked`,
    'keep separate proposal selections')
  await evaluate(`document.querySelector('[aria-label="采纳慢规则"]').click()`)
  await waitFor(`document.querySelector('[aria-label="采纳慢规则"]').checked`, 'restore second proposal selection')
  assert.equal(await evaluate(`document.querySelector('[aria-label="采纳快规则"]').checked`), false)
  await click('.cv-proposal-result-actions .cv-proposal-discard')
  mark('Retry adds the missing suggestion without losing completed proposals, and individual selections remain editable')

  assert.equal((await call('GET', `/api/projects/${pid}/canvas`)).doc, null)
  await evaluate(`(() => {
    const fetchGame = window.fetch
    const gate = new Promise(resolve => {
      window.releaseCanvasProduction = () => { window.fetch = fetchGame; resolve() }
    })
    window.fetch = async (input, options) => {
      if (String(input).endsWith(${JSON.stringify('/api/projects/' + pid + '/canvas/production')})
          && !JSON.parse(options.body).parameters_only) {
        window.canvasProductionWaiting = true
        await gate
      }
      return fetchGame(input, options)
    }
    window.canvasAcceptanceRoutes = [location.hash]
    const recordRoute = () => {
      if (window.canvasAcceptanceRoutes.at(-1) !== location.hash) window.canvasAcceptanceRoutes.push(location.hash)
    }
    for (const method of ['pushState', 'replaceState']) {
      const original = history[method].bind(history)
      history[method] = (...args) => { original(...args); recordRoute() }
    }
    addEventListener('hashchange', recordRoute)
    addEventListener('popstate', recordRoute)
  })()`)
  const opened = performance.now()
  await evaluate(`(() => {
    const picker = document.querySelector('.cv-project select')
    picker.value = ${JSON.stringify(pid)}
    picker.dispatchEvent(new Event('change', { bubbles: true }))
  })()`)
  await waitFor(`Array.from(document.querySelectorAll('.cv-params .cv-node-head strong')).some(el => el.textContent === '玩法参数')`,
    'the real template produces its editable parameters', 20_000)
  const firstObjectMs = Math.round(performance.now() - opened)
  const glide = doc => doc?.nodes.flatMap(node => node.data.items ?? []).find(item => item.binding?.parameter === 'glide_range')
  const initial = await waitCanvas(pid, doc => glide(doc)?.value === 9, 'template values saved to canvas')
  const paramsId = initial.nodes.find(node => node.data.items?.some(item => item.binding?.parameter === 'glide_range')).id
  assert.equal(initial.nodes.find(node => node.id === paramsId).data.items.length, 4)
  assert.ok(!initial.game_source_revision)
  await click(header(paramsId))
  await waitFor(`document.querySelectorAll('.cv-chosen > span').length === 1 && document.querySelector('.cv-chosen').innerText.includes('玩法参数')`,
    'glide rule selected')
  await waitFor('window.canvasProductionWaiting', 'full extraction requested in the background')
  mark('The four real parameters of an untouched Ice Drift remix are editable before full extraction returns')
  await evaluate('window.releaseCanvasProduction()')
  const full = await waitCanvas(pid, doc => !!doc?.game_source_revision, 'full graph merged')
  assert.deepEqual(full.nodes.filter(n => n.source_key === 'json:tuning.json:parameters').map(n => n.id), [paramsId])
  assert.equal(await evaluate(`document.querySelector('.cv-node[data-node="${paramsId}"]')?.classList.contains('selected')
    && document.querySelector('.cv-chosen')?.innerText.includes('玩法参数')`), true)
  mark('Merging the full graph keeps the parameter table selected and attached to the composer')
  await evaluate(`document.querySelector('.cv-instruction').focus()`)
  await send('Input.insertText', { text: '每次最多滑一格' })
  await click('.cv-assistant-composer > button.primary')
  await waitFor(`!!document.querySelector('.cv-proposal-review')`, 'glide suggestion review')
  await evaluate(`document.querySelector('.cv-proposal-review').open = true`)
  await waitFor(`Array.from(document.querySelectorAll('.cv-proposal .cv-diff li')).some(row =>
    row.querySelector('span')?.textContent === '单次滑距上限'
    && row.querySelector('del')?.textContent === '9 格' && row.querySelector('ins')?.textContent === '1 格')`,
    'glide rule diff shows 9 → 1')
  await screenshot(path.join(output, 'canvas-diff.png'))
  mark('Selecting the glide rule and asking for one-tile movement produces the editable 9 → 1 diff')

  const accepted = performance.now()
  await click('.cv-proposal-result-actions button.primary')
  await waitFor(`document.querySelector('.modal-title')?.textContent === '同步到游戏'`, 'sync confirmation')
  await waitFor(`!!document.querySelector('.modal-footer .primary') && !document.querySelector('.modal-footer .primary').disabled`, 'sync ready')
  const confirmed = performance.now()
  await click('.modal-footer .primary')
  const receipt = '[aria-label="上次玩法参数同步"]'
  await waitFor(`!document.querySelector('.modal-backdrop') && !!document.querySelector('${receipt} button')`,
    'sync dialog closes and the versioned result is actionable')
  const version = await evaluate(`document.querySelector('${receipt} code').textContent`)
  assert.equal(await evaluate(`document.querySelector('${receipt} .cv-edit-badge').textContent`), 'AI')
  assert.equal(await evaluate(`document.querySelector('${receipt} del').textContent`), '9 格')
  assert.equal(await evaluate(`document.querySelector('${receipt} ins').textContent`), '1 格')
  await click(receipt + ' button')
  await waitFor(`!!document.querySelector('.st-frame')`, 'same-workspace playtest stage')
  let inspect = await openGameFrame()
  const playable = performance.now()
  const history = await call('GET', `/api/projects/${pid}/versions`)
  assert.equal(history.versions.find(v => v.id === version)?.kind, 'game_tuning')
  const source = await call('GET', `/api/projects/${pid}/game-tuning`)
  assert.equal(source.parameters.find(item => item.id === 'glide_range')?.value, 1)
  const runs = await call('GET', `/api/projects/${pid}/runs`)
  assert.deepEqual(runs, [])
  mark('The accepted canvas value is written to tuning.json without starting an expert run')
  await waitCanvas(pid, doc => glide(doc)?.value === 1, 'canvas accepts synced value')
  await pressGame(inspect, '#start')
  await pressGame(inspect, '#right')
  const position = `([...document.querySelectorAll('.ice-board .floe')].findIndex(cell => cell.querySelector('img.skater')))`
  assert.equal(await inspect(position), 11, 'the edited game stops after one tile')
  assert.ok(await evaluate(`location.hash.includes(${JSON.stringify('/canvas/')})`), 'playtest stays inside the canvas workspace')
  await screenshot(path.join(output, 'playtest-one-tile.png'))
  mark('One move in the in-workspace playtest lands one tile away')

  await waitFor(`!!document.querySelector('button[aria-label="撤销上次数值同步"]:enabled')`, 'saved tuning undo available')
  const frameBeforeUndo = await evaluate(`document.querySelector('.st-frame').src`)
  await click('button[aria-label="撤销上次数值同步"]')
  await waitFor(async () => {
    const tuning = await call('GET', `/api/projects/${pid}/game-tuning`)
    return tuning.parameters.find(item => item.id === 'glide_range')?.value === 9 && !tuning.can_undo
  }, 'undo restores original tuning')
  await waitCanvas(pid, doc => glide(doc)?.value === 9 && glide(doc)?.binding.expected === 9, 'undo restores canvas value and binding')
  await waitFor(`!!document.querySelector('.st-frame') && document.querySelector('.st-frame').src !== ${JSON.stringify(frameBeforeUndo)}`,
    'the open playtest automatically reloads after undo')
  inspect = await openGameFrame()
  await pressGame(inspect, '#start')
  await pressGame(inspect, '#right')
  assert.equal(await inspect(position), 12, 'restored game slides two tiles to the bank')
  await screenshot(path.join(output, 'playtest-restored.png'))
  mark('Undo restores 9 in both the canvas and game, and replay lands at the original position')

  await click('.st-back')
  await waitFor(`!!document.querySelector('.cv-node[data-node="${paramsId}"].selected')`, 'return to the selected parameter node')
  await evaluate(`Array.from(document.querySelectorAll('.cv-project-tools button'))
    .find(button => button.innerText.includes('项目对话'))?.click()`)
  await waitFor(`!!document.querySelector('.cv-conversation-drawer')`, 'project conversation drawer')
  await click(header(paramsId))
  assert.equal(await evaluate(`document.querySelector('.cv-node[data-node="${paramsId}"]').classList.contains('selected')`), true)
  await click('.cv-conversation-drawer button[aria-label="关闭项目对话"]')
  mark('Project conversation opens beside the canvas, which remains selectable')

  const [previousRoute, ...routes] = await evaluate('window.canvasAcceptanceRoutes')
  assert.equal(previousRoute, '#/canvas/' + batchPid)
  assert.deepEqual(routes, ['#/canvas/' + pid])
  await click('.rail button[aria-label="创作首页"]')
  await waitFor(`!!document.querySelector('[aria-label="游戏创意"]:enabled')`, 'home idea composer')
  const idea = '在冰湖上滑行，抵达旗标就获胜'
  await evaluate(`document.querySelector('[aria-label="游戏创意"]').focus()`)
  await send('Input.insertText', { text: idea })
  await waitFor(`!!document.querySelector('[aria-label="开始制作"]:enabled')`, 'home creation ready')
  const submitted = performance.now()
  for (const type of ['keyDown', 'keyUp']) {
    await send('Input.dispatchKeyEvent', { type, key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13, modifiers: 2 })
  }
  const homeField = '.cv-game textarea[aria-label="游戏玩法"]:enabled'
  await waitFor(`document.querySelector(${JSON.stringify(homeField)})?.value === ${JSON.stringify(idea)}`,
    'home brief in an editable game node', 20_000)
  const homeToGameNodeMs = Math.round(performance.now() - submitted)
  await waitFor(`!!document.querySelector('.cv-conversation-drawer')`, 'home creation opens its project conversation')
  await click(homeField)
  assert.ok(await evaluate(`document.activeElement.matches(${JSON.stringify(homeField)})`), 'game brief receives focus beside the conversation')
  const homePid = await evaluate(`document.querySelector('.cv-project select').value`)
  const [homeRun] = await call('GET', `/api/projects/${homePid}/runs`)
  assert.equal(await evaluate('location.hash'), `#/canvas/${homePid}?run=${homeRun.id}`)
  mark('Submitting an idea on the home page opens its editable game brief and project conversation before expert execution')
  assert.deepEqual(browser.errors, [])
  assert.deepEqual(browser.consoleErrors, [])
  const report = { passed: true, checks, tuning_expert_runs: runs.length, suggestion_provider: 'isolated fixture', source_value: 9, edited_value: 1,
    home_expert_execution_held: true,
    home_submit_to_editable_game_node_ms: homeToGameNodeMs,
    open_to_parameter_node_ms: firstObjectMs, accept_to_game_controls_ms: Math.round(playable - accepted),
    confirm_sync_to_game_controls_ms: Math.round(playable - confirmed), workspace_route_changes: routes.length - 1, version,
    first_landing: 11, restored_landing: 12, errors: browser.errors, console_errors: browser.consoleErrors, output }
  await writeFile(path.join(output, 'acceptance.json'), JSON.stringify(report, null, 2) + '\n')
  console.log(JSON.stringify(report, null, 2))
} catch (error) {
  if (browser) {
    await browser.screenshot(path.join(output, 'failure.png')).catch(() => {})
    await writeFile(path.join(output, 'failure-dom.txt'), await browser.evaluate('document.body.innerText').catch(() => ''))
    await writeFile(path.join(output, 'failure-errors.json'), JSON.stringify({ errors: browser.errors,
      consoleErrors: browser.consoleErrors }, null, 2))
  }
  await writeFile(path.join(output, 'server.log'), log)
  console.error('Acceptance artifacts:', output)
  throw error
} finally {
  await browser?.close()
  if (core.exitCode === null && core.signalCode === null) {
    const exited = once(core, 'exit')
    core.kill()
    await exited
  }
  await writeFile(path.join(output, 'server.log'), log)
}
