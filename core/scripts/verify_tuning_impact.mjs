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
const output = path.join(root, '.validation', 'tuning-impact-' + Date.now())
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
  '--studio', '--tuning-review', '--output', home, '--port', String(port)], {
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
  const { studio_id: pid } = JSON.parse(await readFile(path.join(home, 'manifest.json'), 'utf8'))
  const api = async (route, body) => {
    const response = await fetch(`${base}/api/projects/${pid}/${route}`, {
      method: body ? 'POST' : 'GET', body: JSON.stringify(body),
      headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
    })
    if (!response.ok) throw Error(await response.text())
    return response.json()
  }
  const original = await api('game-tuning')
  const baselines = await api('playtest-regression')
  browser = await openBrowser({ executable, profile: path.join(output, 'edge'), width: 1440, height: 1000 })
  const { send, evaluate, waitFor, click } = browser
  await send('Page.navigate', { url: base })
  await waitFor('document.readyState === "complete"')
  await evaluate(`sessionStorage.setItem('ruojing.session:${base}', '${token}'); history.replaceState(null, '', '#/projects/${pid}/gamemind')`)
  await browser.reload()
  async function inspect() {
    await waitFor('document.querySelector(".tuning-impact input")?.value === "500"', 'next tuning value')
    await click('.tuning-impact form button')
    await waitFor('!!document.querySelector(".impact-summary, .tuning-impact [role=alert]")', 'source checks', 20000)
    const text = await evaluate('document.querySelector(".tuning-impact").innerText')
    for (const expected of ['可能与体验锁冲突', 'index.html:34:', 'index.html:42:', 'land', 'jump_speed >= 500',
      '假 → 真', '初次跳跃', 'phase = lost', '按键 Space 300 ms', '种子 0']) {
      assert.ok(text.includes(expected), text)
    }
  }
  await waitFor('!!document.querySelector("[data-tool=impact]:enabled")', 'GameMind', 30000)
  await click('[data-tool=impact]')
  await inspect()
  await browser.screenshot(path.join(output, 'desktop.png'))
  for (const width of [390, 320]) {
    await send('Emulation.setDeviceMetricsOverride', { width, height: 844, deviceScaleFactor: 1, mobile: false })
    await sleep(250)
    const overflow = await evaluate(`[...document.querySelectorAll('.tuning-impact, .tuning-impact .modal-body, .tuning-impact .modal-footer, .impact-row')]
      .filter(el => el.scrollWidth > el.clientWidth + 1).map(el => el.className)`)
    assert.deepEqual(overflow, [])
    await browser.screenshot(path.join(output, 'narrow-' + width + '.png'))
  }
  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false })
  await click('.impact-row button')
  await waitFor(`(() => { const el = document.querySelector('textarea.file-editor-input')
    return location.hash.includes('/workspace') && el?.value.slice(el.selectionStart).startsWith('jump_speed') })()`, 'editor cursor')
  await evaluate(`location.hash = '#/projects/${pid}/gamemind'`)
  await waitFor('!!document.querySelector("[data-tool=world]:enabled")')
  await click('[data-tool=world]')
  await waitFor('!!document.querySelector(".world-list button[title=\\\"tuning:jump_speed\\\"]")')
  await click('.world-list button[title="tuning:jump_speed"]')
  await click('.world-preview-parameter')
  await inspect()
  await click('.tuning-impact input')
  await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'ArrowDown', code: 'ArrowDown', windowsVirtualKeyCode: 40 })
  await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'ArrowDown', code: 'ArrowDown', windowsVirtualKeyCode: 40 })
  await waitFor('!document.querySelector(".impact-summary") && !!document.querySelector(".tuning-impact .modal-footer .primary:disabled")', 'invalidate preview')
  await click('.tuning-impact .modal-footer .secondary')
  await waitFor('!!document.querySelector(".world-preview-parameter")')
  await click('.world-preview-parameter')
  await inspect()
  await click('.tuning-impact .modal-footer .primary')
  await waitFor('document.querySelector(".request-composer textarea")?.value.includes("jump_speed") && !!document.querySelector(".tuning-association")', 'editable draft')
  assert.deepEqual(await api('runs'), [])
  await sleep(500)
  await browser.reload()
  await waitFor('!!document.querySelector(".tuning-association") && !!document.querySelector(".request-composer .send-button:enabled")', 'restore binding and finish loading the conversation')
  await click('.request-composer .send-button')
  await waitFor('!!document.querySelector(".plan-impact")', 'plan awaiting approval', 30000)
  assert.match(await evaluate('document.querySelector(".plan-impact").textContent'), /phase = lost/)
  assert.match(await evaluate('document.querySelector(".tuning-freeze").textContent'), /批准后锁定 jump_speed = 500/)
  await click('.tuning-scope summary')
  assert.match(await evaluate('document.querySelector(".tuning-scope").innerText'), /ruojing:outcome（result）/)
  assert.match(await evaluate('document.querySelector(".tuning-scope").innerText'), /调参集成校验/)
  await sleep(250)
  await browser.screenshot(path.join(output, 'review.png'))
  await click('.plan-actions .primary')
  await waitFor('!document.querySelector(".plan-review")', 'approval')
  await waitFor('document.querySelector(".tuning-progress")?.textContent.includes("未发布")', 'failed replay', 45000)
  const [run] = await api('runs')
  assert.ok(run.approved_review_hash && run.tasks.length && run.status === 'incomplete', run.error)
  assert.deepEqual(run.tuning_checks.map(row => row.status), ['failed', 'passed'])
  assert.match(run.error, /won/)
  assert.match(run.error, /复审/)
  assert.ok(!run.staged_publication)
  await waitFor('document.querySelector(".chat-tuning-outcome")?.innerText.includes("未发布")')
  assert.ok(await evaluate(`(() => {
    const prompt = document.querySelector('.run-prompt').getBoundingClientRect()
    const outcome = document.querySelector('.chat-tuning-outcome').getBoundingClientRect()
    return prompt.top >= 0 && prompt.bottom < outcome.top && outcome.bottom < document.querySelector('.composer-dock').getBoundingClientRect().top
      && !document.querySelector('.chat-records').open && !document.querySelector('.inspector').getClientRects().length
  })()`), 'the prompt and failed outcome precede the collapsed technical details')
  await browser.screenshot(path.join(output, 'chat-result.png'))
  await click('.chat-context')
  await waitFor('document.querySelector(".chat-context-dialog")?.innerText.includes("跳跃初速度 450 → 500")')
  await evaluate('Promise.all(document.querySelector(".chat-context-dialog").parentElement.getAnimations({subtree:true}).map(animation => animation.finished)).then(() => true)')
  await browser.screenshot(path.join(output, 'chat-context.png'))
  await click('.chat-context-dialog [aria-label="关闭弹窗"]')
  await waitFor('document.activeElement === document.querySelector(".chat-context")')
  assert.match(await evaluate('document.querySelector(".chat-tuning-outcome").innerText'), /原有规则要求玩家失败，实际结果却是获胜/)
  await click('.chat-tuning-outcome details summary')
  assert.match(await evaluate('document.querySelector(".chat-tuning-outcome details").innerText'), /lost.*won/)
  await click('.chat-tuning-outcome details summary')
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await waitFor('document.querySelector(".team-stream").clientWidth <= 390')
  await browser.screenshot(path.join(output, 'chat-mobile.png'))
  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false })
  await waitFor('document.querySelector(".team-stream").clientWidth > 900')
  await click('.chat-details-toggle')
  await waitFor('!!document.querySelector(".inspector:not([hidden]) .verification-panel")')
  await browser.screenshot(path.join(output, 'chat-details.png'))
  await click('.chat-details-head button')
  await click('.chat-retest button')
  await waitFor('document.querySelector(".request-composer textarea").value.includes("初次跳跃")')
  assert.equal((await api('runs')).length, 1, 'drafting does not start a run')
  await click('.chat-records > summary')
  await evaluate(`document.querySelectorAll('.tuning-progress details:not(.tuning-scope)').forEach(el => { el.open = true })
    document.querySelector('.tuning-progress').scrollIntoView({block:'start'})`)
  await waitFor('document.querySelector(".tuning-progress")?.innerText.includes("查看原始报告")', 'baseline report')
  await waitFor('!!document.querySelector(".tuning-progress a[href]")', 'original report link')
  const evidence = await evaluate(`(async () => {
    const response = await fetch(document.querySelector('.tuning-progress a[href]').href)
    const report = await response.json()
    return [report.run_id, report.id, report.checks[0].actual]
  })()`)
  assert.deepEqual(evidence, [run.id, Object.values(run.baseline_results)[0].evidence_id, 'won'])
  await sleep(250)
  await browser.screenshot(path.join(output, 'integration.png'))
  for (const width of [390, 320]) {
    await send('Emulation.setDeviceMetricsOverride', { width, height: 844, deviceScaleFactor: 1, mobile: false })
    await sleep(250)
    assert.equal(await evaluate(`(() => { const el = document.querySelector('.tuning-progress')
      return el.scrollWidth <= el.clientWidth + 1 })()`), true)
  }
  assert.deepEqual(await api('game-tuning'), original)
  assert.deepEqual(await api('playtest-regression'), baselines)
  assert.deepEqual(browser.errors, [])
  assert.deepEqual(browser.consoleErrors, [])
  console.log('PASS: impact, mobile, editor, draft, approval, failed integration, repair, recheck, real replay conflict and isolated live game')
} catch (error) {
  if (browser) await browser.screenshot(path.join(output, 'failure.png')).catch(() => {})
  if (log) console.error(log.slice(-2000))
  throw error
} finally {
  if (browser) await browser.close()
  server.kill()
}
