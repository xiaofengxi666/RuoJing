// Production GameMind panel with a real Chromium baseline, in a disposable project.
// The feedback submission exercises a local form fixture. It is not a human study.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { randomUUID } from 'node:crypto'
import { mkdir, readFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', 'goal-ui-' + Date.now())
await mkdir(output, { recursive: true })
const port = await new Promise(resolve => {
  const socket = createServer().listen(0, '127.0.0.1', () => {
    const number = socket.address().port
    socket.close(() => resolve(number))
  })
})
const base = 'http://127.0.0.1:' + port
const token = randomUUID()
const home = path.join(output, 'data')
const executable = process.env.RUOJING_BROWSER || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'
const server = spawn(process.env.RUOJING_PYTHON || 'python', ['-B', 'scripts/serve_iteration_acceptance.py',
  '--output', home, '--port', String(port), '--studio'], {
  cwd: path.join(root, 'core'), windowsHide: true, stdio: ['ignore', 'ignore', 'pipe'],
  env: { ...process.env, RUOJING_AUTH_TOKEN: token, RUOJING_CREATOR_ORIGINS: base, RUOJING_HOME: home,
    RUOJING_WEB_DIST: process.env.RUOJING_WEB_DIST || path.join(root, 'web/dist'),
    RUOJING_BROWSER: executable, PYTHONIOENCODING: 'utf-8', PYTHONDONTWRITEBYTECODE: '1' },
})
let browser, log = ''
server.stderr.on('data', chunk => { log += chunk })
console.log(output)
try {
  for (let attempt = 0; attempt < 180; attempt++) {
    try { if ((await fetch(base + '/api/health')).ok) break } catch {}
    if (server.exitCode !== null || attempt === 179) throw Error(log || 'Core failed to start')
    await sleep(200)
  }
  const { studio_id: pid } = JSON.parse(await readFile(path.join(home, 'manifest.json'), 'utf8'))
  const route = '#/projects/' + pid + '/gamemind'
  const api = async endpoint => {
    const response = await fetch(base + '/api/projects/' + pid + endpoint, { headers: { Authorization: 'Bearer ' + token } })
    assert.ok(response.ok)
    return response.json()
  }
  browser = await openBrowser({ executable, profile: path.join(output, 'edge'), width: 1440, height: 1030 })
  const { send, evaluate, waitFor, click } = browser
  const find = selector => 'document.querySelector(' + JSON.stringify(selector) + ')'
  const ready = selector => waitFor('!!' + find(selector), selector, 22000)
  const set = (selector, value) => evaluate('(() => { const el = ' + find(selector) + ';' +
    'Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), "value").set.call(el,' + JSON.stringify(value) + ');' +
    'el.dispatchEvent(new Event(el.tagName === "SELECT" ? "change" : "input", {bubbles:true})); })()')
  const press = async label => {
    const button = '[...document.querySelectorAll(".experience-goal button:enabled")].find(el => el.innerText.trim()===' +
      JSON.stringify(label) + ')'
    await waitFor('!!' + button, label)
    await evaluate(button + '.setAttribute("data-test-target","goal")')
    await click('[data-test-target=goal]')
    await evaluate('document.querySelector("[data-test-target=goal]")?.removeAttribute("data-test-target")')
  }
  const snapshot = async name => {
    await evaluate('document.querySelector(".experience-goal").scrollIntoView({block:"center"})')
    await sleep(320)
    const overflow = await evaluate('[...document.querySelectorAll(".experience-goal,.experience-goal *")].filter(el => el.clientWidth && el.scrollWidth>el.clientWidth+3 && !el.matches(".goal-title, textarea")).map(el=>el.className)')
    assert.deepEqual(overflow, [])
    assert.ok(await evaluate('document.documentElement.scrollWidth <= innerWidth'))
    await browser.screenshot(path.join(output, name + '.png'))
  }
  const status = name => waitFor(find('.goal-toggle') + '?.innerText.includes(' + JSON.stringify(name) + ')', name, 55000)
  await send('Page.navigate', { url: base })
  await waitFor('document.readyState === "complete"')
  await evaluate('sessionStorage.setItem("ruojing.session:' + base + '",' + JSON.stringify(token) +
    '); history.replaceState(null,"",' + JSON.stringify(route) + ')')
  await browser.reload()
  await status('尚未设置')
  await press('设置目标')
  const title = '首次跳跃失误后，玩家能否自己找到重新起跳的时机？'
  await set('.goal-field textarea', title)
  await click('.goal-locks input')
  await press('保存体验目标')
  await status('待复测')
  const initial = await api('/experience-goal')
  assert.equal(initial.goal.question, title)
  assert.equal(initial.goal.locks.length, 1)
  await press('复测所选体验锁')
  await status('待真人确认')
  await ready('.goal-check[data-status=passed]')
  assert.equal((await api('/experience-goal')).checks[0].status, 'passed')
  assert.equal(await evaluate(find('.experience-goal') + '.innerText.split(' + JSON.stringify(title) + ').length'), 2)
  await snapshot('verified')
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await snapshot('verified-mobile')
  await press('带入本轮目标')
  await waitFor(find('.mind-plan textarea') + '?.value.includes(' + JSON.stringify(title) + ')')
  assert.deepEqual(await api('/runs'), [])
  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1030, deviceScaleFactor: 1, mobile: false })
  await press('记录真人试玩')
  await ready('.iteration-panel fieldset:enabled input[name=experience_goal]')
  assert.equal(await evaluate(find('input[name=experience_goal]') + '.checked'), false)
  await set('.iteration-panel input[name=reviewer]', '自动化界面验收')
  await set('.iteration-panel textarea[name=observations]', '隔离测试夹具，仅验证关联操作。')
  await set('.iteration-panel select[name=decision]', 'keep')
  await set('.iteration-panel textarea[name=reason]', '测试用保留决定，不作为真人调研结果。')
  await click('.iteration-panel input[name=experience_goal]')
  await click('.iteration-panel input[name=confirmed]')
  await click('.iteration-panel button[type=submit]')
  await ready('.iteration-panel .iteration-record')
  await evaluate('location.hash = ' + JSON.stringify(route))
  await status('本版已确认')
  await click('.goal-toggle')
  await snapshot('confirmed')
  const notes = '保留我手写的改版说明'
  await set('.mind-plan textarea', notes)
  await press('带入本轮目标')
  await waitFor(find('.mind-plan textarea') + '?.value.includes(' + JSON.stringify(title) + ')')
  await press('编辑目标')
  const updated = '玩家能判断距离吗？'
  await set('.goal-field textarea', updated)
  await click('[aria-label="刷新概览"]')
  await waitFor(find('.goal-field textarea') + '?.value === ' + JSON.stringify(updated) +
    ' && !document.querySelector(".goal-field textarea").matches(":disabled")')
  await press('保存体验目标')
  await status('待复测')
  const changed = await api('/experience-goal')
  assert.notEqual(changed.goal.id, initial.goal.id)
  assert.equal(changed.human, null)
  assert.equal(changed.history[0].id, initial.goal.id)
  assert.equal(changed.goal.question, updated)
  await waitFor(find('.mind-plan textarea') + '?.value === ' + JSON.stringify(notes))
  await press('带入本轮目标')
  await waitFor(find('.mind-plan textarea') + '?.value.includes(' + JSON.stringify(updated) + ')')
  const edited = await evaluate(find('.mind-plan textarea') + '.value') + '，只改文字'
  await set('.mind-plan textarea', edited)
  await press('结束跟踪')
  await press('确认结束')
  await status('尚未设置')
  assert.equal((await api('/experience-goal')).goal, null)
  assert.equal(await evaluate(find('.mind-plan textarea') + '.value'), edited)
  assert.equal((await api('/playtest-regression')).items.length, 1)
  assert.deepEqual(await api('/runs'), [])
  assert.deepEqual(browser.errors, [])
  assert.deepEqual(browser.consoleErrors, [])
  console.log('PASS goal tracking, lock replay, responsive layout, feedback opt-in, replacement, archival and zero creation runs')

  await evaluate('location.hash = ' + JSON.stringify('#/projects/' + pid + '/play'))
  const record = '.play-preview-column .panel-toolbar button:has(.lucide-circle):enabled'
  await ready(record)
  await evaluate(`window.addEventListener('message', function onStart(event) {
    if (event.source !== document.querySelector('.play-frame')?.contentWindow || event.data?.type !== 'ruojing.record.started') return
    window.removeEventListener('message', onStart)
    window.recordingReady = true
  })`)
  await click(record)
  await ready('.play-recorder.active')
  await waitFor('window.recordingReady && document.activeElement === document.querySelector(".play-frame")', 'recording handshake')
  const key = { code: 'Space', key: ' ', windowsVirtualKeyCode: 32 }
  await send('Input.dispatchKeyEvent', { type: 'rawKeyDown', ...key })
  await sleep(250)
  await send('Input.dispatchKeyEvent', { type: 'keyUp', ...key })
  await waitFor(find('.play-recorder.active strong') + '?.textContent.includes("1 步")')
  await click('.play-recorder.active button.primary')
  const metric = 'select[aria-label="复测指标"]'
  const tolerance = 'input[aria-label="绝对容差"]'
  const save = '.play-recorder-form button.primary'
  await ready(metric + ' option[value="player.speed"]')
  await set('input[aria-label="回归基线名称"]', '自动化验收水平速度')
  await set(metric, 'player.speed')
  await ready(tolerance)
  assert.equal(await evaluate(find(tolerance) + '.valueAsNumber'), 10)
  await set(tolerance, '0')
  await ready(save + ':disabled')
  await set(tolerance, '2.5')
  await ready(save + ':enabled')
  await browser.screenshot(path.join(output, 'metric.png'))
  await click(save)
  await waitFor(find('.play-recorder-msg') + '?.innerText.includes("自动化验收水平速度")', 'Freeze measured baseline', 60000)
  const saved = (await api('/playtest-baselines')).items.find(item => item.scenario.name === '自动化验收水平速度')
  const expect = saved.scenario.steps.at(-1).expect
  assert.equal(expect.path, 'player.speed')
  assert.equal(expect.value, 200)
  assert.equal(expect.tolerance, 2.5)
  assert.deepEqual(await api('/runs'), [])
  assert.deepEqual(browser.errors, [])
  assert.deepEqual(browser.consoleErrors, [])
  console.log('PASS recorded speed, suggested and custom tolerances, rejected zero, browser replay and persisted baseline')
} catch (error) {
  if (browser) {
    await browser.screenshot(path.join(output, 'failure.png')).catch(() => {})
    console.error(await browser.evaluate('document.body.innerText.slice(-1400)').catch(() => ''))
  }
  console.error(log.slice(-1400))
  throw error
} finally {
  if (browser) await browser.close()
  server.kill()
}
