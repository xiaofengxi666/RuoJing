import assert from 'node:assert/strict'
import { execFile, spawn } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import { once } from 'node:events'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { promisify } from 'node:util'
import { openBrowser, sleep } from './browser_probe.mjs'

const run = promisify(execFile)
const root = fileURLToPath(new URL('../..', import.meta.url))
const args = new Map()
for (let index = 2; index < process.argv.length; index += 2) args.set(process.argv[index], process.argv[index + 1])
const executable = args.get('--browser') || process.env.RUOJING_BROWSER
assert.ok(executable, 'Pass --browser or set RUOJING_BROWSER')
const python = args.get('--python') || process.env.RUOJING_PYTHON || 'python'
const output = path.resolve(args.get('--output') || path.join(root, '.validation', 'postbox-' + Date.now()))
await mkdir(path.dirname(output), { recursive: true })
await mkdir(output)
const template = 'tpl_00000000d311'
const game = path.join(root, 'core', 'ruojing', 'game_starters', template, 'game')
const route = JSON.parse(await readFile(path.join(game, 'playtests', 'route.json'), 'utf8'))

const freePort = () => new Promise(resolve => {
  const server = createServer().listen(0, '127.0.0.1', () => {
    const { port } = server.address()
    server.close(() => resolve(port))
  })
})
const port = await freePort()
const base = 'http://127.0.0.1:' + port
const token = randomBytes(24).toString('hex')
const core = spawn(python, ['-B', '-m', 'uvicorn', 'ruojing.app:app', '--host', '127.0.0.1', '--port', String(port)], {
  cwd: path.join(root, 'core'), windowsHide: true, stdio: ['ignore', 'ignore', 'pipe'],
  env: { ...process.env, RUOJING_HOME: path.join(output, 'data'), RUOJING_WEB_DIST: path.join(root, 'web', 'dist'),
    RUOJING_AUTH_TOKEN: token, RUOJING_CREATOR_ORIGINS: base, RUOJING_CREATOR_HOSTS: '127.0.0.1,localhost',
    RUOJING_BROWSER: executable, PYTHONIOENCODING: 'utf-8', PYTHONDONTWRITEBYTECODE: '1' },
})
let log = '', author, player, timeoutBrowser, staticServer
core.stderr.on('data', chunk => { log += chunk })
const checks = []
function mark(message) { checks.push(message); console.log(message) }
const call = (url, method = 'GET', body) => fetch(base + url, {
  method, headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' },
  body: body === undefined ? undefined : JSON.stringify(body),
})
async function checked(...request) {
  const response = await call(...request)
  assert.ok(response.ok, request.join(' ') + ': ' + response.status + ' ' + await response.clone().text())
  return response
}
const json = async (...request) => (await checked(...request)).json()
async function waitHttp(url, process) {
  for (let attempt = 0; attempt < 100; attempt++) {
    try { if ((await fetch(url)).ok) return } catch { /* wait for bind */ }
    if (process.exitCode !== null) throw Error(log || 'HTTP server exited')
    await sleep(150)
  }
  throw Error('HTTP server did not start\n' + log)
}
async function stop(process) {
  if (process && process.exitCode === null && process.signalCode === null) {
    const exited = once(process, 'exit')
    process.kill()
    await exited
  }
}

async function replay(project, name) {
  const endpoint = project + '/playtest-regression'
  const { current_revision } = await json(endpoint)
  const { report } = await json(endpoint, 'POST', { expected_revision: current_revision })
  assert.equal(report.revision, current_revision)
  for (const row of report.results) {
    const { evidence } = row
    if (!evidence) continue
    const prefix = name + '-' + row.device
    await writeFile(path.join(output, prefix + '.json'), Buffer.from(await (await checked(evidence.report_url)).arrayBuffer()))
    for (const [index, screenshot] of evidence.screenshots.entries()) {
      await writeFile(path.join(output, prefix + '-' + index + '.png'), Buffer.from(await (await checked(screenshot.url)).arrayBuffer()))
    }
  }
  assert.deepEqual(report.results.map(row => [row.device, row.status]), [['desktop', 'passed'], ['mobile', 'passed']],
    JSON.stringify(report.results.map(row => row.detail)))
  for (const { device, evidence } of report.results) {
    assert.equal(evidence.revision, report.revision)
    assert.ok(evidence.checks.every(check => check.passed))
    assert.deepEqual(evidence.errors, [])
    assert.deepEqual(evidence.blocked_requests, [])
    assert.ok(evidence.input_actions.includes(device === 'mobile' ? 'touch' : 'key'))
  }
  return report
}

const inspect = 'window.__ruojingInspect?.()'
const keyCodes = { ArrowLeft: 37, ArrowUp: 38, ArrowRight: 39, ArrowDown: 40, Space: 32 }
async function press(code) {
  const fields = { code, key: code === 'Space' ? ' ' : code, windowsVirtualKeyCode: keyCodes[code] }
  await player.send('Input.dispatchKeyEvent', { type: 'keyDown', ...fields })
  await sleep(70)
  await player.send('Input.dispatchKeyEvent', { type: 'keyUp', ...fields })
}

async function play(url, goal, limit, { shortcut = 'timed', sound = false, screenshot } = {}) {
  await player.send('Page.navigate', { url })
  await player.waitFor(inspect + '?.phase==="ready"', 'postbox title')
  assert.equal(await player.evaluate(inspect + '.goal'), goal)
  assert.equal(await player.evaluate(inspect + '.timeLimit'), limit)
  assert.equal(await player.evaluate(inspect + '.audioEnabled'), false)
  if (sound) {
    await player.click('#sound')
    await player.waitFor(inspect + '.audioEnabled', 'Web Audio starts after a gesture')
  }
  await player.click('#start')
  await player.waitFor(inspect + '.phase==="playing"')
  for (const [index, leg] of route.slice(0, goal).entries()) {
    const moves = shortcut === 'detour' && leg.detour ? leg.detour : leg.moves
    for (const move of moves) {
      const { direction, to } = move
      await press('Arrow' + direction[0].toUpperCase() + direction.slice(1))
      if (move.boost && shortcut === 'timed') {
        await player.waitFor(inspect + '.boostWindow', 'mud boost window')
        await press('Space')
        await player.waitFor(inspect + '.cleanShortcuts===1', 'timed boost succeeded')
      } else if (move.boost && shortcut === 'skid') {
        await player.waitFor(inspect + '.skids===1', 'unassisted shortcut skids')
      }
      await player.waitFor(inspect + '.node===' + JSON.stringify(to), 'arrived at ' + to)
    }
    assert.equal(await player.evaluate(inspect + '.delivered'), index + 1)
    assert.equal(await player.evaluate(inspect + '.phase'), index + 1 === goal ? 'won' : 'playing')
    if (index === 2) assert.equal(await player.evaluate('document.querySelector("#delivery-count").textContent'), '3/' + goal)
  }
  const outcome = await player.evaluate(inspect)
  assert.equal(outcome.cleanShortcuts, Number(shortcut === 'timed'))
  assert.equal(outcome.skids, Number(shortcut === 'skid'))
  if (shortcut === 'timed') assert.equal(outcome.stars, 3)
  if (screenshot) await player.screenshot(path.join(output, screenshot))
  await player.click('#restart')
  await player.waitFor(inspect + '.phase==="playing" && ' + inspect + '.delivered===0')
  assert.equal(await player.evaluate(inspect + '.secondsLeft'), limit)
  assert.equal(await player.evaluate(inspect + '.charge'), 2)
  if (sound) {
    await player.click('#sound')
    await player.waitFor(inspect + '.audioEnabled===false', 'mute control')
  }
  return outcome
}

async function waitForTimeout(url, browser) {
  await browser.send('Emulation.setDeviceMetricsOverride', { width: 320, height: 460, deviceScaleFactor: 1, mobile: true })
  await browser.send('Emulation.setTouchEmulationEnabled', { enabled: true, maxTouchPoints: 1 })
  await browser.send('Page.navigate', { url })
  await browser.waitFor(inspect + '?.phase==="ready"')
  await browser.click('#start', true)
  await browser.waitFor(inspect + '.phase==="playing"')
  await browser.waitFor(inspect + '.phase==="lost"', 'idle round reaches natural failure', 52000)
  const outcome = await browser.evaluate(inspect)
  assert.equal(outcome.delivered, 0)
  assert.equal(outcome.secondsLeft, 0)
  await browser.screenshot(path.join(output, 'compact-timeout.png'))
  const layout = await browser.evaluate(`(() => {
    const map = document.querySelector('.map').getBoundingClientRect().toJSON();
    const restart = document.querySelector('#restart').getBoundingClientRect().toJSON();
    return { map, restart };
  })()`)
  const { map, restart } = layout
  assert.ok(restart.top >= map.top && restart.bottom <= map.bottom && restart.right <= map.right,
    'Restart must fit within the compact game view: ' + JSON.stringify(layout))
  await browser.click('#restart', true)
  await browser.waitFor(inspect + '.phase==="playing" && ' + inspect + '.secondsLeft===45')
  return outcome
}

try {
  await waitHttp(base + '/api/health', core)
  author = await openBrowser({ executable, profile: path.join(output, 'author'), height: 900 })
  await author.send('Page.navigate', { url: base })
  await author.waitFor('document.readyState === "complete"')
  await author.evaluate('sessionStorage.setItem(' + JSON.stringify('ruojing.session:' + base) + ',' + JSON.stringify(token) + '); localStorage.setItem("ruojing.view","home")')
  await author.send('Page.reload')
  const previewButton = 'button[aria-label="试玩模板「山间邮差」"]:enabled'
  const copyButton = 'button[aria-label="使用模板「山间邮差」"]:enabled'
  const createButton = '.template-modal .modal-footer button.primary:not(:disabled)'
  await author.waitFor('!!document.querySelector(' + JSON.stringify(previewButton) + ')')
  await author.click(previewButton)
  await author.waitFor('!!document.querySelector("iframe[title=山间邮差模板试玩]")')
  const preview = await author.evaluate('document.querySelector("iframe[title=山间邮差模板试玩]").src')
  player = await openBrowser({ executable, profile: path.join(output, 'player'), height: 900 })
  const timed = await play(preview, 3, 45, { sound: true })
  assert.deepEqual(await json('/api/projects'), [])
  mark('首页模板可完整游玩，试玩时新项目数为 0')
  timeoutBrowser = await openBrowser({ executable, profile: path.join(output, 'timeout'), width: 320, height: 460 })
  const timeoutTest = waitForTimeout(preview, timeoutBrowser).then(result => ({ result }), error => ({ error }))

  const copies = []
  await author.send('Page.reload')
  for (const [goal, limit] of [[3, 45], [5, 60]]) {
    await author.waitFor('!!document.querySelector(' + JSON.stringify(copyButton) + ')')
    await author.click(copyButton)
    for (const [name, value] of [['delivery_goal', goal], ['time_limit', limit]]) {
      await author.evaluate(`(() => {
        const field = document.querySelector('.template-modal select[name="${name}"]');
        field.value = ${JSON.stringify(String(value))};
        field.dispatchEvent(new Event('change', { bubbles: true }));
      })()`)
    }
    await author.click(createButton)
    await author.waitFor('!!document.querySelector("iframe.play-frame")', 'project opened directly in Play')
    const projects = await json('/api/projects')
    assert.equal(projects.length, copies.length + 1)
    const newest = projects.find(project => !copies.includes('/api/projects/' + project.id))
    const project = '/api/projects/' + newest.id
    copies.push(project)
    const { content } = await json(project + '/file?path=src/rules.json')
    assert.deepEqual(JSON.parse(content), { delivery_goal: goal, time_limit: limit, seed: 3668339987 })
    await play(await author.evaluate('document.querySelector("iframe.play-frame").src'), goal, limit)
    await author.evaluate('localStorage.setItem("ruojing.view","home")')
    await author.send('Page.reload')
  }
  const detour = await play(preview, 3, 45, { shortcut: 'detour' })
  const skid = await play(preview, 3, 45, { shortcut: 'skid' })
  assert.ok(timed.tick < detour.tick && timed.tick < skid.tick)
  mark('表单生成 3 封/45 秒和 5 封/60 秒两个独立副本，第三封分别结算和继续')
  mark('浏览器实走三种路线，冲刺、绕行、打滑各有对应结果，声音可开关')

  const reports = [await replay(copies[0], 'goal-3'), await replay(copies[1], 'goal-5')]
  const mobileReport = JSON.parse(await readFile(path.join(output, 'goal-5-mobile.json'), 'utf8'))
  assert.equal(mobileReport.screenshots[0].width, 390)
  assert.equal(mobileReport.screenshots[0].height, 844)
  const mobileStart = mobileReport.steps[0].observation
  assert.equal(mobileStart.overflow, false)
  const directions = mobileStart.controls.filter(control => control.id.startsWith('move-'))
  assert.equal(directions.length, 4)
  for (const control of [...directions, mobileStart.controls.find(control => control.id === 'boost')]) {
    assert.ok(control.interactable && control.in_viewport && control.height >= 44)
  }
  mark('桌面键鼠和手机触屏分别验证开局、移动、投递、结算和重开')

  const project = copies[1]
  const file = project + '/file?path=style.css'
  const css = await json(file)
  await json(file, 'PUT', { content: css.content + '\n/* Delivery revision check */\n', expected_revision: css.revision })
  const stale = await json(project + '/playtest-regression')
  assert.notEqual(stale.current_revision, reports[1].revision)
  assert.equal(stale.report.revision, reports[1].revision)
  assert.equal((await call(project + '/playtest-regression', 'POST', { expected_revision: reports[1].revision })).status, 409)
  const current = await replay(project, 'current')
  assert.equal(current.revision, stale.current_revision)
  for (const copy of copies) assert.deepEqual(await json(copy + '/runs'), [])
  mark('改动后的版本要求重放，创建与回归共 0 个模型任务')

  const timeout = await timeoutTest
  if (timeout.error) throw timeout.error
  await timeoutBrowser.close()
  timeoutBrowser = undefined
  mark('320×460 触屏视口自然超时结算，结算显示重开按钮并可直接重开')

  const publication = await json(project + '/publication')
  assert.deepEqual(publication.issues, [])
  assert.deepEqual(publication.scope_issues.full, [])
  assert.equal(publication.current_revision, current.revision)
  const pack = await checked(project + '/publication/download', 'POST',
    { scope: 'full', expected_revision: current.revision, public_content_confirmed: true })
  const filename = path.join(output, 'mountain-post-full.zip')
  await writeFile(filename, Buffer.from(await pack.arrayBuffer()))
  const extracted = path.join(output, 'extracted')
  await run(python, ['-m', 'zipfile', '-e', filename, extracted], { windowsHide: true })
  const release = JSON.parse(await readFile(path.join(extracted, 'release.json'), 'utf8'))
  assert.equal(release.dependency_check.status, 'passed')
  assert.ok(release.files.some(file => file.path === 'play/src/rules.json'))
  await stop(core)
  await player.close()
  player = undefined
  const staticPort = await freePort()
  const offline = 'http://127.0.0.1:' + staticPort
  staticServer = spawn(python, ['-m', 'http.server', String(staticPort), '--bind', '127.0.0.1',
    '--directory', path.join(extracted, 'site')], { windowsHide: true, stdio: 'ignore' })
  await waitHttp(offline, staticServer)
  player = await openBrowser({ executable, profile: path.join(output, 'offline'),
    extraArgs: ['--proxy-server=http://127.0.0.1:1', '--proxy-bypass-list=localhost;127.0.0.1'] })
  await play(offline + '/play/index.html', 5, 60, { screenshot: 'offline-result.png' })
  assert.ok(await player.evaluate('performance.getEntriesByType("resource").every(item => new URL(item.name).origin === location.origin)'))
  assert.deepEqual(player.errors, [])
  await player.screenshot(path.join(output, 'offline.png'))
  mark('关掉创作端并禁用浏览器外网连接后，完整包经本地 HTTP 通关并重开')

  const simulation = JSON.parse((await run(process.execPath, [path.join(game, 'playtests', 'replay.mjs')])).stdout)
  assert.equal(simulation.passed, true)
  await writeFile(path.join(output, 'deterministic.json'), JSON.stringify(simulation, null, 2) + '\n')
  mark('四组参数各重放三次，冲刺成功最快、打滑慢于绕行，空输入按时失败')
  await writeFile(path.join(output, 'acceptance.json'), JSON.stringify({
    passed: true, template, checks, revision: current.revision,
    model_tasks: 0, devices: ['Edge desktop 1440×900', 'Edge touch emulation 390×844'],
    export_dependency_check: release.dependency_check,
    browser_route_ticks: { timed: timed.tick, detour: detour.tick, skid: skid.tick },
    compact_timeout: { width: 320, height: 460, tick: timeout.result.tick },
  }, null, 2) + '\n')
  console.log(output)
} finally {
  await author?.close()
  await player?.close()
  await timeoutBrowser?.close()
  await stop(core)
  await stop(staticServer)
}
