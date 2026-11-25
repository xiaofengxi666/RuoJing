// Opt-in production UI acceptance using explicitly synthetic, isolated run records.
// No model response, evaluation result or real project record is fabricated.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdir, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', 'failure-candidates-' + Date.now())
await mkdir(output, { recursive: true })
const port = await new Promise(resolve => {
  const server = createServer()
  server.listen(0, '127.0.0.1', () => { const value = server.address().port; server.close(() => resolve(value)) })
})
const base = `http://127.0.0.1:${port}`, token = 'failure-candidate-synthetic-ui-fixture'
const python = process.env.RUOJING_PYTHON || 'python'
const env = { ...process.env, RUOJING_HOME: path.join(output, 'data'), RUOJING_AUTH_TOKEN: token,
  RUOJING_CREATOR_ORIGINS: base, RUOJING_WEB_DIST: path.join(root, 'web/dist'), PYTHONIOENCODING: 'utf-8' }
delete env.RUOJING_CREATOR_HOSTS
const core = spawn(python, ['-B', '-m', 'uvicorn', 'ruojing.app:app', '--host', '127.0.0.1', '--port', String(port)],
  { cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
let log = '', browser
core.stdout.on('data', value => { log += value }); core.stderr.on('data', value => { log += value })
const checks = []
const mark = message => { checks.push(message); console.log('PASS: ' + message) }
async function call(method, route, body) {
  const response = await fetch(base + route, { method, headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body) })
  assert.ok(response.ok, await response.clone().text())
  return response.json()
}
async function seed(pid, suffix) {
  const source = `
import os, sys
from pathlib import Path
from ruojing.events import now
from ruojing.storage import Storage
s = Storage(Path(os.environ['RUOJING_HOME']))
stamp = now()
s.save_run(dict(id='run_synthetic_ui_' + sys.argv[2], project_id=sys.argv[1], status='failed',
    prompt='Isolated synthetic UI fixture', mode='expert', created_at=stamp, finished_at=stamp, events=[], error='',
    tasks=[dict(id='synthetic_task', role='web_engineer', title='合成界面测试任务', status='failed',
        instructions='', result='', artifacts=[], depends_on=[], termination_reason='repeated_tool_errors',
        error='合成测试证据：手机页面溢出，触控目标过小。')]))
`
  await runFixture(source, [pid, suffix])
}
async function runFixture(source, args) {
  const child = spawn(python, ['-B', '-c', source, ...args],
    { cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore', 'ignore', 'pipe'] })
  let error = ''
  child.stderr.on('data', value => { error += value })
  const code = await new Promise((resolve, reject) => { child.on('error', reject); child.on('exit', resolve) })
  assert.equal(code, 0, error)
}
async function attachControlledReport(pid, cid, filename) {
  const source = `
import json, sys
from pathlib import Path
from ruojing.benchmark_effects import delivery_effect
from ruojing.events import now
from ruojing.services import Services
from ruojing.skilldev import digest
from ruojing.storage import _write_json
pid, cid, filename = sys.argv[1:]
pilot = json.loads(Path(filename).read_text('utf-8'))
assert pilot['mode'] == 'controlled' and pilot['status'] == 'completed'
pair = next(row for row in pilot['pairs'] if row['case'] == 'fix-mobile-layout')
eid = 'eval_controlled_mobile'
report = dict(id=eid, mode='controlled', engine='web',
    baseline_hash=pair['baseline']['harness_sha'], candidate_hash=pair['candidate']['harness_sha'],
    gate=dict(eligible=False, reasons=['受控界面验收'], delivery_effect=delivery_effect([pair], 1), delivery_pairs=[pair]))
svc = Services.create()
workspace = svc.workspaces.get(pid)
item = next(item for item in workspace['skill_candidates'] if item['id'] == cid)
_write_json(svc.skilldev._root(pid, cid) / eid / 'report.json', report)
item.update(active_evaluation=eid, status='evaluated',
            gate={key: value for key, value in report['gate'].items() if key != 'delivery_pairs'})
item['evaluations'].append(dict(id=eid, checksum=digest(report), engine='web', verdict=pair['verdict'], finished_at=now()))
svc.workspaces.save(pid, workspace)
`
  await runFixture(source, [pid, cid, filename])
}
try {
  for (let attempt = 0; attempt < 100; attempt++) {
    try { if ((await fetch(base + '/api/health')).ok) break } catch { /* starting */ }
    if (core.exitCode !== null) throw Error(log)
    await sleep(100)
  }
  const project = await call('POST', '/api/projects', { name: '失败候选 · 合成界面验收', engine: 'web', dimension: '2d' })
  const other = await call('POST', '/api/projects', { name: '空白隔离项目', engine: 'web', dimension: '2d' })
  const workspace = `/api/projects/${project.id}/workspace`
  await seed(project.id, 'first')
  assert.deepEqual((await call('GET', `/api/projects/${other.id}/workspace/failure-patterns`)).patterns, [])
  browser = await openBrowser({ executable: process.argv[2] || process.env.RUOJING_BROWSER || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    profile: path.join(output, 'browser') })
  const { send, evaluate, waitFor } = browser
  await send('Page.addScriptToEvaluateOnNewDocument', { source: `
    sessionStorage.setItem('ruojing.session:'+location.origin,${JSON.stringify(token)});
    localStorage.setItem('ruojing.view','project');localStorage.setItem('ruojing.tab','context');
    localStorage.setItem('ruojing.lastProject',${JSON.stringify(project.id)});` })
  await send('Page.navigate', { url: base })
  const panel = '[aria-label="失败经验与改进候选"]', candidates = '[aria-label="技能候选与评测"]'
  await waitFor(`document.querySelector('${panel}')?.textContent.includes('1 次运行中记录 1 条观察')`, 'failure evidence loaded')
  await browser.click(`${panel} details summary`)
  assert.match(await evaluate(`document.querySelector('${panel}').innerText`), /手机页面溢出，触控目标过小/)
  mark('真实界面读取隔离合成运行、显示来源，其他项目无此记录')
  await browser.click(`${panel} article > button`)
  await waitFor(`document.querySelector('${candidates}')?.textContent.includes('待评测')`, 'inactive candidate appears')
  let items = await call('GET', workspace + '/skill-candidates')
  const original = items[0].id
  assert.equal(items.length, 1)
  assert.equal(items[0].status, 'draft')
  assert.equal(items[0].evaluations.length, 0)
  assert.equal(items[0].source_evidence.evidence[0].run_id, 'run_synthetic_ui_first')
  assert.ok(!items[0].skill.instructions.includes('合成测试证据'))
  assert.deepEqual((await call('GET', workspace)).skills, [])
  assert.match(await evaluate(`document.querySelector('${candidates}').innerText`), /最多 120 次请求/)
  mark('创建候选后展示五题 A/B 的请求上限，来源冻结且技能尚未激活')
  await waitFor(`!document.querySelector('${panel} article > button').disabled`)
  await browser.click(`${panel} article > button`)
  await waitFor(`!document.querySelector('${panel} article > button').disabled`)
  items = await call('GET', workspace + '/skill-candidates')
  assert.equal(items.length, 1); assert.equal(items[0].id, original)
  mark('重复点击返回同一个候选，不产生重复记录')
  await seed(project.id, 'second')
  await browser.click(`${panel} article > button`)
  await waitFor(`document.querySelector('${panel} [role=alert]')?.textContent.includes('证据已变化')`, 'stale evidence conflict')
  await browser.click(`${panel} .panel-toolbar button`)
  await waitFor(`document.querySelector('${panel}')?.textContent.includes('2 次运行中记录 2 条观察')`, 'refreshed evidence')
  assert.equal((await call('GET', workspace + '/skill-candidates')).length, 1)
  mark('证据变化时界面提示冲突；刷新展示新观察，旧候选来源不变')
  if (process.env.RJ_PILOT_REPORT) {
    await attachControlledReport(project.id, original, process.env.RJ_PILOT_REPORT)
    await browser.click(`${panel} .panel-toolbar button`)
    const history = `${panel} details:has(> p > button)`
    await waitFor(`document.querySelector('${history}')?.textContent.includes('eval_controlled_mobile')`, 'history survives new evidence')
    await browser.click(history + ' > summary')
    await browser.click(history + ' > p > button')
    const details = history + ' [aria-label="评测报告"]'
    await waitFor(`document.querySelector('${details}')?.textContent.includes('手机布局')`, 'archived mobile comparison')
    const stored = await call('GET', workspace + '/skill-candidates/' + original + '/report')
    const fingerprints = await evaluate(`[...document.querySelectorAll('${details} code')].map(code => code.title)`)
    assert.deepEqual(fingerprints, [stored.baseline_hash, stored.candidate_hash])
    await browser.click(details + ' > details > summary')
    const rows = await evaluate(`[...document.querySelectorAll('${details} tbody tr')].map(row => [...row.cells].map(cell => cell.innerText))`)
    assert.deepEqual(rows.map(row => row.slice(0, 5)), [['基线','否','38/40','2','120'], ['候选','否','38/40','2','120']])
    for (const row of rows) {
      assert.match(row[5], /手机触控目标尺寸/)
      assert.match(row[5], /手机页面宽度/)
    }
    assert.match(await evaluate(`document.querySelector('${details}').innerText`), /持平/)
    mark('从失败记录读取受控手机布局对照，展示原提示指纹、两项失败和两组实测用量')
    await waitFor(`document.querySelector('${candidates} article')?.innerText.includes('预算内完整交付 · 持平')`, 'candidate card delivery verdict')
    mark('候选卡片直接显示该次对照的交付结论')
  }
  await evaluate(`document.querySelector('${panel}').scrollIntoView({block:'start'})`)
  await browser.screenshot(path.join(output, 'failure-candidates.png'))
  assert.deepEqual(browser.errors, [])
  assert.deepEqual(browser.consoleErrors, [])
  await writeFile(path.join(output, 'report.json'), JSON.stringify({ kind: 'isolated-synthetic-ui-acceptance', passed: true, checks,
    model_evaluations_started: 0, limitation: '界面与候选生命周期验收，不代表真实模型效果提升。' }, null, 2))
  console.log(output)
} finally {
  await browser?.close()
  core.kill()
  await writeFile(path.join(output, 'core.log'), log)
}
