// Production frontend and authenticated Core with isolated, seeded historical records.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { createHash } from 'node:crypto'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', 'model-delivery-' + Date.now())
await mkdir(output, { recursive: true })
const port = await new Promise(resolve => {
  const server = createServer()
  server.listen(0, '127.0.0.1', () => { const port = server.address().port; server.close(() => resolve(port)) })
})
const base = 'http://127.0.0.1:' + port, token = 'model-delivery-fixture-only-0123456789abcdef'
const env = { ...process.env, RUOJING_AUTH_TOKEN: token, RUOJING_CREATOR_ORIGINS: base,
  RUOJING_WEB_DIST: path.join(root, 'web/dist'), PYTHONIOENCODING: 'utf-8' }
delete env.RUOJING_CREATOR_HOSTS
const core = spawn(process.env.RUOJING_PYTHON || 'python', ['-B', 'scripts/serve_model_delivery_acceptance.py',
  '--output', path.join(output, 'data'), '--port', String(port)],
  { cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
let log = '', browser
core.stdout.on('data', value => { log += value }); core.stderr.on('data', value => { log += value })
const checks = []
const mark = value => { checks.push(value); console.log('PASS: ' + value) }
const digest = async file => createHash('sha256').update(await readFile(file)).digest('hex')
try {
  let ready = false
  for (let i = 0; i < 100; i++) {
    try { ready = (await fetch(base + '/api/health')).ok } catch {}
    if (ready) break
    if (core.exitCode !== null) throw Error(log)
    await sleep(150)
  }
  assert.ok(ready, log)
  const manifest = JSON.parse(await readFile(path.join(output, 'data/manifest.json'), 'utf8'))
  const original = await Promise.all(manifest.immutable_paths.map(digest))
  const replayUrl = '/api/runs/' + manifest.run_id + '/replay'
  assert.equal((await fetch(base + replayUrl)).status, 401)
  const headers = { Authorization: 'Bearer ' + token }
  const report = await fetch(base + manifest.report_url, { headers }).then(r => { assert.equal(r.status, 200); return r.json() })
  assert.equal(report.schema, 2)
  assert.equal(report.external_assets, 1)
  assert.equal(report.checks.external_assets.status, 'failed')
  assert.equal(report.checks.inspect.status, 'not_run')
  mark('report URL serves measured dependencies and explicit not-run checks; replay requires authentication')
  browser = await openBrowser({ executable: process.argv[2] || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    profile: path.join(output, 'edge'), width: 1440, height: 1080 })
  const { send, evaluate, waitFor, click: nativeClick } = browser
  const click = async (selector, touch = false) => {
    const expression = '(() => { const el=document.querySelector(' + JSON.stringify(selector) + ');'
      + 'const key=' + JSON.stringify(selector) + '; const prev=window.deliveryClickReady;'
      + 'if(!el||!prev||prev.key!==key||prev.el!==el){window.deliveryClickReady={key,el,at:performance.now()};return false;}'
      + 'return performance.now()-prev.at>350;})()'
    await waitFor(expression, 'stable control: ' + selector)
    await nativeClick(selector, touch)
  }
  await send('Page.addScriptToEvaluateOnNewDocument', { source: [
    "sessionStorage.setItem('ruojing.session:'+location.origin," + JSON.stringify(token) + ");",
    "localStorage.setItem('ruojing.view','project');localStorage.setItem('ruojing.tab','team');",
    "localStorage.setItem('ruojing.lastProject'," + JSON.stringify(manifest.project_id) + ");",
    "window.failReplay=false;const originalFetch=window.fetch.bind(window);",
    "window.fetch=async(input,init={})=>{",
    "const url=typeof input==='string'?input:input.url;const method=init.method||input.method||'GET';",
    "if(!['GET','HEAD'].includes(method)){const a=JSON.parse(sessionStorage.getItem('replayMutationLog')||'[]');a.push({url,method});sessionStorage.setItem('replayMutationLog',JSON.stringify(a));}",
    "if(window.failReplay&&url.endsWith('/replay')) return new Response(JSON.stringify({detail:'受控日志读取失败'}),{status:503,headers:{'Content-Type':'application/json'}});",
    "return originalFetch(input,init);};",
  ].join('\n') })
  await send('Page.navigate', { url: base })
  await waitFor('document.querySelectorAll(".run-log-chip").length === 2', 'task log entries appear')
  await evaluate("sessionStorage.setItem('replayMutationLog','[]')")
  await click('.task-card .run-log-chip')
  await waitFor('!!document.querySelector(".replay-dialog[open]") && document.querySelector(".replay-position")?.textContent.includes("0 / 11")')
  assert.equal(await evaluate('document.querySelectorAll(".replay-dialog .feed-message").length'), 0)
  assert.equal(await evaluate('[...document.querySelectorAll(".task-card.selected")].filter(el=>!el.closest(".replay-dialog")).length'), 0)
  assert.match(await evaluate('document.querySelector(".replay-source").textContent'), /run_delivery_fixture/)
  mark('task-card entry opens the correct run at its recorded start without future messages')
  await click('.replay-controls .text-button')
  await waitFor('document.querySelectorAll(".replay-dialog .task-card").length === 2')
  assert.match(await evaluate('document.querySelector(".replay-dialog").textContent'), /历史对话：先构建宝箱主体/)
  await click('.replay-dialog .feed-tool summary')
  assert.match(await evaluate('document.querySelector(".replay-dialog .feed-tool[open]").textContent'), /历史工具输出：384px/)
  await browser.screenshot(path.join(output, 'replay-desktop.png'))
  mark('full saved conversation and tool arguments/output are visible at the end of replay')
  await click('.replay-dialog .task-card')
  await waitFor('document.querySelector(".replay-dialog .filter-chip")?.textContent.includes("创建宝箱模型")')
  assert.equal(await evaluate('document.querySelector(".replay-dialog .activity-content").textContent.includes("检查记录：")'), false)
  await click('.replay-dialog [aria-label="清除筛选"]')
  await click('.replay-dialog [aria-label="回到开头"]')
  await waitFor('document.querySelector(".replay-position").textContent.includes("0 / 11")')
  await click('.replay-dialog [aria-label="下一事件"]')
  await waitFor('document.querySelector(".replay-position").textContent.includes("1 / 11")')
  mark('task filtering and backward/forward seeking reproduce recorded state')
  await evaluate('window.failReplay=true')
  await click('.replay-source button')
  await waitFor('document.querySelector(".replay-dialog [role=alert]")?.textContent.includes("受控日志读取失败")')
  await evaluate('window.failReplay=false')
  await click('.replay-source button')
  await waitFor('!document.querySelector(".replay-dialog [role=alert]") && !document.querySelector(".replay-source button").disabled && document.querySelector(".replay-position").textContent.includes("0 / 11")')
  mark('failed log reads show an actionable message and retry succeeds')
  await click('.replay-dialog [aria-label="关闭回放"]')
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await click('.task-card .run-log-chip', true)
  await waitFor('!!document.querySelector(".replay-dialog[open]") && document.querySelector(".replay-position")?.textContent.includes("0 / 11")')
  await click('.replay-controls .text-button', true)
  await waitFor('document.querySelectorAll(".replay-dialog .task-card").length === 2')
  assert.equal(await evaluate('document.documentElement.scrollWidth <= window.innerWidth'), true)
  assert.equal(await evaluate('document.querySelector(".replay-shell").scrollWidth <= document.querySelector(".replay-shell").clientWidth + 1'), true)
  await browser.screenshot(path.join(output, 'replay-mobile.png'))
  await click('.replay-dialog [aria-label="关闭回放"]', true)
  await send('Page.reload')
  await waitFor('document.querySelectorAll(".run-log-chip").length === 2')
  await click('.task-card .run-log-chip', true)
  await waitFor('!!document.querySelector(".replay-dialog[open]") && document.querySelector(".replay-position")?.textContent.includes("0 / 11")')
  mark('390px touch entry and reload work without horizontal page or dialog overflow')
  const requests = await evaluate("JSON.parse(sessionStorage.getItem('replayMutationLog'))")
  const mutations = requests.filter(item => item.method !== 'POST' || item.url !== '/api/access/url')
  assert.deepEqual(mutations, []) // Resource tickets authorize reads; they do not execute a task or modify project data.
  assert.deepEqual(await Promise.all(manifest.immutable_paths.map(digest)), original)
  assert.deepEqual(browser.errors, [])
  assert.deepEqual(browser.consoleErrors, [])
  mark('replay only requests read-resource tickets, changes no artifacts/logs, and raises no browser errors')
  await writeFile(path.join(output, 'result.json'), JSON.stringify({ checks, errors: browser.errors,
    consoleErrors: browser.consoleErrors, resource_ticket_requests: requests.length,
    fixture: 'seeded history; no model calls', report_schema: report.schema }, null, 2))
  console.log('OUTPUT: ' + output)
} catch (error) {
  if (browser) await browser.screenshot(path.join(output, 'failure.png')).catch(() => {})
  throw error
} finally {
  await browser?.close()
  core.kill()
  await writeFile(path.join(output, 'server.log'), log)
}
