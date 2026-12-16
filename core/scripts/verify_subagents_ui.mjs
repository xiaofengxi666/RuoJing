// Production UI with scripted models and a fresh data directory; no paid APIs.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', 'subagents-browser-' + Date.now())
await mkdir(output, { recursive: true })
const port = await new Promise(resolve => {
  const socket = createServer()
  socket.listen(0, '127.0.0.1', () => { const port = socket.address().port; socket.close(() => resolve(port)) })
})
const base = `http://127.0.0.1:${port}`
const token = 'subagent-isolated-ui-fixture-0123456789'
const env = { ...process.env, RUOJING_AUTH_TOKEN: token, RUOJING_CREATOR_ORIGINS: base,
  RUOJING_WEB_DIST: process.env.RUOJING_WEB_DIST || path.join(root, 'web/dist'), PYTHONIOENCODING: 'utf-8' }
delete env.RUOJING_CREATOR_HOSTS
const server = spawn(process.env.RUOJING_PYTHON || 'python', ['-B', 'scripts/serve_subagent_acceptance.py',
  '--output', path.join(output, 'data'), '--port', String(port)], {
  cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'],
})
let log = '', browser
server.stdout.on('data', chunk => { log += chunk.toString() })
server.stderr.on('data', chunk => { log += chunk.toString() })
const checks = []
const mark = value => { checks.push(value); console.log('PASS: ' + value) }
try {
  for (let attempt = 0; attempt < 100; attempt++) {
    try { if ((await fetch(base + '/api/health')).ok) break } catch { /* startup */ }
    if (server.exitCode !== null) throw Error(log)
    await sleep(100)
  }
  const { project_id: pid, run_id: rid } = JSON.parse(await readFile(path.join(output, 'data/manifest.json'), 'utf8'))
  browser = await openBrowser({ executable: process.argv[2], profile: path.join(output, 'edge') })
  const { send, evaluate, waitFor, click } = browser
  await send('Page.addScriptToEvaluateOnNewDocument', { source: `sessionStorage.setItem('ruojing.session:'+location.origin,${JSON.stringify(token)})` })
  await send('Page.navigate', { url: base + '/#/settings/agent' })
  await waitFor(`document.body.innerText.includes('动态子代理')`)
  await evaluate(`(() => {const field=[...document.querySelectorAll('.pref-field')].find(f=>f.textContent.includes('每个专家任务最多委派数量')); field.querySelector('input').dataset.subagentCount='yes'})()`)
  assert.equal(await evaluate(`document.querySelector('[data-subagent-count]').value`), '4')
  await evaluate(`document.querySelector('[data-subagent-count]').focus();document.querySelector('[data-subagent-count]').select()`)
  await send('Input.insertText', { text: '0' })
  await click('.preferences-save button.primary')
  await waitFor(`document.body.innerText.includes('设置已保存并生效')`)
  const settings = await fetch(base + '/api/settings', { headers: { Authorization: `Bearer ${token}` } }).then(r => r.json())
  assert.equal(settings.agent.max_subagents, 0)
  mark('subagent defaults render and disabling delegation saves through the real settings API')
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await evaluate(`[...document.querySelectorAll('h3')].find(el=>el.textContent==='动态子代理').scrollIntoView({block:'start'})`)
  assert.ok(await evaluate(`document.documentElement.scrollWidth <= window.innerWidth`))
  await browser.screenshot(path.join(output, 'settings-mobile.png'))
  mark('390px subagent settings fit without horizontal overflow')
  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false })
  await send('Page.navigate', { url: `${base}/#/projects/${pid}/team` })
  await waitFor('!!document.querySelector(".chat-records")')
  await click('.chat-records > summary')
  if (await evaluate('!!document.querySelector(".activity-toggle[aria-expanded=false]")')) await click('.activity-toggle')
  await waitFor(`!!document.querySelector('.task-card .task-toggle') && document.body.innerText.includes('1 个子代理')`)
  await evaluate(`(async () => { document.querySelector('.task-card .task-toggle').scrollIntoView({block:'center',behavior:'instant'}); await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))) })()`)
  await waitFor(`(() => { const button=document.querySelector('.task-card .task-toggle'); const rect=button.getBoundingClientRect(); return rect.width>0 && rect.height>0 && button.contains(document.elementFromPoint(rect.x+rect.width/2,rect.y+rect.height/2)) })()`, 'task toggle is visible and receives pointer input after layout')
  await click('.task-card .task-toggle')
  await waitFor(`!!document.querySelector('[aria-label="子代理任务"]')`)
  await click('[aria-label="子代理任务"] summary')
  await waitFor(`document.querySelector('[aria-label="子代理任务"]').innerText.includes('scoreIncrement 为 7')`)
  const details = await evaluate(`document.querySelector('[aria-label="子代理任务"]').innerText`)
  assert.match(details, /只读快照 · [1-9]\d* 条历史/)
  assert.match(details, /回执匹配 1\/1.*不证明结论正确/)
  mark('child details show snapshot size and distinguish tool receipts from verified conclusions')
  assert.ok(await evaluate(`document.body.innerText.includes('· 子代理')`))
  await browser.screenshot(path.join(output, 'task-desktop.png'))
  mark('persisted parent task shows child result, usage and attributed activity')
  await waitFor(`document.querySelector('.run-context')?.textContent.includes('画布目录 2 个会话')`)
  const catalog = await evaluate(`(() => {
    const section = document.querySelector('.run-context')
    section.open = true
    const group = [...section.querySelectorAll('h4')].find(item => item.textContent.startsWith('规则画布')).parentElement
    group.querySelectorAll('details').forEach(item => { item.open = true })
    group.scrollIntoView({block:'center',behavior:'instant'})
    return group.innerText
  })()`)
  assert.match(catalog, /只读子代理/)
  assert.equal(catalog.match(/任务匹配：计分逻辑/g)?.length, 2)
  assert.equal(catalog.match(/关联节点：得分栏/g)?.length, 2)
  assert.equal(catalog.match(/可能影响：计分逻辑 \/ 每次加分 → 得分栏（界面绑定）/g)?.length, 2)
  assert.equal(catalog.match(/建议复验 · 仅为设计推断，不是验收结果/g)?.length, 2)
  assert.equal(catalog.match(/得分栏：改变绑定值，核对显示同步/g)?.length, 2)
  assert.doesNotMatch(catalog, /无关商店/)
  await browser.screenshot(path.join(output, 'canvas-references.png'))
  mark('parent and child show their delivered canvas nodes once, excluding unrelated content')
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await evaluate(`document.querySelector('[aria-label="子代理任务"]').scrollIntoView({block:'center'})`)
  assert.ok(await evaluate(`document.documentElement.scrollWidth <= window.innerWidth`))
  await browser.screenshot(path.join(output, 'task-mobile.png'))
  mark('390px parent and child task details fit without horizontal overflow')
  assert.equal(browser.errors.length, 0, JSON.stringify(browser.errors))
  const run = await fetch(base + `/api/runs/${rid}`, { headers: { Authorization: `Bearer ${token}` } }).then(r => r.json())
  assert.equal(run.tasks[0].subagents[0].status, 'completed')
  await writeFile(path.join(output, 'result.json'), JSON.stringify({ checks, project_id: pid, run_id: rid,
    usage: run.usage, errors: browser.errors, console_errors: browser.consoleErrors }, null, 2))
  console.log(output)
} catch (error) {
  if (browser) {
    await writeFile(path.join(output, 'failure.txt'), await browser.evaluate('document.body.innerText'))
    await browser.screenshot(path.join(output, 'failure.png'))
  }
  throw error
} finally {
  if (browser) await browser.close()
  server.kill()
  await writeFile(path.join(output, 'server.log'), log)
}
