// Exercise the real replay controls against an isolated synthetic run larger than the old inline limits.
import assert from 'node:assert/strict'
import { spawn, execFileSync } from 'node:child_process'
import { appendFile, mkdir } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const coreRoot = path.join(root, 'core')
const output = path.join(root, '.validation', 'replay-ui-' + Date.now())
const data = path.join(output, 'data')
const token = 'isolated-replay-ui-' + crypto.randomUUID() + '-acceptance-token'
const python = process.env.RUOJING_PYTHON || path.join(root, '.venv', 'Scripts', 'python.exe')

async function freePort() {
  const server = createServer()
  await new Promise((resolve, reject) => server.once('error', reject).listen(0, '127.0.0.1', resolve))
  const port = server.address().port
  await new Promise(resolve => server.close(resolve))
  return port
}

await mkdir(data, { recursive: true })
const port = await freePort()
const base = `http://127.0.0.1:${port}`
const env = { ...process.env, RUOJING_HOME: data, RUOJING_AUTH_TOKEN: token, RUOJING_WEB_DIST: path.join(root, 'web', 'dist'),
  RUOJING_CREATOR_HOSTS: '127.0.0.1,localhost,::1', PYTHONUTF8: '1' }
delete env.RUOJING_CREATOR_ORIGINS
let core, browser, log = ''

try {
  const seed = `
import json
from ruojing.config import home
from ruojing.project_rules import freeze_task_rules
from ruojing.runtime.plan_tasks import new_task
from ruojing.services import Services

services = Services.create(home())
store = services.storage
project = store.create_project("回放分页验收", "web", "2d", "临时合成数据")
root = store.game_dir(project["id"])
(root / "addons").mkdir(parents=True)
(root / "AGENTS.md").write_text("Root policy", "utf-8")
(root / "addons/AGENTS.md").write_text("Plugin policy", "utf-8")
run_id = "run_replay_paged_acceptance"
run = {"id": run_id, "project_id": project["id"], "prompt": "大日志分页回放验证", "status": "completed",
       "mode": "team", "created_at": "2026-11-25T00:00:00+00:00", "events": [],
       "tasks": [new_task("menu", "web_engineer", "菜单", "制作插件菜单", required_artifacts=["addons/menu.js"])],
       "context": {**services.context_snapshot(project, "制作", []), "task_rules": {}},
       "summary": "", "error": "", "usage": {"prompt_tokens": 0, "completion_tokens": 0}}
freeze_task_rules(services, run, run["tasks"])
store.save_run(run)
path = store._events_log_path(project["id"], run_id)
with path.open("wb") as stream:
    for seq in range(1, 50_002):
        event = {"seq": seq, "ts": "2026-11-25T00:00:00+00:00",
                 "type": "run.status" if seq in {1, 50_001} else "log", "run_id": run_id,
                 "project_id": project["id"], "agent": None, "task_id": None,
                 "data": {"status": "queued" if seq == 1 else "completed"} if seq in {1, 50_001}
                 else {"message": "x" * 650}}
        stream.write((json.dumps(event, ensure_ascii=False) + "\\n").encode("utf-8"))
    stream.write(b'{"seq":')
size = path.stat().st_size
assert size > 32 * 1024 * 1024, size
rule = run["context"]["task_rules"]["menu"]["knowledge"][0]
print(json.dumps({"project_id": project["id"], "run_id": run_id, "bytes": size, "path": str(path),
                  "revision": rule["source_revision"]}))
services.preview.close()
`
  const fixture = JSON.parse(execFileSync(python, ['-B', '-c', seed], { cwd: coreRoot, env, encoding: 'utf8', timeout: 60000 }))
  core = spawn(python, ['-B', '-m', 'uvicorn', 'ruojing.app:app', '--host', '127.0.0.1', '--port', String(port), '--log-level', 'warning'],
    { cwd: coreRoot, env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
  core.stdout.on('data', chunk => { log += chunk.toString() })
  core.stderr.on('data', chunk => { log += chunk.toString() })

  let ready = false
  for (let attempt = 0; attempt < 120; attempt++) {
    try {
      if ((await fetch(base + '/api/health')).ok) { ready = true; break }
    } catch { /* wait for Core startup */ }
    if (core.exitCode !== null) throw Error('Core exited during startup: ' + log)
    await sleep(250)
  }
  assert.ok(ready, 'Core did not start: ' + log)

  const browserProfile = path.join(output, 'edge')
  browser = await openBrowser({ executable: process.argv[2] || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    profile: browserProfile, width: 1440, height: 1100 })
  const bootstrap = `sessionStorage.setItem(${JSON.stringify('ruojing.session:' + base)},${JSON.stringify(token)});` +
    `localStorage.setItem('ruojing.view','project');localStorage.setItem('ruojing.lastProject',${JSON.stringify(fixture.project_id)});` +
    "localStorage.setItem('ruojing.tab','team')"
  await browser.send('Page.addScriptToEvaluateOnNewDocument', { source: `if (window === top && location.origin === ${JSON.stringify(base)}) { ${bootstrap} }` })
  await browser.send('Page.navigate', { url: base })
  await browser.waitFor("!!document.querySelector('.run-card')", 'isolated synthetic run', 30000)
  await browser.click('.run-context > summary')
  await browser.waitFor(`document.querySelector('.run-context').innerText.includes('addons/AGENTS.md · ${fixture.revision.slice(0, 12)}')`, 'task rule path and revision')
  await browser.evaluate("(() => [...document.querySelectorAll('.run-card-head button')].find(button => button.textContent.includes('运行回放'))?.click())()")
  await browser.waitFor("!!document.querySelector('.replay-dialog[open] .replay-timeline')", 'open replay player')
  await browser.waitFor("document.querySelector('.replay-timeline')?.max === '50001' && document.querySelector('.replay-notice.warning')?.textContent.includes('50002')",
    '50,001 events and the damaged physical line warning', 60000)

  const currentEvent = "JSON.parse(document.querySelector('.replay-detail pre')?.textContent || '{}').seq"
  const status = "document.querySelector('.replay-overview strong')?.textContent"
  await browser.click('.replay-dialog .replay-buttons .text-button')
  await browser.waitFor(`${currentEvent} === 50001 && ${status} === '已完成'`, 'jump to final event and state', 30000)
  const slider = await browser.evaluate("(() => { const r=document.querySelector('.replay-timeline').getBoundingClientRect(); return {left:r.left,right:r.right,y:r.top+r.height/2}; })()")
  await browser.send('Input.dispatchMouseEvent', { type: 'mousePressed', x: slider.right - 3, y: slider.y,
    button: 'left', buttons: 1, clickCount: 1 })
  const middle = (slider.left + slider.right) / 2
  for (let step = 1; step <= 4; step++) {
    await browser.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: slider.right - (slider.right - middle) * step / 4,
      y: slider.y, button: 'left', buttons: 1 })
  }
  await browser.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: middle, y: slider.y,
    button: 'left', buttons: 0, clickCount: 1 })
  await browser.waitFor(`(() => { const value = Number(document.querySelector('.replay-timeline').value);
    return value > 0 && value < 50001 && ${currentEvent} === value && ${status} === '排队中'; })()`, 'state after backwards drag', 30000)
  const cursor = Number(await browser.evaluate("document.querySelector('.replay-timeline').value"))
  for (const type of ['keyDown', 'keyUp']) await browser.send('Input.dispatchKeyEvent',
    { type, key: 'ArrowRight', code: 'ArrowRight', windowsVirtualKeyCode: 39 })
  await browser.waitFor(`${currentEvent} === ${cursor + 1}`, 'keyboard step after dragging')
  const bytesRead = await browser.evaluate(`performance.getEntriesByType('resource').filter(e => new URL(e.name).pathname.endsWith('/replay/page'))
    .reduce((sum, e) => sum + Number(new URL(e.name).searchParams.get('length')), 0)`)
  assert.ok(bytesRead > 0 && bytesRead < fixture.bytes, 'seeking fetched only part of the log')

  await browser.click('.replay-dialog button[aria-label="回到开头"]')
  await browser.waitFor("document.querySelector('.replay-position')?.innerText.includes('事件 0 / 50,001')", 'rewind after dragging', 30000)
  const conflict = { seq: 1, ts: '2026-11-25T00:00:00+00:00', type: 'run.status',
    project_id: fixture.project_id, run_id: fixture.run_id, data: { status: 'failed' } }
  await appendFile(fixture.path, '\n' + JSON.stringify(conflict) + '\n')
  await browser.click('.replay-source button')
  await browser.waitFor("document.querySelector('.replay-dialog [role=alert]')?.textContent.includes('第 1、50003 行')", 'conflicting physical lines')
  assert.match(await browser.evaluate("document.querySelector('.replay-dialog [role=alert]').textContent"), /序号 1/)
  assert.deepEqual(browser.errors, [])
  console.log(JSON.stringify({ events: 50_001, bytes: fixture.bytes, bytesRead, dragged_back_to: cursor,
    damaged_line: 50002, conflicting_lines: [1, 50003], rule_revision: fixture.revision }))
} catch (error) {
  console.error(log)
  throw error
} finally {
  await browser?.close()
  core?.kill()
}
