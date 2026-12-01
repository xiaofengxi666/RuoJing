import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import { once } from 'node:events'
import { mkdir, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const args = new Map()
for (let i = 2; i < process.argv.length; i += 2) args.set(process.argv[i], process.argv[i + 1])
const executable = args.get('--browser') || process.env.RUOJING_BROWSER
assert.ok(executable, 'Pass --browser or set RUOJING_BROWSER')
const python = args.get('--python') || process.env.RUOJING_PYTHON || 'python'
const output = path.resolve(args.get('--output') || path.join(root, '.validation', 'game-tuning-' + Date.now()))
const parent = path.dirname(output)
if (parent !== path.parse(output).root) await mkdir(parent, { recursive: true })
await mkdir(output)
const port = await new Promise(resolve => {
  const socket = createServer().listen(0, '127.0.0.1', () => {
    const { port } = socket.address()
    socket.close(() => resolve(port))
  })
})
const base = 'http://127.0.0.1:' + port
const token = randomBytes(24).toString('hex')
const core = spawn(python, ['-B', '-m', 'uvicorn', 'ruojing.app:app', '--host', '127.0.0.1', '--port', String(port)], {
  cwd: path.join(root, 'core'), windowsHide: true, stdio: ['ignore', 'ignore', 'pipe'],
  env: { ...process.env, RUOJING_HOME: path.join(output, 'data'), RUOJING_WEB_DIST: path.join(root, 'web', 'dist'),
    RUOJING_AUTH_TOKEN: token, RUOJING_CREATOR_ORIGINS: base, RUOJING_CREATOR_HOSTS: '127.0.0.1,localhost',
    RUOJING_BROWSER: executable, PYTHONIOENCODING: 'utf-8', PYTHONDONTWRITEBYTECODE: '1' },
})
let log = '', browser
core.stderr.on('data', chunk => { log += chunk })
const request = (url, method = 'GET', body) => fetch(base + url, {
  method, headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' },
  body: body === undefined ? undefined : JSON.stringify(body),
})
async function api(...args) {
  const response = await request(...args)
  assert.ok(response.ok, args[0] + ' → ' + response.status + ' ' + await response.clone().text())
  return response.json()
}

const frame = 'iframe.play-frame'
const slider = 'input[data-tuning-id="glide_range"]'
const save = '.game-tuning-panel button.primary'
const undo = '.game-tuning-panel button.secondary'
const position = `[...document.querySelectorAll('.ice-board .floe')].findIndex(cell => cell.querySelector('img.skater'))`
const glideRange = ({ parameters }) => parameters.find(item => item.id === 'glide_range').value

async function openGameFrame() {
  const { send, evaluate, waitFor } = browser
  await waitFor(`!!document.querySelector('${frame}')`)
  const frameUrl = await evaluate(`document.querySelector('${frame}').src`)
  assert.notEqual(new URL(frameUrl).origin, base)
  const gameFrame = candidate => candidate.url === frameUrl || candidate.url.split('#')[0] === frameUrl.split('#')[0]
  for (let attempt = 0; attempt < 80; attempt++) {
    const { frameTree } = await send('Page.getFrameTree')
    let found = frameTree.childFrames?.find(({ frame }) => gameFrame(frame))?.frame
    let session
    if (!found) {
      const { targetInfos } = await send('Target.getTargets')
      const target = targetInfos.find(info => info.type === 'iframe' && gameFrame(info))
      if (target) {
        session = (await send('Target.attachToTarget', { targetId: target.targetId, flatten: true })).sessionId
        found = (await send('Page.getFrameTree', {}, session)).frameTree.frame
      }
    }
    if (found) {
      const { executionContextId } = await send('Page.createIsolatedWorld',
        { frameId: found.id, worldName: 'game-tuning-acceptance' }, session)
      const inspect = async expression => {
        const reply = await send('Runtime.evaluate', { expression, contextId: executionContextId, returnByValue: true }, session)
        assert.equal(reply.exceptionDetails, undefined, JSON.stringify(reply.exceptionDetails))
        return reply.result.value
      }
      for (let trial = 0; trial < 80; trial++) {
        if (await inspect('!!document.querySelector("#start, #right")')) return inspect
        await sleep(100)
      }
      throw Error('Game controls did not render')
    }
    await sleep(100)
  }
  throw Error('Game iframe did not load')
}

async function pressGame(inspect, selector) {
  const { send, evaluate } = browser
  const outer = await evaluate(`(() => { const el = document.querySelector('${frame}');
    el.scrollIntoView({ block: 'center', behavior: 'instant' }); const r = el.getBoundingClientRect();
    return { x: r.left + el.clientLeft, y: r.top + el.clientTop }; })()`)
  const inner = await inspect(`(() => { const el = document.querySelector('${selector}');
    if (!el) return null; el.scrollIntoView({ block: 'nearest', behavior: 'instant' }); const r = el.getBoundingClientRect();
    return { x: r.x + r.width / 2, y: r.y + r.height / 2 }; })()`)
  assert.ok(inner, 'Missing game control ' + selector)
  const point = { x: outer.x + inner.x, y: outer.y + inner.y, button: 'left', clickCount: 1 }
  for (const type of ['mousePressed', 'mouseReleased']) await send('Input.dispatchMouseEvent', { type, ...point })
}

try {
  let ready
  for (let attempt = 0; attempt < 100; attempt++) {
    try { if ((await fetch(base + '/api/health')).ok) { ready = true; break } } catch { /* wait for bind */ }
    if (core.exitCode !== null) break
    await sleep(150)
  }
  assert.ok(ready, log)
  const { project } = await api('/api/templates/tpl_00000000100e/remix', 'POST', { name: '冰湖滑行 · 调参验收' })
  const endpoint = '/api/projects/' + project.id
  const before = await api(endpoint + '/game-tuning')
  assert.equal(before.parameters.length, 4)
  assert.equal(glideRange(before), 9)

  browser = await openBrowser({ executable, profile: path.join(output, 'edge'), height: 1000 })
  const { send, evaluate, waitFor, click } = browser
  await send('Page.navigate', { url: base })
  await waitFor('document.readyState === "complete"')
  await evaluate(`sessionStorage.setItem(${JSON.stringify('ruojing.session:' + base)}, ${JSON.stringify(token)});
    localStorage.setItem('ruojing.view','project'); localStorage.setItem('ruojing.tab','play');
    localStorage.setItem('ruojing.lastProject',${JSON.stringify(project.id)});`)
  await send('Page.reload')
  await waitFor('!!document.querySelector(".panel-toolbar button[aria-expanded]")')
  await click('.panel-toolbar button[aria-expanded]')
  await waitFor(`!!document.querySelector('.game-tuning-panel:not([hidden]) ${slider}:enabled')`)
  let inspect = await openGameFrame()
  await pressGame(inspect, '#start')
  assert.equal(await inspect(position), 10)
  await pressGame(inspect, '#right')
  assert.equal(await inspect(position), 12)

  const line = await evaluate(`(() => { const el = document.querySelector('${slider}');
    el.scrollIntoView({ block: 'center', behavior: 'instant' }); const r = el.getBoundingClientRect();
    return { left: r.left + 2, right: r.right - 8, y: r.y + r.height / 2 }; })()`)
  const started = performance.now()
  await send('Input.dispatchMouseEvent', { type: 'mousePressed', x: line.right, y: line.y, button: 'left', buttons: 1, clickCount: 1 })
  await send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: line.left, y: line.y, button: 'left', buttons: 1 })
  await send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: line.left, y: line.y, button: 'left', clickCount: 1 })
  await waitFor(`document.querySelector('${slider}').valueAsNumber === 1 && !document.querySelector('${save}').disabled`, 'live glide range', 900)
  assert.equal(await inspect(position), 12)
  await pressGame(inspect, '#down')
  const observedMs = Math.round(performance.now() - started)
  assert.equal(await inspect(position), 21, 'The current piece moves down one tile in the same round')
  assert.ok(observedMs <= 1000, 'Live gameplay result took ' + observedMs + ' ms')
  assert.equal(glideRange(await api(endpoint + '/game-tuning')), 9)
  await browser.screenshot(path.join(output, 'live-tuning.png'))
  console.log('Same round: changed glide to one tile and observed the new landing in ' + observedMs + ' ms')

  await click(save)
  await waitFor(`!!document.querySelector('${undo}:enabled')`, 'new saved preview')
  const stored = await api(endpoint + '/game-tuning')
  assert.notEqual(stored.current_revision, before.current_revision)
  const file = async () => JSON.parse((await api(endpoint + '/file?path=tuning.json')).content)
  assert.equal(glideRange(await file()), 1)
  const versions = async () => (await api(endpoint + '/versions')).versions
  const savedVersion = (await versions()).find(version => version.kind === 'game_tuning')
  assert.ok(savedVersion)
  assert.equal((await request(endpoint + '/game-tuning', 'PUT', {
    expected_revision: before.current_revision, values: { glide_range: 3 },
  })).status, 409)
  assert.equal(glideRange(await file()), 1)
  await send('Page.reload')
  await waitFor('!!document.querySelector(".panel-toolbar button[aria-expanded]")')
  await click('.panel-toolbar button[aria-expanded]')
  await waitFor(`!!document.querySelector('${undo}:enabled') && document.querySelector('${slider}').valueAsNumber === 1`)
  inspect = await openGameFrame()
  await pressGame(inspect, '#start')
  await pressGame(inspect, '#right')
  assert.equal(await inspect(position), 11)
  console.log('Reload uses tuning.json from the saved version, and stale writes return 409')

  await click(undo)
  await waitFor(`document.querySelector('${slider}:enabled')?.valueAsNumber === 9`, 'restored preview')
  inspect = await openGameFrame()
  await pressGame(inspect, '#start')
  await pressGame(inspect, '#right')
  assert.equal(await inspect(position), 12)
  assert.equal(glideRange(await file()), 9)
  const undoVersion = (await versions()).find(version => version.kind === 'game_tuning_undo')
  assert.equal(undoVersion?.parent_id, savedVersion.id)
  assert.deepEqual(browser.errors, [])
  assert.deepEqual(await api(endpoint + '/runs'), [])
  await writeFile(path.join(output, 'acceptance.json'), JSON.stringify({
    passed: true, observed_ms: observedMs, saved_version: savedVersion.id, undo_version: undoVersion.id,
    original_revision: before.current_revision, saved_revision: stored.current_revision, model_tasks: 0,
    landing: { original_right: 12, live_down: 21, saved_right: 11, restored_right: 12 },
  }, null, 2) + '\n')
  console.log(output)
} finally {
  await browser?.close()
  if (core.exitCode === null && core.signalCode === null) {
    const exited = once(core, 'exit')
    core.kill()
    await exited
  }
}
