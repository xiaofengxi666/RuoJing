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
const output = path.join(root, '.validation', 'parallel-studio-' + Date.now())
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
  env: { ...process.env, RUOJING_AUTH_TOKEN: token, RUOJING_CREATOR_ORIGINS: base, RUOJING_HOME: home,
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
  const { project_id: grid, tuning_id: pid } = JSON.parse(await readFile(path.join(home, 'manifest.json'), 'utf8'))
  const request = async (route, body) => {
    const response = await fetch(base + '/api/' + route, { method: body ? 'POST' : 'GET', body: JSON.stringify(body),
      headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' } })
    if (!response.ok) throw Error(route + ' ' + await response.text())
    return response.json()
  }
  const api = (route, body) => request('projects/' + pid + route, body)
  const { project } = await request('templates/tpl_000000001001/remix', { name: '果酱分拣对照' })
  const jam = 'projects/' + project.id
  // The app reads its project list at boot. Prepare both API-created fixtures first.
  const glider = (await request('templates/tpl_000000001003/remix', { name: '纸翼穿林对照' })).project
  const gliderBase = 'projects/' + glider.id
  const standard = await request(gliderBase + '/game-tuning')
  assert.ok(standard.guide)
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
  const fits = async () => {
    const overflow = await evaluate(`[...document.querySelectorAll('.parallel-studio, .parallel-studio :is(.modal-header,.modal-body,.modal-footer,.parallel-pick,.parallel-scrub,.parallel-key,.parallel-config,.parallel-games,.parallel-readings,.parallel-inspect,.parallel-related,.fusion-setup,.fusion-observation,.fusion-review)')]
      .filter(el => el.scrollWidth > el.clientWidth + 1).map(el => [el.className, el.scrollWidth, el.clientWidth])`)
    assert.deepEqual(overflow, [])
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
  await evaluate(`sessionStorage.setItem('ruojing.session:${base}', '${token}'); history.replaceState(null, '', '${route(grid)}')`)
  await browser.reload()
  const open = '.mind-tools [data-tool=parallel]:enabled'
  const openStudio = async (id, revision = '') => {
    // Initial project and run data can refresh GameMind between mount and the first click.
    await waitFor(`(async () => {
      const ready = () => {
        const button = ${find(open)}
        if (location.hash !== '${route(id)}' || !button || (${!!revision} && ${find('.mind-heading small')}?.title !== '${revision}')) return false
        const r = button.getBoundingClientRect()
        return button.contains(document.elementFromPoint(r.x + r.width/2, r.y + r.height/2))
      }
      if (!ready()) return false
      await new Promise(resolve => setTimeout(resolve, 300))
      return ready()
    })()`, 'GameMind project and tool ready')
    await click(open)
  }
  await openStudio(grid)
  await exists('.parallel-empty h3')
  assert.match(await evaluate(find('.parallel-empty') + '.innerText'), /tuning.json/)
  assert.equal(await evaluate(find('.parallel-studio iframe') + ' === null'), true)
  await sleep(250); await click('.parallel-studio .modal-header .icon-btn')
  await evaluate(`location.hash = '${route(pid)}'`)
  await openStudio(pid, before.current_revision)
  const ready = async () => {
    await exists('.parallel-control[title="#start"]:enabled')
    await sleep(280)
    assert.equal(await evaluate('document.querySelectorAll(".parallel-viewport iframe").length'), 3)
  }
  await ready()
  await set('.parallel-config input', '4294967296')
  assert.equal(await evaluate(find('.parallel-config button') + '.disabled'), true)
  await set('.parallel-config input', '0')
  await click('.parallel-config button'); await ready()
  assert.deepEqual(await evaluate(`[...document.querySelectorAll('.parallel-viewport iframe')].map(item=>new URL(item.src).searchParams.get('__ruojing_coplay'))`), ['0', '0', '0'])
  const rows = async () => evaluate(`Object.fromEntries([...document.querySelectorAll('.parallel-readings tbody tr')].map(row =>
    [row.cells[0].textContent, [...row.querySelectorAll('td')].map(cell => cell.textContent)]))`)
  const phase = async () => (await rows()).phase.map(value => JSON.parse(value))
  const control = async name => {
    const selector = '.parallel-control[title="#' + name + '"]:enabled'
    await exists(selector)
    await click(selector)
    await exists(selector)
  }
  const pin = async (name, field, expected) => {
    await exists('.parallel-pin:enabled')
    await set('.parallel-lock select', field)
    await set('.parallel-lock input', name)
    await click('.parallel-pin')
    await waitFor(`!${find('.parallel-lock')} || !!${find('.parallel-lock [role=alert]')}`, 'fresh lock verification', 90000)
    const saved = (await api('/playtest-baselines')).items.at(-1)
    assert.equal(saved.scenario.name, name)
    assert.equal(saved.source_revision, (await api('/game-tuning')).current_revision)
    assert.equal(saved.scenario.steps.at(-1).expect.value, expected)
  }
  const inLane = async (index, expression) => {
    const src = await evaluate(`document.querySelectorAll('.parallel-viewport iframe')[${index}].src`)
    const tree = (await send('Page.getFrameTree')).frameTree
    const frame = tree.childFrames.find(child => child.frame.url === src).frame
    const { executionContextId } = await send('Page.createIsolatedWorld', { frameId: frame.id, worldName: 'parallel-coordinate' })
    const { result, exceptionDetails } = await send('Runtime.evaluate', { contextId: executionContextId, returnByValue: true, expression })
    assert.equal(exceptionDetails, undefined, exceptionDetails?.exception?.description)
    return result.value
  }
  const realClick = async (id, index, inspecting = false) => {
    const box = await inLane(index, `document.getElementById('${id}').getBoundingClientRect().toJSON()`)
    const point = await evaluate(`(() => {
      const hit = document.querySelectorAll('.parallel-hit')[${index}]
      hit.scrollIntoView({block:'center'})
      const r = hit.getBoundingClientRect(), b = ${JSON.stringify(box)}
      const frame = hit.previousElementSibling
      return { x: r.x + (b.x + b.width / 2) * r.width / frame.clientWidth, y: r.y + (b.y + b.height / 2) * r.height / frame.clientHeight }
    })()`)
    for (const type of ['mousePressed','mouseReleased']) await send('Input.dispatchMouseEvent', { type, ...point, button: 'left', clickCount: 1 })
    if (inspecting) await exists('.parallel-games article:nth-child(' + (index + 1) + ') .parallel-marker')
    else await exists('.parallel-control:enabled')
  }
  await inLane(1, `(() => {
    const cover = document.createElement('div')
    cover.id = 'test-overlay'
    cover.style.cssText = 'position:fixed;inset:0;z-index:9999;background:#eee'
    document.body.append(cover)
  })()`)
  await realClick('start', 0)
  await waitFor(`${find('.parallel-studio')}.innerText.includes('B 版没有可用的点击目标')`, 'covered input not sent')
  assert.equal(await evaluate(find('.parallel-scrub') + ' === null'), true)
  assert.deepEqual(await phase(), ['menu', 'menu', 'menu'])
  await inLane(1, "document.getElementById('test-overlay').remove()")
  await realClick('start', 0)
  assert.deepEqual(await phase(), ['playing', 'playing', 'playing'])
  for (const type of ['rawKeyDown', 'keyUp']) await send('Input.dispatchKeyEvent', { type, code: 'ArrowRight', key: 'ArrowRight', windowsVirtualKeyCode: 39 })
  await waitFor(`${find('.parallel-scrub')}?.textContent.includes('ArrowRight') && !!${find('.parallel-control:enabled')}`)
  await click('.parallel-toggle button:last-child')
  await realClick('light', 2)
  assert.deepEqual((await rows()).score, ['0', '0', '3'])
  assert.equal(await evaluate(find('.parallel-pick') + ' === null'), true)
  await set('.parallel-intent input', '分开测试每个版本')
  await click('.parallel-existing')
  await exists('.fusion-setup')
  await sleep(250); await click('.fusion-back'); await ready()
  assert.equal(await evaluate(find('.parallel-intent input') + '.value'), '分开测试每个版本')
  assert.equal(await evaluate(find('.parallel-toggle button:last-child') + '.getAttribute("aria-pressed")'), 'true')
  assert.deepEqual((await rows()).score, ['0', '0', '3'])
  await click('.parallel-toggle button:first-child'); await ready()
  assert.deepEqual((await rows()).score, ['2', '1', '3'])
  await click('.parallel-config button'); await ready()
  await realClick('start', 0)
  await realClick('light', 1)
  await realClick('light', 2)
  assert.deepEqual(await phase(), ['lost', 'lost', 'won'])
  await fits()
  await capture('live')
  await click('.parallel-games article:last-child .parallel-caption button')
  assert.deepEqual((await rows()).score, ['2', '1', '3'])
  await click('.parallel-use')
  await exists('.fusion-setup')
  assert.match(await evaluate(find('.fusion-setup') + '.textContent'), /现场示范 · 2 步 · 种子 0/)
  await sleep(250); await click('.fusion-back')
  await exists('.parallel-scrub button:last-of-type:enabled')
  assert.match(await evaluate(find('.parallel-scrub small') + '.innerText'), /游戏画面仍停留在第 3 步/)
  assert.equal(await evaluate(find('.parallel-scrub input') + '.max'), '3')
  assert.equal(await evaluate(find('.parallel-scrub input') + '.value'), '2')
  assert.deepEqual((await rows()).score, ['2', '1', '3'])
  await click('.parallel-scrub button:last-of-type'); await ready()
  assert.deepEqual((await rows()).score, ['2', '1', '3'])
  await control('light')
  assert.deepEqual(await phase(), ['lost', 'lost', 'won'])
  await resize(390, 844); await fits()
  await evaluate(find('.parallel-readings') + '.scrollIntoView({block:"center"})')
  await capture('live-narrow')
  await resize(1440, 980)
  await click('.parallel-use')
  await exists('.fusion-setup')
  assert.match(await evaluate(find('.fusion-setup') + '.textContent'), /现场示范 · 3 步 · 种子 0/)
  assert.deepEqual(await evaluate(`[...document.querySelectorAll('.fusion-axis input')].map(el => el.value)`), ['3','5'])
  await set('.fusion-axis input', '2')
  assert.equal(await evaluate(find('.fusion-run') + '.disabled'), true)
  await set('.fusion-axis input', '3')
  await resize(390, 844); await fits()
  await click('.fusion-run')
  await exists('.fusion-matrix', 90000)
  await waitFor(`[...document.querySelectorAll('.fusion-matrix img')].filter(img => img.naturalWidth > 0).length === 4`)
  assert.deepEqual(await phase(), ['lost','won','lost','won'])
  assert.equal(await evaluate(find('.fusion-observation select') + '.value'), 'phase')
  assert.match(await evaluate(find('.fusion-observation button') + '.textContent'), /第 3 步/)
  await set('.fusion-observation select', 'score')
  assert.equal(await evaluate(find('.parallel-readings tbody th') + '.textContent'), 'score')
  assert.match(await evaluate(find('.fusion-observation button') + '.textContent'), /第 2 步/)
  await click('.fusion-observation button')
  assert.deepEqual((await rows()).score, ['2','3','2','3'])
  await click('.parallel-scrub button')
  await set('.fusion-observation select', 'phase')
  await evaluate(find('.fusion-studio .modal-body') + '.scrollTo(0,0)')
  await waitFor(`[...document.querySelectorAll('.fusion-matrix img')].filter(img => img.naturalWidth > 0).length === 4`)
  await fits(); await capture('fusion-narrow')
  const result = await api('/evolution/fusion')
  assert.deepEqual(result.request.demo.events.map(event => event.selector), ['#start','#light','#light'])
  assert.deepEqual([result.request.demo.width, result.request.demo.height], [800,640])
  assert.deepEqual(result.trials.map(item => item.first_difference), [null, 2, null, 2])
  assert.deepEqual(await api('/game-tuning'), before)
  await resize(1440, 980)
  await click('.fusion-matrix [data-slot=C] .parallel-lane')
  assert.equal(await evaluate(find('.fusion-verify') + '.disabled'), true)
  await click('.fusion-matrix [data-slot=D] .parallel-caption button')
  assert.deepEqual((await rows()).score, ['2','3','2','3'])
  await click('.parallel-scrub button')
  assert.ok(await evaluate(`(() => {
    const button = document.querySelector('.fusion-verify'), r = button.getBoundingClientRect()
    return button.contains(document.elementFromPoint(r.x + r.width/2, r.y + r.height/2))
  })()`), 'The floating assistant must not cover the verification button')
  await click('.fusion-verify')
  await exists('.fusion-review[data-passed=true]', 90000)
  assert.equal(await evaluate('document.querySelectorAll(".fusion-review > div").length'), 3)
  await capture('fusion-review')
  await click('.fusion-keep'); await exists('.fusion-confirm')
  await click('.fusion-studio .modal-footer .secondary')
  assert.deepEqual(await api('/game-tuning'), before)
  await click('.fusion-studio .modal-header .icon-btn')
  await openStudio(pid, before.current_revision); await ready()
  await click('.parallel-existing'); await exists('.fusion-keep:enabled')
  await sleep(250); await click('.fusion-keep'); await click('.fusion-apply')
  const undo = '.game-tuning-panel .ball-speed-actions .secondary'
  const checkSaved = async target => {
    await exists(undo + ':enabled', 35000)
    await waitFor(`${find('[data-tuning-id=energy_reward]')}?.value === '3' && !!${find('.play-parallel-open:enabled')}`)
    assert.equal((await api('/game-tuning')).parameters[1].value, target)
    await exists('.play-preview-column > .parallel-lock')
    if (target === 5) await pin('保留两步充能', 'turn', 2)
    else {
      assert.equal(await evaluate(find('.parallel-lock select') + '.value'), 'phase')
      await click('.parallel-lock .text-button')
    }
    await click(undo)
    await waitFor(`${find('[data-tuning-id=energy_reward]')}?.value === '2' && !!${find('.play-parallel-open:enabled')}`)
    assert.deepEqual(await api('/game-tuning'), before)
  }
  await checkSaved(5)
  console.log('PASS: synchronized and independent input, seed zero, replay, responsive views, four variants, verification, reopen, save, undo')
  const playLive = async (lockOriginal = false) => {
    await click('.play-parallel-open'); await ready()
    await control('start'); await control('light'); await control('light')
    if (lockOriginal) {
      await set('.parallel-pick select', '0')
      await pin('保留原版挑战', 'phase', 'lost')
      await exists('.parallel-saved')
    }
    await set('.parallel-pick select', '2')
    await click('.parallel-keep'); await exists('.parallel-confirm')
    assert.match(await evaluate(find('.parallel-confirm') + '.textContent'), /phase = "won"/)
    await click('.parallel-apply')
  }
  await playLive(); await checkSaved(6)
  await playLive(true)
  await exists('.parallel-studio [role=alert]', 90000)
  assert.match(await evaluate(find('.parallel-studio [role=alert]') + '.innerText'), /保留原版挑战.*lost.*won/)
  assert.deepEqual(await api('/game-tuning'), before)
  await capture('lock-conflict')
  await click('.parallel-existing')
  await exists('.fusion-verify:enabled')
  assert.equal(await evaluate(find('.fusion-review') + ' === null'), true)
  await sleep(250); await click('.fusion-verify')
  await exists('.fusion-review[data-passed=false]', 90000)
  assert.match(await evaluate(find('.fusion-review') + '.innerText'), /保留原版挑战[\s\S]*lost[\s\S]*won/)
  assert.equal(await evaluate(find('.fusion-keep') + ' === null'), true)
  await click('.fusion-studio .modal-footer .text-button')
  await waitFor(`${find('textarea[aria-label=给专家团的需求]')}?.value.includes('保留原版挑战')`)
  assert.deepEqual(await api('/runs'), [])
  assert.equal((await api('/playtest-baselines')).items.length, 3)
  assert.deepEqual(await api('/game-tuning'), before)
  console.log('PASS: single candidate adoption and undo, changed locks invalidate review and prevent both saves, editable draft, no runs')

  // The built-in game has two independent loss conditions. Only B should recover this loss.
  const original = await request(jam + '/game-tuning')
  const locks = await request(jam + '/playtest-baselines')
  assert.ok(locks.items.length > 0)
  await evaluate(`location.hash = '#/${jam}/play'`)
  await exists('.play-parallel-open:enabled')
  await click('.play-preview-column .panel-toolbar button:has(.lucide-history)')
  const primary = '.play-machine .modal-footer .primary'
  await exists('.machine-intro')
  await sleep(250); await click(primary)
  await exists('.play-recorder.active')
  await evaluate(find('.play-frame') + '.scrollIntoView({block:"center"})')
  await sleep(350)
  const tree = (await send('Page.getFrameTree')).frameTree
  const game = tree.childFrames.find(item => item.frame.url.includes('__ruojing_edit=1')).frame
  const { executionContextId } = await send('Page.createIsolatedWorld', { frameId: game.id, worldName: 'jam-start' })
  const start = await send('Runtime.evaluate', { contextId: executionContextId, returnByValue: true,
    expression: 'document.querySelector("#start").getBoundingClientRect().toJSON()' })
  const rect = await evaluate(find('.play-frame') + '.getBoundingClientRect().toJSON()')
  const button = start.result.value
  const point = { x: rect.x + button.x + button.width / 2, y: rect.y + button.y + button.height / 2 }
  for (const type of ['mousePressed','mouseReleased']) await send('Input.dispatchMouseEvent', { type, ...point, button: 'left', clickCount: 1 })
  await waitFor(find('.play-recorder.active strong') + '.textContent.includes("1 步")')
  for (const digit of '123321') {
    const key = { key: digit, code: 'Digit' + digit, windowsVirtualKeyCode: 48 + Number(digit) }
    await send('Input.dispatchKeyEvent', { type: 'rawKeyDown', ...key })
    await sleep(90)
    await send('Input.dispatchKeyEvent', { type: 'keyUp', ...key })
  }
  await waitFor(find('.play-recorder.active strong') + '.textContent.includes("7 步")')
  await click('.play-recorder.active button.primary')
  await exists('.machine-track button:nth-child(7)')
  await sleep(250); await click('.machine-track button:nth-child(6)')
  const replacement = await evaluate(`[...${find('.machine-controls select')}.options].find(option => option.value.includes('Digit1')).value`)
  await set('.machine-controls select', replacement)
  await set('.machine-controls input', '0')
  await click(primary)
  await exists('.machine-fuse', 90000)
  await waitFor('document.querySelectorAll(".machine-split img").length === 2 && [...document.querySelectorAll(".machine-split img")].every(image => image.naturalWidth > 0)')
  await capture('jam-machine')
  await click('.machine-moments button:first-child')
  assert.equal(await evaluate(find('.machine-fuse') + ' === null'), true)
  await click('.machine-moments button:nth-child(2)')
  await click('.machine-split article:last-child .machine-fuse')
  await exists('.fusion-setup')
  assert.match(await evaluate(find('.fusion-setup') + '.textContent'), /时光机 · 分支 · 6 步 · 种子 0/)
  await sleep(250); await click('.fusion-back')
  await exists('.machine-split')
  await sleep(250); await click('.machine-moments button:last-child')
  await click('.machine-split article:first-child .machine-fuse')
  await exists('.fusion-setup')
  assert.match(await evaluate(find('.fusion-setup') + '.textContent'), /时光机 · 原路线 · 7 步 · 种子 0/)
  await set('.fusion-axis + .fusion-axis select', 'minimum_jars')
  await set('.fusion-axis + .fusion-axis input', '5')
  await set('.fusion-axis select', 'error_limit')
  await exists('.fusion-run:enabled')
  await sleep(250); await click('.fusion-run')
  await exists('.fusion-matrix', 90000)
  await waitFor(`[...document.querySelectorAll('.fusion-matrix img')].filter(img => img.naturalWidth > 0).length === 4`)
  assert.deepEqual(await phase(), ['lost','won','lost','lost'])
  assert.deepEqual((await rows()).jars, ['4','4','4','4'])
  assert.deepEqual((await rows()).errors, ['2','2','2','2'])
  assert.match(await evaluate(find('.fusion-observation span') + '.textContent'), /错放上限.*失败.*通关.*合格入罐目标.*回到失败/)
  await fits(); await capture('jam-comparison')
  const comparison = await request(jam + '/evolution/fusion')
  assert.deepEqual(comparison.request.demo.events.slice(1).map(item => item.code), [...'123321'].map(d => 'Digit' + d))
  assert.equal(comparison.seed, 0)
  assert.equal(comparison.request.demo.width, Math.round(rect.width))
  assert.equal(comparison.request.demo.height, Math.round(rect.height))
  assert.ok(comparison.trials.every(trial => trial.comparable))
  assert.equal(comparison.guard_count, locks.items.length)
  assert.equal(await evaluate(find('.fusion-verify') + '.textContent'), '复验 B 版')
  await click('.fusion-verify')
  await exists('.fusion-review', 150000)
  assert.equal(await evaluate('document.querySelectorAll(".fusion-review > div").length'), locks.items.length + 2)
  const reviewed = (await request(jam + '/evolution/fusion')).review
  assert.equal(reviewed.passed, false)
  assert.match(await evaluate(find('.fusion-review strong') + '.textContent'), /共 8 项，2 项未通过/)
  assert.equal(await evaluate('document.querySelectorAll(".fusion-review [data-failed=true]").length'), 2)
  assert.match(await evaluate(find('.fusion-review > div') + '.textContent'), /弱操作/)
  const conflicts = reviewed.checks.filter(check => check.problem)
  assert.deepEqual(conflicts.map(check => check.device).sort(), ['desktop', 'mobile'])
  for (const check of conflicts) {
    assert.match(check.name, /弱操作/)
    assert.match(check.problem, /第 3 步.*lost.*playing/)
  }
  assert.equal(await evaluate(find('.fusion-keep') + ' === null'), true)
  await evaluate(find('.fusion-review') + '.scrollIntoView({block:"end"})')
  await capture('jam-review')
  await click('.fusion-studio .modal-header .icon-btn')
  const world = '.play-preview-column .panel-toolbar button:has(.lucide-orbit):enabled'
  await exists(world); await click(world)
  const phaseNode = '.world-list button[title="state:phase"]'
  await exists(phaseNode); await sleep(250); await click(phaseNode)
  const sample = '.world-samples details[open] .world-fusion-open'
  await exists(sample)
  const sourceId = await evaluate(find(sample) + '.value')
  await click(sample); await exists('.fusion-setup')
  assert.equal(await evaluate(find('.fusion-setup > label select') + '.value'), sourceId)
  assert.ok(await evaluate(find('.fusion-setup option:checked') + '.textContent.includes("' + sourceId.slice(-8) + '")'))
  assert.match(sourceId, /^pt_[a-f0-9]{32}$/)
  await sleep(250); await click('.fusion-back')
  const parameter = '.world-list button[title="tuning:minimum_jars"]'
  await exists(parameter); await sleep(250); await click(parameter)
  await exists('.world-try-parameter')
  await click('.world-try-parameter')
  await exists('.parallel-config select')
  assert.equal(await evaluate(find('.parallel-config select') + '.value'), 'minimum_jars')
  await ready()
  await capture('jam-live')
  // The strictest version loses after one error. Do not click in the other two pages
  // if the same action is not available there, even while replaying a separate route.
  const switchParameter = async name => {
    await set('.parallel-config select', name)
    await click('.parallel-config button')
    await ready()
  }
  await switchParameter('error_limit')
  await realClick('start', 0)
  await realClick('lemon', 0)
  assert.deepEqual(await phase(), ['playing', 'lost', 'playing'])
  await realClick('berry', 0)
  await waitFor(`${find('.parallel-studio')}.innerText.includes('B 版没有可用的点击目标')`, 'missing input not sent')
  assert.equal(await evaluate(find('.parallel-scrub input') + '.max'), '2')
  assert.deepEqual((await rows()).errors, ['1', '1', '1'])
  assert.deepEqual(await phase(), ['playing', 'lost', 'playing'])
  await click('.parallel-toggle button:last-child')
  await realClick('berry', 0)
  assert.deepEqual(await phase(), ['lost', 'lost', 'playing'])
  assert.deepEqual((await rows()).errors, ['2', '1', '1'])
  await click('.parallel-toggle button:first-child')
  await waitFor(`${find('.parallel-studio')}.innerText.includes('回放停在第 3 步之前')`, 'replay kept the completed prefix')
  await exists('.parallel-use:enabled')
  assert.equal(await evaluate(find('.parallel-scrub input') + '.max'), '2')
  assert.deepEqual(await phase(), ['playing', 'lost', 'playing'])
  await switchParameter('minimum_jars')
  await realClick('start', 1)
  assert.deepEqual(await phase(), ['playing', 'playing', 'playing'])
  const pause = '.parallel-modes > button:enabled'
  await exists(pause); await click(pause)
  await waitFor(`${find(pause)}?.textContent === '继续'`, 'all versions paused')
  assert.equal(await evaluate(find('.parallel-control:enabled') + ' === null'), true)
  assert.equal(await evaluate('document.querySelectorAll(\'.parallel-hit[role="button"]\').length'), 3)
  await realClick('berry', 1, true)
  await exists('.parallel-inspect')
  assert.match(await evaluate(find('.parallel-inspect') + '.innerText'), /B 版.*草莓.*#berry/)
  assert.deepEqual((await rows()).batch, ['0', '0', '0'])
  assert.equal(await evaluate(find('.parallel-scrub input') + '.max'), '1')
  await realClick('stage', 0, true)
  assert.match(await evaluate(find('.parallel-inspect') + '.innerText'), /A 版.*分拣机和传送带上的水果/)
  await click(pause)
  await waitFor(`${find(pause)}?.textContent === '全部暂停'`, 'all versions resumed')
  assert.equal(await evaluate(find('.parallel-inspect') + ' === null'), true)
  await realClick('lemon', 1)
  await realClick('berry', 2)
  assert.deepEqual(await phase(), ['lost', 'lost', 'lost'])
  assert.deepEqual((await rows()).errors, ['2', '2', '2'])
  assert.equal(locks.items.length, locks.limit)
  await set('.parallel-pick select', '0')
  await exists('.parallel-replace select:enabled')
  assert.equal(await evaluate(find('.parallel-pin') + '.disabled'), true)
  await set('.parallel-replace select', locks.items[0].id)
  await exists('.parallel-pin:enabled')
  assert.match(await evaluate(find('.parallel-pin') + '.textContent'), /复验并替换/)
  await set('.parallel-scrub input', '2')
  await waitFor(`${find('.parallel-replace select')}?.value === ''`, 'changing steps cleared replacement')
  await set('.parallel-scrub input', '3')
  await exists('.parallel-replace select:enabled')
  assert.equal(await evaluate(find('.parallel-pin') + '.disabled'), true)
  await click('.parallel-lock + .text-button')
  await exists('.parallel-keep:enabled')
  await click(pause)
  await waitFor(`${find(pause)}?.textContent === '继续'`, 'paused at loss')
  await realClick('restart', 2, true)
  await exists('.parallel-inspect input:enabled')
  await set('.parallel-inspect select', 'errors')
  assert.match(await evaluate(find('.parallel-inspect') + '.innerText'), /C 版.*再玩一次.*#restart[\s\S]*第 3 步.*errors.*1 → 2/)
  assert.equal(await evaluate(find('.parallel-scrub input') + '.max'), '3')
  assert.deepEqual(await phase(), ['lost', 'lost', 'lost'])
  await set('.parallel-inspect input', '为什么第二次错放会停线？')
  await exists('.parallel-related summary')
  await click('.parallel-related summary')
  await exists('.parallel-related[open]')
  const related = await evaluate(find('.parallel-related') + '.innerText')
  assert.match(related, /2 项[\s\S]*弱操作 · 桌面 · 第 3 步.*phase = "lost"[\s\S]*弱操作 · 手机/)
  await evaluate(find('.parallel-modes') + '.scrollIntoView({block:"start"})')
  await fits(); await capture('jam-question')
  await resize(390, 844); await fits()
  await evaluate(find('.parallel-inspect') + '.scrollIntoView({block:"center"})')
  await capture('jam-question-narrow')
  await resize(1440, 980)
  await click('.parallel-inspect .parallel-intent button')
  const draft = find('textarea[aria-label=给专家团的需求]')
  await waitFor(`${draft}?.value.includes('为什么第二次错放会停线？')`, 'paused position handoff')
  const question = await evaluate(draft + '.value')
  assert.ok(question.includes('read_project(world_focus="tuning:minimum_jars")'))
  assert.match(question, /独立复验[\s\S]*弱操作 · 桌面[\s\S]*弱操作 · 手机/)
  assert.match(question, /C 版.*#restart[\s\S]*errors.*1 → 2[\s\S]*#start.*#lemon.*#berry/)
  assert.doesNotMatch(question, /点击 #restart|__ruojing_coplay|http:\/\//)
  assert.deepEqual(await request(jam + '/game-tuning'), original)
  assert.deepEqual(await request(jam + '/playtest-baselines'), locks)
  assert.deepEqual(await request(jam + '/runs'), [])
  assert.deepEqual(browser.errors, [])
  assert.deepEqual(browser.consoleErrors, [])
  console.log('PASS: jam template, A lost / B won / C lost / D lost, locks checked, pause, read-only hit testing, question draft, resume and cancelled replacement')

  // The short route and high goal each admit a win, but their combination cannot.
  await evaluate(`location.hash = '${route(glider.id)}'`)
  await openStudio(glider.id, standard.current_revision)
  await ready()
  for (const button of ['start', 'left', 'right', 'right', 'right']) await realClick(button, 0)
  assert.deepEqual((await rows()).lift, ['4', '4', '4'])
  await click('.parallel-use')
  await exists('.fusion-setup')
  await set('.fusion-axis select', 'route_length')
  await set('.fusion-axis input', '4')
  await set('.fusion-axis + .fusion-axis select', 'lift_goal')
  await set('.fusion-axis + .fusion-axis input', '6')
  await exists('.fusion-proof')
  assert.match(await evaluate(find('.fusion-proof') + '.innerText'), /D 版已证无解.*4 点气流.*6 点/)
  assert.equal(await evaluate('document.querySelectorAll(".fusion-proof p").length'), 1)
  await set('.fusion-axis + .fusion-axis input', '3')
  assert.equal(await evaluate(find('.fusion-proof') + ' === null'), true)
  await set('.fusion-axis + .fusion-axis input', '6')
  await exists('.fusion-proof')
  await resize(390, 844); await fits(); await capture('glider-proof-narrow')
  await resize(1440, 980); await fits(); await capture('glider-proof')
  await click('.fusion-run')
  await exists('.fusion-matrix', 90000)
  assert.deepEqual(await phase(), ['playing', 'won', 'playing', 'lost'])
  const combined = '.fusion-matrix article[data-slot=D]'
  await click(combined + ' button.parallel-lane')
  assert.match(await evaluate(find(combined + ' .fusion-issue') + '.textContent'), /已证无解/)
  assert.equal(await evaluate(find('.fusion-verify') + '.disabled'), true)
  assert.equal(await evaluate(find('.fusion-keep') + ' === null'), true)
  await waitFor(`[...document.querySelectorAll('.fusion-matrix img')].filter(img => img.naturalWidth > 0).length === 4`)
  await fits(); await capture('glider-comparison')
  assert.deepEqual(await request(gliderBase + '/game-tuning'), standard)
  assert.deepEqual(await request(gliderBase + '/runs'), [])
  assert.deepEqual(browser.errors, [])
  assert.deepEqual(browser.consoleErrors, [])
  console.log('PASS: glider proof before trial, feasible individual settings, impossible pair visible but not adoptable')
} catch (error) {
  if (browser) await browser.screenshot(path.join(output, 'failure.png')).catch(() => {})
  if (browser?.errors.length || browser?.consoleErrors.length) console.error(browser.errors, browser.consoleErrors)
  if (log) console.error(log.slice(-2200))
  throw error
} finally {
  if (browser) await browser.close()
  server.kill()
}
