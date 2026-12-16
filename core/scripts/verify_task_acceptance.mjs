// Isolated production-UI acceptance with synthetic records. No model requests.
import assert from 'node:assert/strict'
import { spawn, spawnSync } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import { mkdir, writeFile } from 'node:fs/promises'
import net from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const args = Object.fromEntries(process.argv.slice(2).reduce((out, value, i, values) => {
  if (value.startsWith('--')) out.push([value.slice(2), values[i + 1]])
  return out
}, []))
if (!args.browser || !args.output) throw Error('--browser and a new --output directory are required')
const output = path.resolve(args.output)
await mkdir(output, { recursive: false })
const core = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const token = randomBytes(32).toString('hex')
const port = await new Promise((resolve, reject) => {
  const server = net.createServer(); server.on('error', reject)
  server.listen(0, '127.0.0.1', () => { const port = server.address().port; server.close(() => resolve(port)) })
})
const base = `http://127.0.0.1:${port}`
const child = spawn(process.env.PYTHON ?? 'python', ['-B', '-m', 'uvicorn', 'ruojing.app:app', '--host', '127.0.0.1', '--port', String(port)], {
  cwd: core, windowsHide: true, stdio: 'ignore', env: { ...process.env, PYTHONUTF8: '1',
    RUOJING_HOME: path.join(output, 'app-data'), RUOJING_AUTH_TOKEN: token, RUOJING_WEB_DIST: path.join(core, '../web/dist') },
})
let browser
const request = async (method, route, body) => {
  const response = await fetch(base + route, { method, headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body) })
  assert.ok(response.ok, `${method} ${route}: ${response.status}`)
  return response.json()
}
try {
  for (let i = 0; i < 100; i++) {
    try { if ((await fetch(base + '/api/health')).ok) break } catch {}
    if (child.exitCode !== null) throw Error('Backend failed to start')
    await sleep(100)
  }
  const project = await request('POST', '/api/projects', { name: '攻击体验迭代 · 验收夹具', engine: 'web', dimension: '2d' })
  const criteria = [
    { id: 'build', description: '工程校验和启动正常', method: 'engine_validate', procedure: '执行当前工程校验并检查结果。', required: true, regression: false },
    { id: 'attack', description: '攻击命中后目标生命值下降', method: 'playtest', procedure: '桌面与手机触发攻击，观察真实生命值变化。', required: true, regression: false },
    { id: 'restart', description: '保留原有重开功能', method: 'playtest', procedure: '结算后重开，确认分数、角色与敌人回到初始状态。', required: true, regression: true },
    { id: 'feel', description: '攻击反馈是否有力量感', method: 'human_review', procedure: '由设计师试玩并评审动画、镜头、音效与命中反馈。', required: false, regression: false },
  ]
  const acceptance = { goal: '在现有玩法基础上增强攻击反馈，保留移动与重开行为。', scope: 'increment', criteria,
    web_coverage: { devices: ['desktop', 'mobile'], areas: ['controls', 'progress', 'restart'] } }
  const rows = criteria.map(c => ({ ...c, status: c.required ? 'passed' : 'unverified', evidence: [], revision: 'ui-fixture',
    detail: c.required ? '受控界面夹具：检查记录已关联。' : '需要人工评审，Agent 未代替设计师确认。' }))
  const stamp = new Date().toISOString()
  const run = { id: 'run_acceptance_ui', project_id: project.id, prompt: '让攻击更有力量感，同时保留现有移动和重开。', mode: 'team', role: null,
    status: 'completed', created_at: stamp, finished_at: stamp, quality: 'high', usage: { prompt_tokens: 0, completion_tokens: 0 },
    plan_summary: '复用现有游戏，完成攻击反馈修改，并按原步骤回归。', summary: '界面验收夹具：自动检查通过，主观体验待人工评审。',
    error: '', final_qa_id: 'qa', acceptance, acceptance_history: [{ contract: { ...acceptance, goal: '原始需求：增强攻击反馈。' }, steering_revision: 1 }],
    tasks: [{ id: 'qa', role: 'qa', title: '本轮验收', instructions: '', depends_on: [], status: 'completed', result: '逐项检查完成',
      error: '', artifacts: [], started_at: stamp, finished_at: stamp, qa: { passed: true, summary: '已保留人工评审边界', issues: [], acceptance_results: rows } }], events: [] }
  // The chat reads paginated summaries from the run index. Save both the record and its index entry.
  const saveRun = () => {
    const saved = spawnSync(process.env.PYTHON ?? 'python', ['-B', '-X', 'utf8', '-c', `
import json, sys
from pathlib import Path
from ruojing.storage import Storage
Storage(Path(sys.argv[1])).save_run(json.load(sys.stdin))
`, path.join(output, 'app-data')], { cwd: core, input: JSON.stringify(run), windowsHide: true, encoding: 'utf8' })
    assert.equal(saved.status, 0, saved.stderr || saved.error?.message)
  }
  saveRun()
  browser = await openBrowser({ executable: args.browser, profile: path.join(output, 'chrome') })
  await browser.send('Page.addScriptToEvaluateOnNewDocument', { source: `if (window === top && location.origin === ${JSON.stringify(base)}) {
    sessionStorage.setItem('ruojing.session:' + location.origin, ${JSON.stringify(token)});
    localStorage.setItem('ruojing.view', 'project'); localStorage.setItem('ruojing.lastProject', ${JSON.stringify(project.id)});
    localStorage.setItem('ruojing.tab', 'team');
  }` })
  await browser.send('Page.navigate', { url: base })
  await browser.waitFor(`!!document.querySelector('.acceptance-details')`)
  await browser.click('.chat-records > summary')
  await browser.waitFor(`document.querySelector('.acceptance-details')?.innerText.includes('3 / 3')`)
  await browser.waitFor(`document.querySelector('.acceptance-details')?.innerText.includes('未验证')`)
  await browser.evaluate(`document.querySelector('.acceptance-details').scrollIntoView({block:'start'})`)
  await browser.screenshot(path.join(output, 'acceptance-desktop.png'))
  await browser.click('.acceptance-history > summary')
  await browser.waitFor(`document.querySelector('.acceptance-history').open`)
  assert.ok(await browser.evaluate(`document.querySelector('.acceptance-history').innerText.includes('原始需求')`))
  await browser.click('.acceptance-history > summary')
  await browser.send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await browser.send('Emulation.setTouchEmulationEnabled', { enabled: true, maxTouchPoints: 1 })
  await browser.evaluate(`document.querySelector('.acceptance-details').scrollIntoView({block:'start'})`)
  assert.ok(await browser.evaluate(`document.documentElement.scrollWidth <= innerWidth + 1`))
  assert.ok(await browser.evaluate(`[...document.querySelectorAll('.acceptance-details, .acceptance-details li')].every(el => el.scrollWidth <= el.clientWidth + 1)`))
  await browser.screenshot(path.join(output, 'acceptance-mobile.png'))
  run.acceptance = { ...acceptance, scope: 'asset', web_coverage: null }
  saveRun()
  await browser.reload()
  await browser.waitFor('!!document.querySelector(".chat-records")')
  await browser.click('.chat-records > summary', true)
  await browser.click('.chat-details-toggle', true)
  await browser.waitFor(`document.querySelector('.acceptance-details')?.innerText.includes('资产制作')`)
  await browser.waitFor(`document.querySelector('.production-summary')?.innerText.includes('本轮制作完成')`)
  assert.ok(await browser.evaluate(`!document.querySelector('.production-summary').innerText.includes('试玩发布')`))
  await browser.waitFor(`document.querySelector('.inspector-bottom')?.innerText.includes('打开工程')`)
  assert.deepEqual(browser.errors, [])
  await writeFile(path.join(output, 'report.json'), JSON.stringify({ passed: true, fixture: 'synthetic UI records; no model calls',
    checks: ['desktop renders per-criterion results', 'optional human review remains unverified', 'previous contract visible', '390px mobile without horizontal overflow', 'asset completion points to deliverables without claiming game playtest completion', 'no browser runtime exceptions'] }, null, 2))
} catch (error) {
  if (browser) await browser.screenshot(path.join(output, 'failure.png')).catch(() => {})
  throw error
} finally {
  await browser?.close()
  child.kill()
}
