// Uses the production UI and isolated local game fixtures. No model, no creator projects.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { randomUUID } from 'node:crypto'
import { mkdir, readFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', 'play-exploration-' + Date.now())
const home = path.join(output, 'data')
await mkdir(home, { recursive: true })
const port = await new Promise(resolve => {
  const socket = createServer().listen(0, '127.0.0.1', () => {
    const number = socket.address().port
    socket.close(() => resolve(number))
  })
})
const base = 'http://127.0.0.1:' + port
const token = randomUUID()
const executable = process.env.RUOJING_BROWSER || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'
const server = spawn(process.env.RUOJING_PYTHON || 'python', ['-B', 'scripts/serve_iteration_acceptance.py',
  '--output', home, '--port', String(port), '--evolution'], {
  cwd: path.join(root, 'core'), windowsHide: true, stdio: ['ignore', 'ignore', 'pipe'],
  env: { ...process.env, RUOJING_AGENT_CORE: '', RUOJING_SWARM_API_KEY: '', RUOJING_AUTH_TOKEN: token, RUOJING_CREATOR_ORIGINS: base, RUOJING_HOME: home,
    RUOJING_WEB_DIST: process.env.RUOJING_WEB_DIST || path.join(root, 'web/dist'), RUOJING_BROWSER: executable, PYTHONIOENCODING: 'utf-8' },
})
let browser, log = ''
server.stderr.on('data', chunk => { log += chunk })
console.log('OUTPUT:', output)
try {
  for (let attempt = 0; attempt < 120; attempt++) {
    try { if ((await fetch(base + '/api/health')).ok) break } catch {}
    if (server.exitCode !== null || attempt === 119) throw Error(log || 'Core failed to start')
    await sleep(180)
  }
  const { tuning_id: pid } = JSON.parse(await readFile(path.join(home, 'manifest.json'), 'utf8'))
  const request = async (route, body) => {
    const response = await fetch(base + '/api/' + route, { method: body ? 'POST' : 'GET', body: JSON.stringify(body),
      headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' } })
    if (!response.ok) throw Error(route + ' ' + await response.text())
    return response.json()
  }
  const api = (route, body) => request('projects/' + pid + route, body)
  const before = await api('/game-tuning')
  const guard = (name, buttons, value) => api('/playtest-baselines/record', { name, expected_revision: before.current_revision, seed: 0,
    events: buttons.map(selector => ({ kind: 'click', selector: '#' + selector })), expect: { area: 'ending', path: 'phase', value } })
  await guard('保留聚光路线', ['start', 'focus', 'light'], 'won')
  browser = await openBrowser({ executable, profile: path.join(output, 'edge'), width: 1440, height: 980 })
  const { send, evaluate, waitFor, click } = browser
  const capture = name => browser.screenshot(path.join(output, name + '.png'))
  const find = selector => `document.querySelector(${JSON.stringify(selector)})`
  const exists = (selector, timeout = 12000) => waitFor('!!' + find(selector), selector, timeout)
  const resize = async (width, height) => {
    await send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: false })
    await sleep(250)
  }
  const set = async (selector, value) => evaluate(`(() => {
    const el = ${find(selector)}
    const select = el.tagName === 'SELECT'
    Object.getOwnPropertyDescriptor(select ? HTMLSelectElement.prototype : HTMLInputElement.prototype, 'value').set.call(el, ${JSON.stringify(value)})
    el.dispatchEvent(new Event(select ? 'change' : 'input', { bubbles: true }))
  })()`)
  const route = id => '#/projects/' + id + '/gamemind'
  await send('Page.navigate', { url: base })
  await waitFor('document.readyState === "complete"')
  await evaluate(`sessionStorage.setItem('ruojing.session:${base}', '${token}'); history.replaceState(null, '', '${route(pid)}')`)
  await browser.reload()
  const fits = async () => assert.deepEqual(await evaluate(`[...document.querySelectorAll('.play-explore, .play-explore :is(.modal-body,.explore-grid,.explore-fields,.explore-line)')]
    .filter(el => el.scrollWidth > el.clientWidth + 1).map(el => el.className)`), [])
  const open = '[data-explore=play]:enabled'
  await exists(open)
  await sleep(300)
  await click(open)
  await exists('.explore-run:enabled')
  const field = number => '.explore-fields label:nth-child(' + number + ') select'
  assert.equal(await evaluate(find(field(4)) + '.value'), 'check')
  assert.equal(await evaluate(find(field(4) + ' option[value=swarmflow]') + '.disabled'), true)
  await set(field(3), 'score')
  await set(field(4), 'local')
  await click('.explore-run')
  await exists('.explore-verify:enabled', 90000)
  await waitFor("document.querySelectorAll('.explore-grid img').length === 3 && [...document.querySelectorAll('.explore-grid img')].every(i => i.naturalWidth > 0)")
  assert.deepEqual(await api('/game-tuning'), before)
  await fits()
  await capture('compare')
  await resize(390, 844)
  await fits()
  await capture('compact')
  await resize(1440, 980)
  await click('.explore-verify')
  await exists('.explore-adopt:enabled', 90000)
  await capture('verify')
  await click('.explore-adopt')
  await exists('.confirm-dialog .primary')
  await click('.confirm-dialog .primary')
  await waitFor('!' + find('.play-explore'), 'adopted')
  const after = await api('/game-tuning')
  assert.equal(after.parameters[0].value, 3)
  assert.equal(after.can_undo, true)
  await browser.reload()
  await evaluate(`location.hash = '${route(pid)}'`)
  await exists('[data-explore=hub]:enabled')
  await sleep(300)
  await click('[data-explore=hub]')
  await exists('.hub-download')
  await send('Browser.setDownloadBehavior', { behavior: 'allow', downloadPath: output })
  await set('.project-hub .explore-fields label:nth-child(2) input', '若境测试')
  await set('.project-hub .explore-fields label:nth-child(3) input', 'rj-light')
  await click('.hub-download')
  await exists('.hub-publish')
  await fits()
  await capture('app')
  await set(field(1), 'swarmskill')
  await set('.project-hub .explore-fields label:nth-child(3) input', 'rj-team')
  await click('.hub-download')
  await exists('.hub-publish')
  await resize(390, 844)
  await fits()
  await capture('skill')
  for (const slug of ['rj-light', 'rj-team']) {
    const raw = await readFile(path.join(output, slug + '-1.0.0.zip'))
    assert.equal(raw.slice(0, 2).toString(), 'PK')
  }
  assert.deepEqual(browser.errors, [])
  assert.deepEqual(browser.consoleErrors, [])
  console.log('PASS: compare, verify, adopt and export both packages without uploading')
} catch (error) {
  if (browser) await browser.screenshot(path.join(output, 'failure.png')).catch(() => {})
  if (browser?.errors.length || browser?.consoleErrors.length) console.error(browser.errors, browser.consoleErrors)
  if (log) console.error(log.slice(-2200))
  throw error
} finally {
  if (browser) await browser.close()
  server.kill()
}
