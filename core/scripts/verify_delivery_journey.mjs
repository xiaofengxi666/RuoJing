// Mandatory browser journey. Deterministic model/vision adapters, real production
// APIs, scheduler, engine checks, Chromium inputs, IndexedDB and independent ZIP.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { access, mkdir, readFile, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const args = new Map()
for (let i = 2; i < process.argv.length; i++) args.set(process.argv[i], process.argv[++i])
const executable = args.get('--browser') || process.env.RUOJING_BROWSER
assert.ok(executable, '--browser or RUOJING_BROWSER is required; missing browser is a failure')
await access(executable)
const output = path.resolve(args.get('--output') || path.join(root, '.validation', 'delivery-journey-' + Date.now()))
await mkdir(output, { recursive: true })
let python = args.get('--python') || process.env.RUOJING_PYTHON
if (!python) {
  const local = path.join(root, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python')
  try { await access(local); python = local } catch { python = 'python' }
}
const checks = [], screenshots = []
const mark = name => { checks.push(name); console.log('PASS: ' + name) }
const freePort = () => new Promise((resolve, reject) => {
  const server = createServer(); server.on('error', reject)
  server.listen(0, '127.0.0.1', () => { const port = server.address().port; server.close(() => resolve(port)) })
})
let backend, staticServer, browser, logs = '', failure, previousInstance, recovery
const instances = []
const token = 'delivery-journey-isolated-test-token-0123456789abcdef'
const port = await freePort(), base = `http://127.0.0.1:${port}`, data = path.join(output, 'data')
async function launch() {
  backend = spawn(python, ['-B', 'scripts/serve_delivery_acceptance.py', '--output', data, '--port', String(port)], {
    cwd: path.join(root, 'core'), windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'],
    env: { ...process.env, RUOJING_AUTH_TOKEN: token, RUOJING_CREATOR_HOSTS: '127.0.0.1,localhost',
      RUOJING_CREATOR_ORIGINS: base, RUOJING_WEB_DIST: path.join(root, 'web/dist'), PYTHONIOENCODING: 'utf-8', PYTHONDONTWRITEBYTECODE: '1' },
  })
  backend.stdout.on('data', chunk => { logs += chunk }); backend.stderr.on('data', chunk => { logs += chunk })
  backend.on('error', error => { logs += error.stack })
  for (let i = 0; i < 120; i++) {
    try {
      const response = await fetch(base + '/api/delivery-fixture/instance', {
        headers: { Authorization: 'Bearer ' + token }, signal: AbortSignal.timeout(1000),
      })
      if (response.ok) {
        const current = await response.json()
        if (current.id !== previousInstance) {
          previousInstance = current.id; instances.push(current); return
        }
      }
    } catch {}
    if (backend.exitCode !== null) throw Error('Fixture exited: ' + logs)
    await sleep(100)
  }
  throw Error('Fixture did not start: ' + logs)
}
async function stop(child) {
  if (!child || child.exitCode !== null || child.signalCode !== null) return
  const exited = once(child, 'exit')
  if (process.platform === 'win32') {
    // A Windows venv launcher may own another Python process. Kill the whole
    // isolated child tree, otherwise a supposed restart can reuse the old Core.
    const killer = spawn('taskkill', ['/PID', String(child.pid), '/T', '/F'], { windowsHide: true, stdio: 'ignore' })
    const [code] = await once(killer, 'exit')
    assert.ok(code === 0 || child.exitCode !== null || child.signalCode !== null, 'Could not stop isolated service tree')
  } else child.kill()
  await exited
}
async function request(method, route, body, status) {
  const response = await fetch(base + route, { method, headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' }, body: body === undefined ? undefined : JSON.stringify(body) })
  if (status) { assert.equal(response.status, status, await response.clone().text()); return response.json() }
  assert.ok(response.ok, `${method} ${route}: ${response.status} ${await response.clone().text()}`)
  return response.json()
}
async function waitRun(id, { minResumeCount = 0 } = {}) {
  const deadline = Date.now() + 120000
  while (Date.now() < deadline) {
    const run = await request('GET', '/api/runs/' + id)
    if ((run.resume_count ?? 0) >= minResumeCount && !['queued', 'planning', 'running', 'awaiting_approval'].includes(run.status)) return run
    await sleep(150)
  }
  throw Error('Verification run did not finish: ' + id)
}
async function finishVerification(id) {
  let run = await waitRun(id)
  if (run.status === 'interrupted' && run.pause_reason === 'run_token_budget') {
    await request('POST', '/api/runs/' + id + '/resume', { max_run_tokens: 200000 })
    run = await waitRun(id)
    assert.equal(run.id, id)
    mark('Budget pause resumes the same frozen run with an explicitly increased fixture budget')
  }
  return run
}
async function command(command, argv, cwd = root) {
  const child = spawn(command, argv, { cwd, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
  let text = ''; child.stdout.on('data', chunk => { text += chunk }); child.stderr.on('data', chunk => { text += chunk })
  const [code] = await once(child, 'exit'); assert.equal(code, 0, text)
  return text
}
try {
  // This child exercises actual unsent File objects, tab/unmount/refresh and
  // confirmation handling at desktop and 390px; no records are seeded.
  console.log(await command(process.execPath, [path.join(root, 'core/scripts/verify_delivery_drafts.mjs'), '--browser', executable, '--python', python, '--output', path.join(output, 'drafts')]))
  mark('Desktop and 390px real IndexedDB/File draft journey')
  await launch()
  const { project_id: pid } = JSON.parse(await readFile(path.join(data, 'manifest.json'), 'utf8'))
  const route = '/api/projects/' + pid
  browser = await openBrowser({ executable, profile: path.join(output, 'browser'), width: 1440, height: 1080 })
  const fill = (selector, value) => browser.evaluate(`(()=>{const el=document.querySelector(${JSON.stringify(selector)});Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el),'value').set.call(el,${JSON.stringify(value)});el.dispatchEvent(new Event('input',{bubbles:true}));el.dispatchEvent(new Event('change',{bubbles:true}));})()`)
  await browser.send('Page.navigate', { url: base })
  await browser.waitFor('!!document.querySelector("#pair-code")')
  await fill('#pair-code', await readFile(path.join(data, 'pair-code.txt'), 'utf8'))
  await browser.click('.access-gate .primary')
  await browser.waitFor('!!document.querySelector(".rail")')
  await browser.send('Page.navigate', { url: `${base}/#/projects/${pid}/team` })
  // The chat inspector stays mounted while closed. Open it before targeting its controls.
  await browser.waitFor('!!document.querySelector(".chat-details-toggle")')
  if (await browser.evaluate('document.querySelector("#chat-details").hidden')) {
    await browser.click('.chat-details-toggle')
  }
  const verifyButton = '#chat-details:not([hidden]) .verification-panel .secondary:enabled'
  await browser.waitFor(`document.querySelector('${verifyButton}')?.innerText.includes('验证当前版本')`)
  assert.ok(await browser.evaluate(`document.querySelector('.verification-panel').innerText.includes('尚未验证')`))
  mark('Real pairing enters an unverified project without a fabricated pass')
  const before = await request('GET', route + '/versions')
  const projectBefore = await request('GET', route)
  await browser.click(verifyButton)
  await browser.waitFor('!!document.querySelector(".verification-form")')
  assert.ok(await browser.evaluate(`document.querySelector('.verification-form').innerText.includes('事后验证清单')`))
  await browser.click('.modal-backdrop .primary')
  await browser.waitFor(`!document.querySelector('.verification-form')`)
  const first = (await request('GET', route + '/runs/page?limit=1')).items[0]
  const passed = await finishVerification(first.id)
  assert.equal(passed.status, 'completed', JSON.stringify({ error: passed.error, tasks: passed.tasks.map(t => ({ id: t.id, error: t.error, status: t.status })) }))
  assert.equal(passed.tasks.length, 2)
  const delivery = await request('GET', route + '/delivery')
  assert.equal(delivery.state, 'passed'); assert.equal(delivery.accepted, true)
  assert.equal((await request('GET', route + '/versions')).current_source_revision, before.current_source_revision)
  const projectAfter = await request('GET', route)
  for (const key of ['creation_mode', 'production_route', 'expert_roles', 'generation_options']) assert.deepEqual(projectAfter[key], projectBefore[key])
  const evidence = passed.tasks[0].experience.evidence
  assert.deepEqual(new Set(evidence.map(entry => entry.device)), new Set(['desktop', 'mobile']))
  assert.ok(evidence.every(entry => entry.ok && entry.checks.some(check => check.area === 'restart' && check.passed)))
  await browser.waitFor(`document.querySelector('.verification-panel')?.innerText.includes('所选范围验证通过')`)
  await browser.screenshot(path.join(output, 'verification-desktop.png')); screenshots.push('verification-desktop.png')
  await browser.send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  assert.ok(await browser.evaluate('document.documentElement.scrollWidth <= innerWidth + 1'))
  await browser.screenshot(path.join(output, 'verification-mobile.png')); screenshots.push('verification-mobile.png')
  mark('Explicit UI verification uses real desktop/mobile interaction and leaves source/preferences unchanged')

  const acceptance = { goal: '开始、寻路到终点、重开并继续操作', scope: 'increment', criteria: [
    { id: 'journey', description: '开始到重开的完整寻路行为', method: 'playtest', procedure: '开始后右右下下到终点；重开后 moves 为零，继续移动后为一。', required: true, regression: true },
  ], web_coverage: { devices: ['desktop', 'mobile'], areas: ['start', 'controls', 'progress', 'ending', 'restart', 'layout', 'feedback'] } }
  const body = { request_id: 'full-real-journey', expected_revision: delivery.current_revision, acceptance, max_run_tokens: 20000 }
  const full = await request('POST', route + '/verifications', body)
  const fullResult = await finishVerification(full.id)
  assert.equal(fullResult.status, 'completed', JSON.stringify(fullResult.tasks))
  assert.equal((await request('GET', route + '/delivery')).state, 'passed')
  mark('Tagged behavioral criterion passes only with actual start/move/finish/restart assertions on both devices')

  // Simulate a received server result lost to the caller, then retry after a
  // process restart. Stable identity must survive separately from response state.
  const creation = { request_id: 'lost-create-response', name: '响应丢失重试夹具', engine: 'web', dimension: '2d' }
  await request('POST', '/api/projects', creation) // response deliberately discarded
  const created = await request('POST', '/api/projects', creation)
  const attachment = { request_id: 'lost-upload-response', name: 'reference.txt', data: Buffer.from('real isolated attachment').toString('base64') }
  await request('POST', '/api/projects/' + created.id + '/uploads', attachment)
  const uploaded = await request('POST', '/api/projects/' + created.id + '/uploads', attachment)
  const createRun = { request_id: 'lost-run-response', prompt: '保持原型并修改颜色', mode: 'agent' }
  await request('POST', '/api/projects/' + created.id + '/runs', createRun)
  const pending = await request('POST', '/api/projects/' + created.id + '/runs', createRun)
  await browser.close(); browser = undefined
  await stop(backend); await launch()
  assert.equal(instances.length, 2)
  assert.notEqual(instances[0].process_id, instances[1].process_id)
  assert.equal((await request('POST', '/api/projects', creation)).id, created.id)
  assert.equal((await request('POST', '/api/projects/' + created.id + '/uploads', attachment)).id, uploaded.id)
  assert.equal((await request('POST', '/api/projects/' + created.id + '/runs', createRun)).id, pending.id)
  assert.equal((await request('POST', route + '/verifications', body)).id, full.id)
  mark('Create, upload, creation-run and verification retries keep one identity after response loss and core restart')

  const file = await request('GET', route + '/file?path=src%2Fmain.js')
  const broken = file.content.replace('x = 0; y = 0; moves = 0; render();', 'x = 0; y = 0; render();')
  assert.notEqual(broken, file.content)
  await request('PUT', route + '/file?path=src%2Fmain.js', { content: broken, expected_revision: file.revision })
  assert.equal((await request('GET', route + '/delivery')).state, 'stale')
  const brokenRevision = (await request('GET', route + '/delivery')).current_revision
  const failed = await request('POST', route + '/verifications', { ...body, request_id: 'broken-restart', expected_revision: brokenRevision })
  const failedResult = await finishVerification(failed.id)
  assert.equal(failedResult.status, 'incomplete'); assert.equal(failedResult.tasks.length, 2)
  assert.equal((await request('GET', route + '/delivery')).state, 'failed')
  assert.ok(failedResult.repair_draft)
  assert.equal((await request('GET', route + '/file?path=src%2Fmain.js')).content, broken)
  mark('A real broken restart invalidates old acceptance, records failure and offers a repair draft without editing source')

  await writeFile(path.join(data, 'disconnect-after-desktop'), 'once')
  const repair = await request('POST', route + '/runs', { request_id: 'repair-and-reconnect',
    prompt: '修复重开后计数未清零，并在桌面和手机上实际试玩。', mode: 'team', quality: 'low',
    production_route: 'auto', expert_roles: ['web_engineer', 'playtester', 'qa'], max_run_tokens: 400000 })
  const paused = await waitRun(repair.id)
  assert.equal(paused.pause_reason, 'model_connection', JSON.stringify([paused.status, paused.error, paused.tasks.map(t => [t.role, t.error])]))
  const desktop = paused.tasks.find(t => t.role === 'playtester').playtests
  assert.deepEqual(desktop.map(e => [e.device, e.ok]), [['desktop', true]])
  assert.equal((await request('GET', route + '/file?path=src%2Fmain.js')).content, file.content)
  await stop(backend); await launch()
  const waiting = await request('GET', '/api/runs/' + repair.id)
  assert.equal(waiting.status, 'interrupted')
  assert.deepEqual(waiting.token_budget, paused.token_budget)
  browser = await openBrowser({ executable, profile: path.join(output, 'recovery-browser') })
  await browser.send('Page.navigate', { url: base })
  await browser.waitFor('!!document.querySelector("#pair-code")')
  await fill('#pair-code', await readFile(path.join(data, 'pair-code.txt'), 'utf8'))
  await browser.click('.access-gate .primary')
  await browser.waitFor('!!document.querySelector(".rail")')
  await browser.send('Page.navigate', { url: `${base}/#/projects/${pid}/team` })
  await browser.waitFor(`document.querySelector('.recovery-panel')?.innerText.includes('模型连接中断')`)
  const resumeButton = '.recovery-panel button.primary:enabled'
  await browser.waitFor(`(() => {
    const button = document.querySelector(${JSON.stringify(resumeButton)})
    if (!button) return false
    button.scrollIntoView({ block: 'center', behavior: 'instant' })
    const rect = button.getBoundingClientRect()
    return button.contains(document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2))
  })()`)
  await browser.click(resumeButton)
  const resumed = await waitRun(repair.id, { minResumeCount: (waiting.resume_count ?? 0) + 1 })
  assert.equal(resumed.id, paused.id)
  assert.equal(resumed.status, 'completed', resumed.error)
  assert.equal(instances.length, 3)
  assert.notEqual(instances[1].id, instances[2].id)
  const reports = resumed.tasks.find(t => t.role === 'playtester').experience.evidence
  assert.deepEqual(reports.map(e => e.device), ['desktop', 'mobile'])
  assert.equal(reports[0].id, desktop[0].id)
  assert.ok(reports.every(e => e.ok && e.checks.some(c => c.area === 'restart' && c.passed)))
  const completedTools = resumed.events.filter(e => e.type === 'tool.completed' && e.data.ok)
  const repairEdits = completedTools.filter(e => e.data.tool === 'edit_file').length
  const playtestCalls = completedTools.filter(e => e.data.tool === 'play_game').length
  assert.equal(repairEdits, 1)
  assert.equal(playtestCalls, 2)
  const changes = resumed.tasks.flatMap(t => t.changes ?? [])
  assert.deepEqual(changes.map(c => [c.path, c.edits]), [['src/main.js', 1]])
  assert.equal(resumed.token_budget.limit, paused.token_budget.limit)
  assert.ok(resumed.token_budget.used >= paused.token_budget.used)
  const repairedDelivery = await request('GET', route + '/delivery')
  assert.equal(repairedDelivery.state, 'passed')
  assert.equal(repairedDelivery.run_id, repair.id)
  assert.ok(reports.every(report => report.revision === repairedDelivery.current_revision))
  recovery = {
    run_id: resumed.id, revision: repairedDelivery.current_revision, repair_edits: repairEdits, playtest_calls: playtestCalls,
    desktop_at_pause: desktop[0].id, desktop_after_resume: reports[0].id, mobile_after_resume: reports[1].id,
    token_limit: resumed.token_budget.limit, tokens_at_pause: paused.token_budget.used, tokens_after_resume: resumed.token_budget.used,
  }
  await browser.close(); browser = undefined
  mark('Production repair writes once, resumes after a Core restart from the UI, and reuses desktop evidence for mobile and QA')
  const response = await fetch(base + route + '/publication/download', { method: 'POST', headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' }, body: JSON.stringify({ scope: 'full', expected_revision: repairedDelivery.current_revision, public_content_confirmed: true }) })
  assert.ok(response.ok, await response.clone().text())
  const zip = path.join(output, 'site.zip'), extracted = path.join(output, 'export')
  await writeFile(zip, Buffer.from(await response.arrayBuffer()))
  await command(python, ['-c', 'import sys,zipfile; zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])', zip, extracted])
  const release = JSON.parse(await readFile(path.join(extracted, 'release.json'), 'utf8'))
  assert.equal(release.delivery.state, 'passed'); assert.equal(release.delivery.checked_revision, repairedDelivery.current_revision)
  assert.ok(!JSON.stringify(release).includes(resumed.acceptance.goal), 'Export must omit private acceptance goal')
  await stop(backend)
  const staticPort = await freePort(), staticBase = `http://127.0.0.1:${staticPort}`
  staticServer = spawn(python, ['-m', 'http.server', String(staticPort), '--bind', '127.0.0.1', '--directory', path.join(extracted, 'site')], { windowsHide: true, stdio: 'ignore' })
  for (let i = 0; i < 80; i++) { try { if ((await fetch(staticBase)).ok) break } catch {} await sleep(100) }
  browser = await openBrowser({ executable, profile: path.join(output, 'independent-browser') })
  await browser.send('Page.navigate', { url: staticBase + '/play/index.html' })
  await browser.waitFor('typeof window.__ruojingInspect === "function"')
  for (const action of ['start', 'right', 'right', 'down', 'down']) await browser.click('[data-action=' + action + ']')
  assert.equal(await browser.evaluate('window.__ruojingInspect().phase'), 'won')
  await browser.click('[data-action=restart]')
  assert.deepEqual(await browser.evaluate('window.__ruojingInspect()'), { phase: 'playing', x: 0, y: 0, moves: 0 })
  assert.deepEqual(browser.errors, [])
  await browser.screenshot(path.join(output, 'independent-export.png')); screenshots.push('independent-export.png')
  mark('Exported ZIP retains honest scope/revision and plays independently after the creator backend stops')
} catch (error) {
  failure = error.stack || String(error)
  if (browser) await browser.screenshot(path.join(output, 'failure.png')).catch(() => {})
} finally {
  await browser?.close().catch(() => {})
  await stop(backend); await stop(staticServer)
  await writeFile(path.join(output, 'server.log'), logs)
  await writeFile(path.join(output, 'delivery-report.json'), JSON.stringify({ passed: !failure, checks, screenshots, instances, recovery, error: failure ?? null,
    limits: ['The fixture model injects a read timeout after desktop playtesting and controls vision responses.', 'Real Chromium desktop/mobile-emulation input; no physical phone or Tauri WebView measurement.', 'Response loss is deliberately simulated by discarding completed API responses before restart.'] }, null, 2))
  console.log('OUTPUT: ' + output)
  if (failure) { console.error(failure); process.exitCode = 1 }
}
