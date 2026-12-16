// Production UI smoke check using explicitly labelled, isolated synthetic reports.
// No model calls, real review findings or benchmark outcomes are generated here.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdir, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', 'peer-review-ui-' + Date.now())
await mkdir(output, { recursive: true })
const port = await new Promise(resolve => {
  const server = createServer()
  server.listen(0, '127.0.0.1', () => { const value = server.address().port; server.close(() => resolve(value)) })
})
const base = `http://127.0.0.1:${port}`, token = 'peer-review-synthetic-ui-fixture'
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
async function seed(pid) {
  const source = `
import os, sys
from pathlib import Path
from ruojing.events import now
from ruojing.storage import Storage
s = Storage(Path(os.environ['RUOJING_HOME']))
stamp = now()
def task(identity, title, report):
    return dict(id=identity, role='architect', title=title, status='completed',
        instructions='仅用于隔离界面验收的合成报告，并非真实模型评审。', result='', artifacts=[],
        depends_on=[], changes=[], error='', peer_review_report=report)
reports = [
    task('synthetic_issue', '合成互评 · 待修复', dict(passed=False, summary='合成测试：输入模块需要修复。',
        focus='模块接口和状态转换', files={'src/input.js':'synthetic-revision'},
        issues=[dict(severity='blocker', path='src/input.js', line=12, detail='合成问题：重开后仍保留上一局步数。')],
        limitations=['合成记录未进行真实浏览器试玩。'])),
    task('synthetic_pass', '合成互评 · 通过', dict(passed=True, summary='合成测试：复核通过。',
        focus='模块接口', files={'src/input.js':'synthetic-revision'}, issues=[], limitations=[])),
    task('synthetic_na', '合成互评 · 无源码', dict(not_applicable=True, reason='no_matching_source_files')),
]
s.save_run(dict(id='run_synthetic_peer_review_ui', project_id=sys.argv[1], status='failed',
    prompt='隔离合成界面验收，不代表实际评审或生成质量。', mode='team', created_at=stamp,
    finished_at=stamp, events=[], error='', tasks=reports, usage={}, summary='合成记录，仅测试任务卡展示。'))
`
  const child = spawn(python, ['-B', '-c', source, pid],
    { cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore', 'ignore', 'pipe'] })
  let error = ''
  child.stderr.on('data', value => { error += value })
  const code = await new Promise((resolve, reject) => { child.on('error', reject); child.on('exit', resolve) })
  assert.equal(code, 0, error)
}
try {
  for (let attempt = 0; attempt < 100; attempt++) {
    try { if ((await fetch(base + '/api/health')).ok) break } catch { /* starting */ }
    if (core.exitCode !== null) throw Error(log)
    await sleep(100)
  }
  const project = await call('POST', '/api/projects', { name: '专家互评 · 合成界面验收', engine: 'web', dimension: '2d' })
  await seed(project.id)
  browser = await openBrowser({ executable: process.argv[2] || process.env.RUOJING_BROWSER || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    profile: path.join(output, 'browser') })
  const { send, evaluate, waitFor } = browser
  const clickReady = async selector => {
    for (let attempt = 0; attempt < 3; attempt++) {
      await waitFor(`!!document.querySelector(${JSON.stringify(selector)})`, 'task control ready')
      try { await browser.click(selector); return } catch (error) {
        // Initial project/run synchronization can remount the task board.
        if (!String(error).includes('Missing control') || attempt === 2) throw error
      }
    }
  }
  await send('Page.addScriptToEvaluateOnNewDocument', { source: `
    sessionStorage.setItem('ruojing.session:'+location.origin,${JSON.stringify(token)});
    localStorage.setItem('ruojing.view','project');localStorage.setItem('ruojing.tab','team');
    localStorage.setItem('ruojing.lastProject',${JSON.stringify(project.id)});` })
  await send('Page.navigate', { url: base })
  const panel = '[aria-label="专家交叉复核报告"]'
  await waitFor(`document.querySelectorAll('.task-card').length === 3`, 'synthetic task cards loaded')
  await clickReady('.chat-records > summary')
  const labels = await evaluate(`Array.from(document.querySelectorAll('.task-card')).map(el=>el.innerText)`)
  assert.match(labels[0], /互评待修复/)
  assert.match(labels[1], /互评通过/)
  assert.match(labels[2], /无匹配复核产出/)
  assert.equal(await evaluate(`document.querySelectorAll('${panel}').length`), 0)
  mark('真实界面分别显示待修复、通过与无匹配产出；报告默认收起')
  await clickReady('.task-card:nth-child(1) .task-toggle')
  await waitFor(`!!document.querySelector('${panel}')`)
  const detail = await evaluate(`document.querySelector('${panel}').innerText`)
  for (const text of ['模块接口和状态转换', '[阻断] src/input.js:12', '合成问题', '已核对源码', '互评不能替代实际运行与试玩', '未验证：合成记录']) assert.ok(detail.includes(text), text)
  mark('展开报告展示关注点、严重程度、文件行号、已读源码和未验证项')
  await browser.screenshot(path.join(output, 'peer-review-desktop.png'))
  await clickReady('.task-card:nth-child(1) .task-toggle')
  assert.equal(await evaluate(`document.querySelectorAll('${panel}').length`), 0)
  await clickReady('.task-card:nth-child(3) .task-toggle')
  assert.match(await evaluate(`document.querySelector('${panel}').innerText`), /没有匹配的源码产出，未开展评审/)
  mark('收起可隐藏报告；无源码时明确说明未开展评审')
  await browser.reload()
  await waitFor(`document.querySelectorAll('.task-card').length === 3`)
  await clickReady('.chat-records > summary')
  await clickReady('.task-card:nth-child(1) .task-toggle')
  await waitFor(`document.querySelector('${panel}')?.textContent.includes('合成问题')`)
  mark('重新加载后，已保存报告仍可展开读取')
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: false })
  await evaluate(`document.querySelector('${panel}').scrollIntoView({block:'center'})`)
  await browser.screenshot(path.join(output, 'peer-review-mobile.png'))
  assert.ok(await evaluate(`(() => { const r=document.querySelector('${panel}').getBoundingClientRect(); return r.width>0 && r.left>=0 && r.right<=innerWidth+1; })()`))
  mark('390 像素视口内报告面板可见且未超出横向边界')
  assert.deepEqual(browser.errors, [])
  assert.deepEqual(browser.consoleErrors, [])
  await writeFile(path.join(output, 'report.json'), JSON.stringify({ kind: 'isolated-synthetic-ui-acceptance', passed: true,
    checks, model_evaluations_started: 0, limitation: '仅验证真实界面展示；合成报告不构成实际互评或模型质量证据。' }, null, 2))
  console.log(output)
} finally {
  await browser?.close()
  core.kill()
  await writeFile(path.join(output, 'core.log'), log)
}
