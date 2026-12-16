// Production UI, disposable home and local browser. Pass a migration check.py
// output folder as the optional first argument to include the archived copies.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { randomUUID } from 'node:crypto'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', 'coplay-kit-' + Date.now())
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
const samples = process.argv[2] ? ['--coplay-copies', path.resolve(process.argv[2])] : []
const server = spawn(process.env.RUOJING_PYTHON || 'python', ['-B', 'scripts/serve_iteration_acceptance.py',
  '--output', home, '--port', String(port), '--coplay', ...samples], {
  cwd: path.join(root, 'core'), windowsHide: true, stdio: ['ignore', 'ignore', 'pipe'],
  env: { ...process.env, RUOJING_AUTH_TOKEN: token, RUOJING_CREATOR_ORIGINS: base, RUOJING_HOME: home,
    RUOJING_WEB_DIST: process.env.RUOJING_WEB_DIST || path.join(root, 'web/dist'), RUOJING_BROWSER: executable, PYTHONIOENCODING: 'utf-8' },
})
let browser, log = ''
server.stderr.on('data', chunk => { log += chunk })
console.log('OUTPUT:', output)
try {
  for (let attempt = 0; attempt < 160; attempt++) {
    try { if ((await fetch(base + '/api/health')).ok) break } catch {}
    if (server.exitCode !== null || attempt === 159) throw Error(log || 'Core failed to start')
    await sleep(180)
  }
  const { project_id: plain, coplay_id: kit, copies } = JSON.parse(await readFile(path.join(home, 'manifest.json'), 'utf8'))
  const api = async (pid, route) => {
    const response = await fetch(base + '/api/projects/' + pid + '/' + route, { headers: { Authorization: 'Bearer ' + token } })
    if (!response.ok) throw Error(route + ' ' + await response.text())
    return response.json()
  }
  browser = await openBrowser({ executable, profile: path.join(output, 'edge'), width: 1440, height: 900 })
  const { send, evaluate, waitFor, click } = browser
  const capture = name => browser.screenshot(path.join(output, name + '.png'))
  const find = selector => `document.querySelector(${JSON.stringify(selector)})`
  const exists = (selector, timeout = 20000) => waitFor('!!' + find(selector), selector, timeout)
  const select = async (selector, value) => evaluate(`(() => {
    const control = ${find(selector)}
    control.value = ${JSON.stringify(value)}
    control.dispatchEvent(new Event('change', { bubbles: true }))
  })()`)
  const resize = async (width, height) => {
    await send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: false })
    await sleep(280)
    const overflow = await evaluate(`[...document.querySelectorAll('.modal,.modal-body,.modal-header,.modal-footer,.co-play-check dl,.parallel-modes,.rule-editor,.rule-cursor')]
      .filter(el => el.scrollWidth > el.clientWidth + 1).map(el => [el.className, el.scrollWidth, el.clientWidth])`)
    assert.deepEqual(overflow, [])
  }
  const route = id => '#/projects/' + id + '/gamemind'
  const check = '.mind-heading button[aria-label="检查共创接入"]:enabled'
  async function openMind(id) {
    const { revision } = await api(id, 'game-mind')
    await evaluate(`location.hash = '${route(id)}'`)
    await waitFor(`${find('.mind-heading small')}?.title === '${revision}' && !!${find(check)}`, 'current revision')
    await sleep(400)
    await exists(check)
    assert.equal(await evaluate('!!document.querySelector(".co-play-check, .game-mind iframe")'), false)
    return revision
  }
  async function diagnose() {
    await click(check)
    await exists('.co-play-check [data-topic=replay]', 45000)
    await sleep(250)
    return evaluate(`Object.fromEntries([...document.querySelectorAll('.co-play-check [data-topic]')].map(el => [el.dataset.topic,el.dataset.status]))`)
  }
  const ready = { state: 'observed', tuning: 'declared', pause: 'observed', rules: 'declared', replay: 'observed' }
  const key = async (code, key, windowsVirtualKeyCode) => {
    for (const type of ['rawKeyDown', 'keyUp']) await send('Input.dispatchKeyEvent', { type, code, key, windowsVirtualKeyCode })
  }
  const control = async id => {
    const selector = '.parallel-control[title="#' + id + '"]:enabled'
    await exists(selector)
    const previous = Number(await evaluate(find('.parallel-scrub input') + '?.max ?? 0'))
    await click(selector)
    await waitFor(`${find('.parallel-scrub input')}?.max === '${previous + 1}' && !!${find('.parallel-modes button.secondary:enabled')}`, id)
  }
  const pause = '.parallel-modes > button.secondary:first-of-type:enabled'
  const rows = () => evaluate(`Object.fromEntries([...document.querySelectorAll('.parallel-readings tbody tr')].map(row =>
    [row.cells[0].textContent, [...row.querySelectorAll('td')].map(cell => JSON.parse(cell.textContent))]))`)
  async function checkFrames(selector, count) {
    const props = await evaluate(`[...document.querySelectorAll(${JSON.stringify(selector)})].map(frame =>
      frame.hasAttribute('credentialless') && frame.referrerPolicy === 'no-referrer' && frame.sandbox.contains('allow-scripts'))`)
    assert.deepEqual(props, Array(count).fill(true))
  }
  async function compare(name, condition, field, expected) {
    await click(pause)
    await exists('.parallel-rules:enabled')
    if (name === 'kit') {
      await resize(390, 844); await capture('pause-narrow'); await resize(1440, 900)
    }
    await capture(name + '-pause')
    await click('.parallel-rules')
    await exists('.rule-return:enabled')
    await checkFrames('.rule-timeline iframe', 3)
    const status = await evaluate(find('.rule-timeline') + '.innerText')
    assert.match(status, /近似回放/)
    const drift = await evaluate(`[...document.querySelectorAll('.pause-comparison strong')].map(label => label.textContent)`)
    if (drift.length) {
      assert.match(status, /推演只适用于重建副本/)
      console.log('Live vs replay drift:', name, drift)
      assert.deepEqual(drift, ['overflow'])
      await capture(name + '-drift')
    } else assert.match(status, /与暂停时一致/)
    assert.ok((await evaluate(find('.rule-return') + '.innerText')).includes(condition))
    await click('.rule-return')
    await exists('.rule-mode')
    await exists('.rule-compare:enabled')
    await click('.rule-compare')
    await exists('.first-observation')
    assert.match(await evaluate(find('.rule-timeline') + '.innerText'), /原规则复跑一致[\s\S]*1 次改变结果/)
    await evaluate(find('.first-observation') + '.open = true')
    const differences = await evaluate(`Object.fromEntries([...document.querySelectorAll('.first-observation strong')].map(label =>
      [label.textContent, [...label.parentElement.querySelectorAll('span')].map(node => node.textContent)]))`)
    assert.deepEqual(differences[field], expected.map(item => JSON.stringify(item)), JSON.stringify(differences))
    await evaluate(find('.first-observation') + '.scrollIntoView({block:"start"})')
    await capture(name + '-rule')
    if (name === 'kit') {
      await resize(390, 844); await capture('rule-narrow'); await resize(1440, 900)
    }
    await click('.rule-timeline .modal-footer button:first-child')
    await exists('.parallel-rules:enabled')
    assert.equal((await rows())[field][0], expected[0])
    if (name === 'kit') {
      // Each reloaded lane must start with empty saves, including after the
      // winning hypothetical branch and original-rule rerun have written theirs.
      const restored = await rows()
      assert.deepEqual(restored.best, [4, 2, 6])
      assert.deepEqual(restored.plays, [1, 1, 1])
      console.log('PASS: local and session saves stay local to each experiment and reset on replay')
      // Pin the real loss while the restored A lane is paused. The winning
      // experimental predicate must never become a baseline for the game.
      await select('.parallel-pick select', '0')
      await exists('.parallel-pin:enabled')
      await select('.parallel-lock select', field)
      await click('.parallel-pin')
      await waitFor(`!!${find('.parallel-saved')} || !!${find('.parallel-lock [role=alert]')}`, 'recheck baseline', 90000)
      assert.equal(await evaluate(find('.parallel-lock [role=alert]') + '?.innerText ?? ""'), '')
      const { items } = await api(kit, 'playtest-baselines')
      assert.equal(items.length, 1)
      assert.equal(items[0].source_revision, original)
      const { steps } = items[0].scenario
      assert.equal(steps.at(-1).expect.path, field)
      assert.equal(steps.at(-1).expect.value, expected[0])
      // Saving refreshes the parent GameMind revision and temporarily disables input.
      await exists(pause)
      await evaluate(find('.parallel-saved') + '.scrollIntoView({block:"center"})')
      await capture('kit-lock')
      console.log('PASS: a fresh verification locked the original loss after returning from a winning simulation')
    }
    await click(pause)
    await exists('.parallel-modes[data-paused=false]')
    await click('.parallel-studio .modal-header .icon-btn')
    return { values: differences[field].map(value => JSON.parse(value)), drift }
  }

  await send('Page.navigate', { url: base })
  await waitFor('document.readyState === "complete"')
  await evaluate(`sessionStorage.setItem('ruojing.session:${base}', '${token}'); history.replaceState(null, '', '${route(kit)}')`)
  await browser.reload()
  const original = await openMind(kit)
  assert.equal(await evaluate(`performance.getEntriesByType('resource').some(e=>e.name.includes('/preview?snapshot=true'))`), false)
  await click(check)
  await exists('.co-play-check [role=status]')
  await key('Escape', 'Escape', 27)
  await waitFor(`!${find('.co-play-check')} && document.activeElement === ${find(check)}`, 'close cancels and restores focus')
  assert.deepEqual(await diagnose(), ready)
  await checkFrames('.co-play-check iframe', 1)
  await capture('check')
  await evaluate('document.documentElement.dataset.theme = "dark"')
  await resize(390, 844); await capture('check-dark-narrow')
  await resize(320, 568); await resize(1440, 900)
  await evaluate('document.documentElement.dataset.theme = "light"')
  await click('.co-play-check .modal-footer .primary')
  await exists('.parallel-control[title="#start"]:enabled')
  await checkFrames('.parallel-games iframe', 3)
  await sleep(250)
  assert.deepEqual((await rows()).best, [0, 0, 0])
  assert.deepEqual((await rows()).plays, [0, 0, 0])
  await control('start')
  await control('light')
  await control('light')
  assert.deepEqual((await rows()).phase, ['lost', 'lost', 'won'])
  await compare('kit', '能量达到目标', 'phase', ['lost', 'won'])
  const openLocks = '.mind-tools [data-tool=regression]:enabled'
  await exists(openLocks)
  await click(openLocks)
  const verify = '.play-regression .modal-footer .primary:enabled'
  await exists(verify)
  assert.match(await evaluate(find('.regression-plan') + '.innerText'), /phase = "lost"/)
  await click(verify)
  await exists('.play-regression .playtest-record [data-status]', 90000)
  const { report, items } = await api(kit, 'playtest-regression')
  assert.equal(report.revision, original)
  assert.deepEqual(report.results.map(row => [row.baseline_id, row.status]), [[items[0].id, 'passed']])
  await capture('kit-regression')
  await click('.play-regression .modal-footer .secondary')
  console.log('PASS: saved original outcome replays independently at the original revision')
  assert.equal((await api(kit, 'game-mind')).revision, original)
  assert.deepEqual(await api(kit, 'runs'), [])
  console.log('PASS: passive page, cancel, focus, checks, mobile, real parameter effect, predicate, control rerun and return')

  // Use the normal editor command on a disposable frame with a live canvas.
  const { url } = await api(kit, 'preview?snapshot=true')
  const frame = await evaluate(`(async () => {
    const game = document.createElement('iframe'), id = crypto.randomUUID(), url = new URL('${url}')
    url.searchParams.set('__ruojing_edit', '1')
    const response = new Promise(resolve => {
      const receive = event => {
        if (event.source !== game.contentWindow || event.data.id !== id) return
        removeEventListener('message', receive)
        const { type, paused, image, message } = event.data
        resolve([type, paused, image?.size > 100, message ?? ''])
      }
      addEventListener('message', receive)
      setTimeout(() => resolve(['capture timeout']), 7500)
    })
    game.src = url.href
    game.width = 800; game.height = 640
    game.style.cssText = 'position:fixed;inset:0;z-index:1000'
    game.onload = () => game.contentWindow.postMessage({type:'ruojing.edit.capture',id}, url.origin)
    document.body.append(game)
    const result = await response
    game.contentWindow.postMessage({type:'ruojing.edit.release',id}, url.origin)
    game.remove()
    return result
  })()`)
  assert.deepEqual(frame, ['ruojing.edit.frame', true, true, ''])
  console.log('PASS: annotation captures the paused canvas')
  const observed = {}
  if (copies) for (const [name, moves, condition, field, expected] of [
    ['pond1', ['k2'], '石面完整', 'phase', ['lost', 'playing']],
    ['snow1', ['k2', 'k2'], '温度高于零', 'phase', ['frozen', 'playing']],
    ['tram1', ['k1'], '轨道与目标相同', 'score', [0, 1]],
    ['cloud2', ['k2'], '选择投递', 'total', [0, 1]],
  ]) {
    const id = copies[name], revision = await openMind(id)
    const status = await diagnose()
    assert.deepEqual(status, ready)
    await click('.co-play-check .modal-footer .primary')
    await exists('.parallel-control[title="#start"]:enabled')
    await sleep(300)
    for (const action of ['start', ...moves]) await control(action)
    const { values, drift } = await compare(name, condition, field, expected)
    assert.equal((await api(id, 'game-mind')).revision, revision)
    assert.deepEqual(await api(id, 'runs'), [])
    observed[name] = { revision, status, moves, condition, field, values, drift }
    console.log('PASS:', name, condition, field, values)
  }
  await writeFile(path.join(output, 'comparisons.json'), JSON.stringify(observed, null, 2))

  await openMind(plain)
  const missing = await diagnose()
  assert.equal(missing.tuning, 'missing')
  await capture('check-missing')
  await click('.co-play-check .modal-footer .primary')
  await waitFor(`${find('textarea[aria-label=给专家团的需求]')}?.value.includes('请检查 Web 游戏的共创接入')`, 'local draft')
  assert.deepEqual(await api(plain, 'runs'), [])
  await openMind(kit)
  await evaluate(`(() => {
    const original = window.fetch
    window.fetch = async (...args) => {
      const res = await original(...args)
      if (!res.url.endsWith('/game-mind')) return res
      window.fetch = original
      return Response.json({ ...await res.json(), revision: 'changed-while-checking' })
    }
  })()`)
  await click(check)
  await exists('.co-play-check [role=alert]')
  assert.equal(await evaluate('!!document.querySelector(".co-play-check .primary")'), false)
  await sleep(300); await click('.co-play-check .modal-footer button')
  await exists('.co-play-check [data-topic=rules][data-status=declared]')
  console.log('PASS: missing integration, no automatic sends, changed revision invalidates results, retry')

  // Take the other shortcut from the diagnostic. This time retain the
  // actual input timings and compare against the recording, not a live lane.
  await click('.co-play-check .modal-footer .secondary')
  await exists('.machine-intro')
  await click('.play-machine .modal-footer .primary')
  await exists('.play-recorder.active')
  await checkFrames('iframe.play-frame', 1)
  await sleep(450)
  await key('Enter', 'Enter', 13)
  await sleep(200)
  await key('Digit1', '1', 49)
  await sleep(300)
  await key('Digit1', '1', 49)
  await waitFor(`${find('.play-recorder.active strong')}?.textContent.includes("3 步")`, 'record three actions')
  await sleep(300)
  await click('.play-recorder.active button.primary')
  await exists('.open-rule-timeline')
  await click('.open-rule-timeline')
  await exists('.rule-seek:enabled')
  await evaluate(`(() => {
    const cursor = document.querySelector('.rule-cursor input')
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(cursor, cursor.max)
    cursor.dispatchEvent(new Event('input', { bubbles: true }))
  })()`)
  await click('.rule-seek')
  await exists('.rule-return:enabled')
  const recorded = await evaluate(find('.rule-timeline [role=status]') + '.innerText')
  assert.match(recorded, /三份副本在此刻的观测一致/)
  assert.match(recorded, /录制状态吻合 3\/3/)
  assert.match(recorded, /定时状态吻合 ([1-9]\d*)\/\1\b/)
  assert.doesNotMatch(recorded, /近似回放/)
  assert.match(await evaluate(find('.rule-readings') + '.innerText'), /phase\s*"?lost"?/)
  assert.equal((await api(kit, 'game-mind')).revision, original)
  assert.deepEqual(await api(kit, 'runs'), [])
  assert.deepEqual(browser.errors, [])
  assert.deepEqual(browser.consoleErrors, [])
  console.log('PASS: direct recording, three actual keys, matching input and clock samples')
} catch (error) {
  if (browser) await browser.screenshot(path.join(output, 'failure.png')).catch(() => {})
  if (browser?.errors.length || browser?.consoleErrors.length) console.error(browser.errors, browser.consoleErrors)
  if (log) console.error(log.slice(-2200))
  throw error
} finally {
  if (browser) await browser.close()
  server.kill()
}
