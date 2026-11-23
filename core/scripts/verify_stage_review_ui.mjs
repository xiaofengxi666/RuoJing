// Run against the built web UI with isolated projects, the real approval journal and a scripted expert.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', 'stage-review-' + Date.now())
const data = path.join(output, 'data')
await mkdir(output, { recursive: true })
const port = await new Promise((resolve, reject) => {
  const socket = createServer()
  socket.on('error', reject)
  socket.listen(0, '127.0.0.1', () => {
    const port = socket.address().port
    socket.close(() => resolve(port))
  })
})
const base = 'http://127.0.0.1:' + port
const token = randomBytes(32).toString('hex')
const env = { ...process.env, RUOJING_HOME: data, RUOJING_AUTH_TOKEN: token, RUOJING_CREATOR_ORIGINS: base,
  RUOJING_WEB_DIST: path.join(root, 'web/dist'), PYTHONIOENCODING: 'utf-8', PYTHONDONTWRITEBYTECODE: '1' }
delete env.RUOJING_CREATOR_HOSTS
const server = spawn(process.env.RUOJING_PYTHON || 'python', ['-B', 'scripts/serve_runtime_acceptance.py',
  '--stage-review', '--output', data, '--port', String(port)],
  { cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
let browser, serverLog = '', spawnError
server.on('error', error => { spawnError = error })
server.stdout.on('data', chunk => { serverLog += chunk })
server.stderr.on('data', chunk => { serverLog += chunk })

async function api(route, method = 'GET', body) {
  const response = await fetch(base + route, { method, headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body) })
  assert.ok(response.ok, method + ' ' + route + ': ' + await response.clone().text())
  return response.json()
}
const checks = []
function pass(label) { checks.push(label); console.log('PASS ' + label) }
async function openProject(id, ready = '.stage-review[aria-labelledby$="-hero"]') {
  await browser.evaluate(`localStorage.setItem('ruojing.view', 'project'); localStorage.setItem('ruojing.tab', 'team');
    localStorage.setItem('ruojing.lastProject', ${JSON.stringify(id)})`)
  await browser.send('Page.reload')
  await browser.waitFor(`!!document.querySelector(${JSON.stringify(ready)})`)
}
const card = '.stage-review'
const approve = card + ' .stage-review-actions .primary'
async function waitForPreviews() {
  await browser.waitFor(`['assets/hero.png', '星灵 · 夜景配色'].every(name => {
    const img = document.querySelector('.stage-review img[alt="' + name + '"]')
    return img?.complete && img.naturalWidth > 0 && img.closest('a')?.href
  })`, 'project and asset image previews loaded')
}
const runPath = fixture => '/api/runs/' + fixture.run_id
const stylePath = fixture => '/api/projects/' + fixture.project_id + '/file?path=style.md'
const scene = run => run.tasks.find(task => task.id === 'scene')
try {
  const deadline = Date.now() + 30000
  for (;;) {
    if (spawnError) throw spawnError
    if (server.exitCode !== null || Date.now() > deadline) throw Error('Fixture did not start. ' + serverLog)
    try { await api('/api/health'); break } catch { await sleep(150) }
  }
  const { stage_review: review, stage_reject: rejection, stage_mixed: mixed, stage_mcp: mcp } = JSON.parse(await readFile(path.join(data, 'manifest.json'), 'utf8'))
  browser = await openBrowser({ executable: process.env.RUOJING_BROWSER || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    profile: path.join(output, 'browser'), width: 1440, height: 1000 })
  const { send, evaluate, waitFor, click } = browser
  await send('Page.addScriptToEvaluateOnNewDocument', { source: `if (location.origin === ${JSON.stringify(base)}) {
    sessionStorage.setItem('ruojing.session:' + location.origin, ${JSON.stringify(token)})
  }` })
  await send('Page.navigate', { url: base })
  await waitFor(`location.origin === ${JSON.stringify(base)} && document.readyState === 'complete'`)
  await verifyViewport(mcp)
  await openProject(review.project_id)
  const originalRun = await api(runPath(review))
  assert.equal(originalRun.status, 'interrupted')
  assert.equal(scene(originalRun).status, 'pending')
  const pending = originalRun.pending_calls[0]
  const spec = JSON.parse(pending.arguments)
  await waitFor("document.querySelector('.stage-review-next')?.innerText.includes('游戏策划「场景制作」')")
  await waitFor(`document.querySelector('.stage-review-result')?.innerText === ${JSON.stringify(spec.result)}`)
  await waitFor("document.querySelector('.stage-review-context')?.innerText.includes('角色造型设计 v2')")
  await waitFor("document.querySelector('.stage-review')?.innerText.includes('character-art/references/palette.md')")
  await waitForPreviews()
  await evaluate("document.querySelector('.stage-review').scrollIntoView({block:'center'})")
  await browser.screenshot(path.join(output, 'stage-review.png'))
  await click('.stage-review-files > summary')
  await waitFor("document.querySelector('.stage-review-files')?.innerText.includes('style.md')")
  await click('.stage-review-files .task-diff-panel > button')
  await waitFor("document.querySelector('.stage-review-files .task-diff-panel')?.innerText.includes('最终改动')")
  const styleDiff = await evaluate(`Array.from(document.querySelectorAll('.stage-review-files .task-diff-panel details'))
    .findIndex(el => el.querySelector('summary')?.innerText.includes('style.md'))`)
  assert.ok(styleDiff >= 0)
  await click(`.stage-review-files .task-diff-panel details:nth-of-type(${styleDiff + 1}) > summary`)
  await waitFor("document.querySelector('.stage-review-files .task-diff-panel details[open] pre')?.innerText.includes('+主角使用浅色轮廓')")
  await click('.stage-review-files > summary')
  pass('工程与资产库的角色图、逐行差异、技能版本和已读资料、依赖任务与负责人均在卡片可见')

  const style = await api(stylePath(review))
  await api(stylePath(review), 'PUT', { content: style.content + '\n调整配色。', expected_revision: style.revision })
  await click(approve)
  await waitFor("document.querySelector('.stage-review.changed')?.innerText.includes('重新')")
  const changed = await api(runPath(review))
  assert.equal(changed.status, 'interrupted')
  assert.equal(scene(changed).status, 'pending')
  assert.notEqual(changed.pending_calls[0].key, pending.key)
  const newRevision = JSON.parse(changed.pending_calls[0].arguments).revision
  assert.notEqual(newRevision, spec.revision)
  assert.ok(await evaluate(`document.querySelector('.stage-review').innerText.includes(${JSON.stringify(newRevision.slice(0, 12))})`))
  await waitForPreviews()
  await waitFor(`document.querySelector(${JSON.stringify(approve)})?.disabled === false`)
  await evaluate("document.querySelector('.stage-review').scrollIntoView({block:'center'})")
  await browser.screenshot(path.join(output, 'stage-review-updated.png'))
  pass('修改工程后点击旧卡会显示新版本与重新确认提示，下游仍在等待')
  const feedback = '把角色披风改成深蓝色'
  await click('.stage-review-revise')
  await waitFor("document.querySelector('.stage-review-editor') && document.querySelector('.stage-review-actions .primary').disabled")
  await send('Input.insertText', { text: feedback })
  await click(approve)
  await waitFor("document.querySelector('.stage-review-kind')?.innerText === '第 1 次修改'")
  await waitFor("document.querySelector('.stage-review-result')?.innerText.includes('新版立绘')")
  assert.ok(await evaluate(`document.querySelector('.stage-review-feedback').innerText.includes(${JSON.stringify(feedback)})`))
  const revised = await api(runPath(review))
  assert.equal(revised.pending_calls.length, 1)
  assert.notEqual(revised.pending_calls[0].key, changed.pending_calls[0].key)
  assert.equal(revised.tasks.find(t => t.id === 'hero').role, 'artist')
  assert.equal(scene(revised).started_at, null)
  await waitFor("document.querySelector('img[alt=\"assets/hero-night.webp\"]')?.naturalWidth > 0")
  await browser.screenshot(path.join(output, 'stage-review-revised.png'))
  pass('填写修改意见后原画师交回新版立绘，再次送审期间下游尚未开始')
  await waitFor(`document.querySelector(${JSON.stringify(approve)})?.disabled === false`)
  await click(approve)
  await waitFor("!document.querySelector('.stage-review')")
  const completed = await waitForRun(review, 'completed')
  assert.equal(scene(completed).status, 'completed')
  pass('点击新卡确认后，下游制作完成')

  await verifyMixed(mixed)

  await openProject(rejection.project_id)
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await send('Emulation.setTouchEmulationEnabled', { enabled: true, maxTouchPoints: 1 })
  await evaluate("document.querySelector('.stage-review').scrollIntoView({block:'center'})")
  await waitForPreviews()
  assert.ok(await evaluate(`(() => { const el = document.querySelector('.stage-review'), r = el.getBoundingClientRect();
    return r.left >= 0 && r.right <= innerWidth + 1 && el.scrollWidth <= el.clientWidth + 1 })()`))
  await browser.screenshot(path.join(output, 'stage-review-mobile.png'))
  const rejectButton = '.stage-review-actions .danger-hover'
  const confirmReject = '.stage-review-actions .danger'
  const rejectStyle = await api(stylePath(rejection))
  await click(rejectButton, true)
  await waitFor("!!document.querySelector('.stage-review-warn')")
  await click('.stage-review-actions .secondary', true)
  await waitFor("!document.querySelector('.stage-review-warn')")
  assert.equal((await api(runPath(rejection))).status, 'interrupted')
  await click(rejectButton, true)
  await waitFor("!!document.querySelector('.stage-review-warn')")
  await click(confirmReject, true)
  await waitFor("!document.querySelector('.stage-review')")
  const refused = await waitForRun(rejection, 'incomplete')
  assert.equal(scene(refused).started_at, null)
  assert.deepEqual(await api(stylePath(rejection)), rejectStyle)
  pass('390 像素宽的卡片可操作，返回保留待审状态，确认拒绝结束运行且保留产物')
  assert.deepEqual(browser.errors, [])
  assert.deepEqual(browser.consoleErrors, [])
  await writeFile(path.join(output, 'result.json'), JSON.stringify({ passed: true, checks, fixture: 'isolated scripted expert' }, null, 2))
  console.log('OUTPUT ' + output)
} catch (error) {
  if (browser) {
    console.error('Tool panel:', await browser.evaluate("document.querySelector('.mcp-app-card')?.innerText"))
    console.error('Frame tree:', JSON.stringify(await browser.send('Page.getFrameTree'), (key, value) =>
      ['securityOrigin', 'url'].includes(key) && typeof value === 'string' ? value.split('?')[0] : value))
    console.error('Browser errors:', browser.errors, browser.consoleErrors)
  }
  await browser?.screenshot(path.join(output, 'failure.png')).catch(() => {})
  console.error('Evidence: ' + output)
  throw error
} finally {
  await browser?.close()
  server.kill()
  await writeFile(path.join(output, 'server.log'), serverLog)
}

async function waitForRun(fixture, status) {
  let run
  for (let attempt = 0; attempt < 100; attempt++) {
    run = await api(runPath(fixture))
    if (run.status === status) return run
    await sleep(100)
  }
  throw Error('Expected ' + status + ', got ' + run.status + ': ' + run.error)
}

async function verifyMixed(fixture) {
  await openProject(fixture.project_id)
  const { click, waitFor, evaluate } = browser
  const resultCard = '.stage-review[aria-labelledby$="-hero"]'
  const startCard = '.stage-review[aria-labelledby$="-audio"]'
  const submit = '.recovery-panel > button.primary'
  await waitFor("document.querySelectorAll('.stage-review').length === 2")
  const run = await api(runPath(fixture))
  assert.deepEqual(run.pending_calls.map(call => call.tool).sort(), ['approve_task', 'approve_task_result'])
  const startSpec = JSON.parse(run.pending_calls.find(call => call.tool === 'approve_task').arguments)
  await waitFor(`document.querySelector('${startCard} .stage-review-result')?.innerText === ${JSON.stringify(startSpec.instructions)}`)
  assert.match(await evaluate(`document.querySelector('${startCard}').innerText`), /场景音效」等待开工确认/)
  assert.match(await evaluate(`document.querySelector('${startCard} .stage-review-next').innerText`), /确认后由.+开始此阶段/)
  await waitFor(`document.querySelector('${resultCard} .danger-hover')?.innerText === '选择拒绝'
    && document.querySelector('${startCard} .stage-review-actions .primary')?.innerText === '选择批准'`)
  await click(resultCard + ' .danger-hover')
  await waitFor(`document.querySelector('${resultCard} .stage-review-actions .danger')?.innerText === '记下拒绝选择'`)
  await click(resultCard + ' .stage-review-actions .danger')
  await waitFor(`!!document.querySelector('${resultCard} .danger-hover.selected') && document.querySelector('${submit}').disabled`)
  assert.equal((await api(runPath(fixture))).status, 'interrupted')
  await click(resultCard + ' .stage-review-actions .primary')
  await waitFor(`!!document.querySelector('${resultCard} .primary.selected') && document.querySelector('${submit}').disabled`)
  await click(startCard + ' .stage-review-actions .primary')
  await waitFor(`!!document.querySelector('${startCard} .primary.selected') && !document.querySelector('${submit}').disabled`)
  const staged = await api(runPath(fixture))
  assert.equal(staged.status, 'interrupted')
  assert.deepEqual(staged.pending_calls, run.pending_calls)
  assert.equal(scene(staged).started_at, null)
  await evaluate(`document.querySelector('${submit}').scrollIntoView({block:'center'})`)
  await browser.screenshot(path.join(output, 'stage-review-batch.png'))
  await click(submit)
  const finished = await waitForRun(fixture, 'completed')
  assert.ok(finished.tasks.every(task => task.status === 'completed'))
  await waitFor("!document.querySelector('.stage-review')")
  pass('开工卡指向本阶段，两项选择可改选，统一提交后两个阶段和下游任务完成')
}

async function verifyViewport(fixture) {
  const { click, waitFor, send, evaluate } = browser
  await openProject(fixture.project_id, '.mcp-app-card header button')
  await waitForPreviews()
  await evaluate("document.querySelector('.mcp-app-card header button').scrollIntoView({block:'center', behavior:'instant'})")
  await waitFor(`(() => {const b=document.querySelector('.mcp-app-card header button'); if (!b) return false;
    const box=b.getBoundingClientRect(); return b.contains(document.elementFromPoint(box.x+box.width/2, box.y+box.height/2))})()`)
  await click('.mcp-app-card header button')
  await waitFor("document.querySelector('.mcp-app-card header button')?.getAttribute('aria-expanded') === 'true'", 'opened MCP App panel')
  await waitFor("document.querySelector('.mcp-app-card iframe')?.dataset.ready === 'true'", 'Blender MCP Apps handshake')
  assert.equal(await evaluate("document.querySelector('.mcp-app-card iframe').sandbox.value"), 'allow-scripts')
  // Chromium may place opaque frames in their own renderer. Inspect each attached frame tree.
  const { targetInfos } = await send('Target.getTargets')
  const sessions = [undefined]
  for (const target of targetInfos.filter(info => info.type === 'iframe')) {
    sessions.push((await send('Target.attachToTarget', { targetId: target.targetId, flatten: true })).sessionId)
  }
  let inner, session
  for (const candidate of sessions) {
    const { frameTree } = await send('Page.getFrameTree', {}, candidate)
    const frames = [frameTree]
    while (frames.length) {
      const node = frames.pop()
      if (node.frame.url === 'about:srcdoc') { inner = node; session = candidate; break }
      frames.push(...(node.childFrames ?? []))
    }
    if (inner) break
  }
  assert.ok(inner, 'sandboxed viewport inside the host relay')
  const { executionContextId } = await send('Page.createIsolatedWorld', { frameId: inner.frame.id, worldName: 'viewport-acceptance' }, session)
  async function inViewport(expression) {
    const value = await send('Runtime.evaluate', { contextId: executionContextId, expression, returnByValue: true }, session)
    assert.equal(value.exceptionDetails, undefined)
    return value.result.value
  }
  async function imageSource() {
    return inViewport("document.querySelector('#shot')?.naturalWidth > 0 && document.querySelector('#shot').src")
  }
  let original
  for (let attempt = 0; attempt < 50 && !original; attempt++) { original = await imageSource(); if (!original) await sleep(100) }
  assert.ok(original, 'initial Blender viewport image decoded')
  // CDP activates the actual button inside the opaque iframe. Its tool call still crosses the host approval UI.
  assert.ok(await inViewport("document.querySelector('#refresh').click(), true"))
  let captureApproved = false
  for (let attempt = 0; attempt < 5 && !captureApproved; attempt++) {
    await waitFor("!!document.querySelector('.mcp-app-approval strong')")
    const title = await evaluate("document.querySelector('.mcp-app-approval strong').innerText")
    if (title.includes('viewport_capture')) {
      assert.equal(await imageSource(), original)
      await evaluate("document.querySelector('.mcp-app-approval').scrollIntoView({block:'center', behavior:'instant'})")
      await browser.screenshot(path.join(output, 'mcp-viewport-approval.png'))
      await click('.mcp-app-approval .primary')
      captureApproved = true
    } else {
      assert.match(title, /viewport_latest/)
      await click('.mcp-app-approval .secondary')
      await waitFor("!document.querySelector('.mcp-app-approval .secondary:disabled')")
    }
  }
  assert.ok(captureApproved)
  let refreshed
  for (let attempt = 0; attempt < 80; attempt++) {
    refreshed = await imageSource()
    if (refreshed && refreshed !== original) break
    await sleep(100)
  }
  assert.ok(refreshed && refreshed !== original, 'the confirmed request delivered a second image')
  await evaluate("document.querySelector('.mcp-app-card iframe').scrollIntoView({block:'center', behavior:'instant'})")
  await browser.screenshot(path.join(output, 'mcp-viewport.png'))
  await click('.mcp-app-card header button')
  await waitFor("!document.querySelector('.mcp-app-card iframe')")
  pass('Blender 视口在隔离界面完成握手并显示首帧，确认刷新请求后收到第二帧')
}
