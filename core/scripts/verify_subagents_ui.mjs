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
  await send('Page.navigate', { url: base })
  await waitFor(`!!document.querySelector('.app-shell')`)
  const reload = async () => {
    await evaluate(`document.documentElement.dataset.beforeSubagentReload='yes'`)
    await send('Page.reload')
    await waitFor(`!document.documentElement.dataset.beforeSubagentReload && !!document.querySelector('.app-shell')`)
  }
  await evaluate(`localStorage.setItem('ruojing.view','settings');localStorage.setItem('ruojing.settingsTab','agent')`)
  await reload()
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
  await evaluate(`localStorage.setItem('ruojing.view','project');localStorage.setItem('ruojing.tab','team');localStorage.setItem('ruojing.lastProject',${JSON.stringify(pid)})`)
  await reload()
  await waitFor(`!!document.querySelector('.task-card .task-toggle') && document.body.innerText.includes('1 个子代理')`)
  await evaluate(`(async () => { document.querySelector('.task-card .task-toggle').scrollIntoView({block:'center',behavior:'instant'}); await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))) })()`)
  await waitFor(`(() => { const button=document.querySelector('.task-card .task-toggle'); const rect=button.getBoundingClientRect(); return rect.width>0 && rect.height>0 && button.contains(document.elementFromPoint(rect.x+rect.width/2,rect.y+rect.height/2)) })()`, 'task toggle is visible and receives pointer input after layout')
  await click('.task-card .task-toggle')
  await waitFor(`!!document.querySelector('[aria-label="子代理任务"]')`)
  await click('[aria-label="子代理任务"] summary')
  await waitFor(`document.querySelector('[aria-label="子代理任务"]').innerText.includes('scoreIncrement 为 7')`)
  assert.ok(await evaluate(`document.body.innerText.includes('· 子代理')`))
  await browser.screenshot(path.join(output, 'task-desktop.png'))
  mark('persisted parent task shows child result, usage and attributed activity')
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
