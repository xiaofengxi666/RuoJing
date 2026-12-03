// Actual production UI and Core, disposable data, no external model calls.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', 'workspace-browser-' + Date.now())
await mkdir(output, { recursive: true })
const port = await new Promise(resolve => {
  const server = createServer()
  server.listen(0, '127.0.0.1', () => { const port = server.address().port; server.close(() => resolve(port)) })
})
const base = `http://127.0.0.1:${port}`
const token = 'workspace-acceptance-fixture-credential-0123456789'
const env = { ...process.env, RUOJING_HOME: path.join(output, 'profile'), RUOJING_AUTH_TOKEN: token, RUOJING_CREATOR_ORIGINS: base,
  RUOJING_CORE_URL: base, RUOJING_WEB_DIST: process.env.RUOJING_WEB_DIST || path.join(root, 'web/dist'), PYTHONIOENCODING: 'utf-8' }
delete env.RUOJING_CREATOR_HOSTS
const child = spawn(process.env.RUOJING_PYTHON || 'python', ['-B', 'scripts/serve_workspace_acceptance.py',
  '--output', path.join(output, 'data'), '--port', String(port)], { cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
let log = '', browser
child.stdout.on('data', chunk => { log += chunk.toString() })
child.stderr.on('data', chunk => { log += chunk.toString() })
const checks = []
const mark = text => { checks.push(text); console.log('PASS: ' + text) }
const json = async url => {
  const response = await fetch(base + url, { headers: { Authorization: `Bearer ${token}` } })
  assert.ok(response.ok, await response.clone().text())
  return response.json()
}
try {
  for (let i = 0; i < 100; i++) {
    try { if ((await fetch(base + '/api/health')).ok) break } catch {}
    if (child.exitCode !== null) throw Error(log)
    await sleep(100)
  }
  const { project_id: pid, other_project_id: other } = JSON.parse(await readFile(path.join(output, 'data/manifest.json'), 'utf8'))
  browser = await openBrowser({ executable: process.argv[2] || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe', profile: path.join(output, 'edge') })
  const { evaluate, waitFor, click, send } = browser
  const workspaceFits = async () => {
    assert.ok(await evaluate(`document.documentElement.scrollWidth <= innerWidth + 1`))
    assert.ok(await evaluate(`[...document.querySelectorAll('.workspace-settings, .workspace-card')].every(el => el.getBoundingClientRect().right <= innerWidth + 1)`), '工作空间卡片不能超出手机视口')
    assert.ok(await evaluate(`document.querySelector('.workspace-policies').scrollWidth <= document.querySelector('.workspace-policies').clientWidth + 1`), '资料边界不能在内部横向裁切')
  }
  await send('Page.addScriptToEvaluateOnNewDocument', { source: `sessionStorage.setItem('ruojing.session:'+location.origin,${JSON.stringify(token)});localStorage.setItem('ruojing.lastProject',${JSON.stringify(pid)});localStorage.setItem('ruojing.view','project');localStorage.setItem('ruojing.tab','context')` })
  await send('Page.navigate', { url: base })
  await waitFor(`!!document.querySelector('.workspace-policies')`)
  // 先等夹具中的启动任务执行完并落地汇报，避免后台刷新与后续界面操作交错。
  await waitFor(`!!document.querySelector('.workspace-reports article')`)
  assert.equal(await evaluate(`[...document.querySelectorAll('.workspace-policies input')].some(e=>e.checked)`), false)
  assert.equal(await evaluate(`document.querySelector('.workspace-settings').innerText.includes('森林专属规范')`), false)
  mark('新项目共享默认关闭，其他项目技能不出现在界面')
  const towerPreset = 'input[aria-label="塔防技能组合"]'
  assert.equal(await evaluate(`document.querySelector('${towerPreset}').checked`), false)
  await click(towerPreset)
  await waitFor(`document.querySelector('${towerPreset}')?.checked && !document.querySelector('${towerPreset}').disabled`)
  await send('Page.reload', {})
  await waitFor(`document.querySelector('${towerPreset}')?.checked`)
  const waveSkillEnabled = items => items.find(skill => skill.id === 'craft-tower-defense-waves')?.enabled
  assert.equal(waveSkillEnabled(await json(`/api/skills?project_id=${pid}`)), true)
  assert.equal(waveSkillEnabled(await json(`/api/skills?project_id=${other}`)), false)
  assert.equal(waveSkillEnabled(await json('/api/skills')), false)
  await click(towerPreset)
  await waitFor(`!document.querySelector('${towerPreset}').checked && !document.querySelector('${towerPreset}').disabled`)
  assert.equal(waveSkillEnabled(await json(`/api/skills?project_id=${pid}`)), false)
  mark('塔防组合在本项目启停并跨刷新保留，技能广场和另一项目独立')
  const button = async (text, scope = 'document') => {
    // 等待按钮可用：保存后 busy 状态可能比列表内容晚一拍解除。
    await waitFor(`[...(${scope}).querySelectorAll('button')].some(b=>b.textContent.trim()===${JSON.stringify(text)}&&!b.disabled)`)
    await evaluate(`(() => {document.querySelector('[data-workspace-click]')?.removeAttribute('data-workspace-click');const el=[...${scope}.querySelectorAll('button')].find(b=>b.textContent.trim()===${JSON.stringify(text)});if(!el)throw Error('Missing button: '+${JSON.stringify(text)});el.dataset.workspaceClick='1';})()`)
    await click('[data-workspace-click]')
  }
  const fill = async (selector, value) => {
    await evaluate(`document.querySelector(${JSON.stringify(selector)}).focus();document.querySelector(${JSON.stringify(selector)}).select()`)
    await send('Input.insertText', { text: value })
  }
  const doctor = 'document.querySelector(\'[aria-label="任务环境检查"]\')'
  await button('检查环境', doctor)
  await waitFor(`${doctor}?.innerText.includes('试玩浏览器')`)
  await button('模型设置', doctor)
  await waitFor(`!!document.querySelector('.preferences-nav') && document.body.innerText.includes('模型能力表')`)
  await send('Page.navigate', { url: base })
  await waitFor(`!!document.querySelector('.workspace-policies')`)
  mark('项目环境检查列出试玩依赖，可从检查结果进入模型设置')
  await click('.workspace-policies label:nth-child(2) input')
  await waitFor(`document.querySelector('.workspace-policies label:nth-child(2) input').checked`)
  assert.equal((await json(`/api/projects/${pid}/workspace`)).policy.shared_memory, true)
  await button('新建专属技能')
  const form = 'form[aria-label="专属技能编辑"]'
  await fill(form + ' label:nth-child(1) input', '蓝色关卡验收')
  await fill(form + ' label:nth-child(2) input', '回归检查与项目交付')
  await fill(form + ' textarea', '确认本项目配色为蓝色，保留键盘操作并记录实际验收结果。')
  await button('保存手工技能')
  await waitFor(`!document.querySelector('form[aria-label="专属技能编辑"]') && document.querySelector('.workspace-items').innerText.includes('蓝色关卡验收')`)
  assert.equal((await json(`/api/projects/${other}/workspace`)).skills.some(s => s.name === '蓝色关卡验收'), false)
  mark('共享设置与专属技能保存成功，跨项目没有串用')
  await button('安排任务')
  await fill('form[aria-label="安排常驻任务"] label:nth-child(1) input', '每日配色验收')
  await fill('form[aria-label="安排常驻任务"] textarea', '检查配色文件，确认现有交互约定仍然保留。')
  await button('保存并启用')
  await waitFor(`!document.querySelector('form[aria-label="安排常驻任务"]') && document.body.innerText.includes('每日配色验收')`)
  await button('暂停', `[...document.querySelectorAll('.workspace-items article')].find(a=>a.innerText.includes('每日配色验收'))`)
  await waitFor(`[...document.querySelectorAll('.workspace-items article')].find(a=>a.innerText.includes('每日配色验收')).innerText.includes('已暂停')`)
  assert.equal((await json(`/api/projects/${pid}/schedules`)).find(j => j.name === '每日配色验收').enabled, false)
  mark('定时任务创建、暂停与持久状态一致')
  await evaluate(`document.querySelector('.workspace-settings').scrollIntoView({block:'start'})`)
  await browser.screenshot(path.join(output, 'workspace-desktop.png'))
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await send('Emulation.setTouchEmulationEnabled', { enabled: true })
  await sleep(200)
  await workspaceFits()
  await browser.screenshot(path.join(output, 'workspace-mobile.png'))
  mark('桌面与 390px 手机布局无页面横向溢出')
  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false })
  await send('Emulation.setTouchEmulationEnabled', { enabled: false })
  await sleep(200)  // 视口恢复后再点击，避免按旧布局命中。
  await button('查看与修订白盒记忆 →')
  await waitFor(`!!document.querySelector('.project-memories')`)
  await click('.project-memories > summary')
  await waitFor(`!!document.querySelector('.project-memory')`)
  await button('修订内容', `document.querySelector('.project-memory')`)
  await fill('.memory-editor textarea', '本项目使用青色配色，并保留键盘操作。')
  await button('保存修订')
  await waitFor(`!document.querySelector('.memory-editor') && document.querySelector('.project-memory strong').textContent.includes('修订 2')`)
  await click('.project-memory details > summary')
  await button('恢复修订 1')
  await waitFor(`document.querySelector('.project-memory strong').textContent.includes('修订 3')`)
  const memories = (await json(`/api/projects/${pid}/memories`)).items
  const manual = memories.find(m => m.source === 'user')
  assert.ok(manual.text.includes('蓝色'))
  assert.equal(manual.history.length, 2)
  await browser.screenshot(path.join(output, 'workspace-memory.png'))
  mark('白盒记忆修订与回滚形成新版本，原始内容可追溯')
  await button('立即整理')
  await waitFor(`document.body.innerText.includes('已合并 1 条重复记忆')`)
  let items = (await json(`/api/projects/${pid}/memories`)).items
  assert.equal(items.filter(m => m.state === 'merged').length, 1)
  assert.equal(items.find(m => m.source === 'user').state, 'active')
  await waitFor(`[...document.querySelectorAll('.project-memory strong')].some(e=>e.textContent.includes('已合并'))`)
  await click('.memory-dream details > summary')
  await browser.screenshot(path.join(output, 'workspace-dream.png'))
  await button('回滚这次整理')
  await waitFor(`document.body.innerText.includes('已回滚这次整理，恢复 1 条记忆')`)
  items = (await json(`/api/projects/${pid}/memories`)).items
  assert.ok(items.every(m => m.state === 'active'))
  assert.ok((await json(`/api/projects/${pid}/memories/dreams`)).batches[0].undone_at)
  mark('Dream 合并重复记忆、保留手动记忆，并可一键回滚')
  await send('Page.navigate', { url: base })
  await waitFor(`!!document.querySelector('.workspace-reports article')`)
  await button('查看汇报', `document.querySelector('.workspace-reports')`)
  await waitFor(`document.querySelector('.workspace-report')?.textContent.includes('# 常驻任务汇报：启动验收')`)
  const reports = await json(`/api/projects/${pid}/reports`)
  assert.equal(reports.items[0].status, 'completed')
  assert.ok((await json(`/api/projects/${pid}/reports/${reports.items[0].name}`)).content.includes('## 模型用量'))
  await evaluate(`document.querySelector('.workspace-reports').scrollIntoView({block:'start'})`)
  await browser.screenshot(path.join(output, 'workspace-report.png'))
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await sleep(200)
  await workspaceFits()
  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false })
  mark('常驻任务结束后落地 Markdown 汇报，界面可查看，手机布局无溢出')
  await sleep(200)
  const projectDistills = usage => usage.extra.filter(entry => entry.purpose === 'skill_distill' && entry.run_id === reports.items[0].run_id)
  const previousDistills = projectDistills(await json(`/api/projects/${pid}/usage`)).length
  await button('提炼技能草稿')
  await waitFor(`document.querySelector('form[aria-label="专属技能编辑"] input')?.value === '配色回归验收'`)
  assert.equal((await json(`/api/projects/${pid}/workspace`)).skills.some(s => s.name === '配色回归验收'), false)
  await button('保存候选')
  await waitFor(`document.querySelector('[aria-label="技能候选与评测"]')?.innerText.includes('配色回归验收')`)
  const candidates = await json(`/api/projects/${pid}/workspace/skill-candidates`)
  const distilled = candidates.find(item => item.skill.name === '配色回归验收')
  assert.equal(distilled.status, 'draft')
  assert.equal(distilled.skill.source_run_id, reports.items[0].run_id)
  assert.equal((await json(`/api/projects/${pid}/workspace`)).skills.some(s => s.name === '配色回归验收'), false)
  mark('技能草稿保存为待评测候选，记录来源运行，发布前不进入项目技能')
  const usage = await json(`/api/projects/${pid}/usage`)
  assert.ok(usage.run_count >= 1 && usage.totals.calls > 0)
  assert.ok(usage.totals.cache_covered_prompt_tokens > 0 && usage.totals.cache_covered_prompt_tokens < usage.totals.prompt_tokens)
  assert.equal(usage.totals.cached_tokens, 0)
  const distills = projectDistills(usage)
  assert.equal(distills.length, previousDistills + 1)
  assert.equal(distills[0].status, 'completed')
  await waitFor(`document.querySelector('[aria-label="用量与成本"]')?.innerText.includes('运行之外的调用 · ${usage.extra.length} 次')`)
  await click('.workspace-usage-run > summary')
  await waitFor(`!!document.querySelector('.workspace-usage-run[open] table')`)
  await waitFor(`document.querySelector('[aria-label="用量与成本"]').innerText.includes('0%（覆盖') && document.querySelector('[aria-label="用量与成本"]').innerText.includes('网络尝试')`)
  await evaluate(`document.querySelector('[aria-label="用量与成本"]').scrollIntoView({block:'start'})`)
  await browser.screenshot(path.join(output, 'workspace-usage.png'))
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await sleep(200)
  await workspaceFits()
  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false })
  mark('用量按运行、任务与模型分项展示，技能提炼计入本项目，手机布局无溢出')
  const card = `[...document.querySelectorAll('[aria-label="技能候选与评测"] article')].find(a=>a.innerText.includes('配色回归验收'))`
  await button('开始真实 A/B', card)
  await waitFor(`${card}?.innerText.includes('继续本轮')`)
  const reportUrl = `/api/projects/${pid}/workspace/skill-candidates/${distilled.id}/report`
  const interrupted = await json(reportUrl)
  assert.equal(interrupted.status, 'interrupted')
  assert.equal(interrupted.records.length, 1)
  await button('继续本轮', card)
  await waitFor(`${card}?.innerText.includes('评测结束')`)
  const resumed = await json(reportUrl)
  assert.equal(resumed.id, interrupted.id)
  assert.equal(resumed.resumes, 1)
  assert.equal(resumed.records.length, 10)
  assert.deepEqual(resumed.records[0], interrupted.records[0])
  assert.equal(resumed.gate.eligible, false)
  assert.ok(await evaluate(`[...${card}.querySelectorAll('button')].find(b=>b.textContent.includes('确认发布')).disabled`))
  mark('中断后从候选卡继续同一轮，保留已完成题组，受控结果禁止发布')
  assert.deepEqual(browser.errors, [])
  if (process.env.RUOJING_MCP_PYTHON) {
    const result = await new Promise((resolve, reject) => {
      const probe = spawn(process.env.RUOJING_MCP_PYTHON, ['scripts/verify_workspace_transports.py', pid], { cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
      let text = '', error = ''
      probe.stdout.on('data', chunk => { text += chunk.toString() })
      probe.stderr.on('data', chunk => { error += chunk.toString() })
      probe.on('error', reject)
      probe.on('exit', code => code === 0 ? resolve(JSON.parse(text)) : reject(Error(error)))
    })
    await writeFile(path.join(output, 'transports.json'), JSON.stringify(result, null, 2))
    mark('CLI、MCP stdio 与 IM 桥接共用执行链，重试不重复创建运行')
  }
  await writeFile(path.join(output, 'result.json'), JSON.stringify({ checks, errors: browser.errors, output }, null, 2))
  console.log(output)
} catch (error) {
  if (browser) await browser.screenshot(path.join(output, 'failure.png')).catch(() => {})
  throw error
} finally {
  await browser?.close()
  child.kill()
  await writeFile(path.join(output, 'core.log'), log)
}
