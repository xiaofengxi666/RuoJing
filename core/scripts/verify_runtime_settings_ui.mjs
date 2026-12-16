// Production settings UI and isolated storage; the fixture rejects every model call.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', 'runtime-settings-browser-' + Date.now())
await mkdir(output, { recursive: true })
const port = await new Promise(resolve => {
  const listener = createServer()
  listener.listen(0, '127.0.0.1', () => {
    const value = listener.address().port
    listener.close(() => resolve(value))
  })
})
const base = `http://127.0.0.1:${port}`
const token = 'runtime-settings-isolated-fixture-0123456789'
const env = { ...process.env, RUOJING_AUTH_TOKEN: token, RUOJING_CREATOR_ORIGINS: base,
  RUOJING_WEB_DIST: process.env.RUOJING_WEB_DIST || path.join(root, 'web/dist'), PYTHONIOENCODING: 'utf-8', PYTHONDONTWRITEBYTECODE: '1' }
delete env.RUOJING_CREATOR_HOSTS
const server = spawn(process.env.RUOJING_PYTHON || 'python', ['-B', 'scripts/serve_runtime_acceptance.py',
  '--output', path.join(output, 'data'), '--port', String(port)],
{ cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
let serverLog = '', browser
server.on('error', error => { serverLog += error.message })
server.stdout.on('data', chunk => { serverLog += chunk.toString() })
server.stderr.on('data', chunk => { serverLog += chunk.toString() })
const checks = []
const mark = label => { checks.push(label); console.log('PASS: ' + label) }
const json = async (url, body) => {
  const response = await fetch(base + url, { method: body ? 'POST' : 'GET', body: body ? JSON.stringify(body) : undefined,
    headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' } })
  assert.ok(response.ok, await response.clone().text())
  return response.json()
}
try {
  let ready = false
  for (let attempt = 0; attempt < 100; attempt++) {
    try { await json('/api/health'); ready = true; break } catch { await sleep(100) }
  }
  assert.ok(ready, serverLog)
  const defaults = await json('/api/settings/defaults')
  assert.equal(defaults.agent.web_game_mind, false)
  assert.equal(defaults.agent.web_player_observer, false)
  assert.equal(defaults.agent.web_game_mind_draft, false)
  assert.equal(defaults.agent.web_game_mind_handoff, true)
  assert.equal(defaults.agent.web_game_mind_motion, true)
  assert.equal(defaults.agent.web_game_mind_art_guidance, false)
  assert.equal(defaults.agent.web_game_mind_preview_guidance, true)
  assert.equal(defaults.agent.web_free_creation, true)
  assert.equal(defaults.agent.native_image_input, true)
  assert.equal(defaults.agent.auto_direct_web, false)
  assert.equal(defaults.agent.max_session_resumes, 0)
  browser = await openBrowser({ executable: process.env.RUOJING_BROWSER || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    profile: path.join(output, 'browser'), width: 1440, height: 1000 })
  const { send, evaluate, waitFor, click } = browser
  const reload = async () => {
    await evaluate(`document.documentElement.dataset.runtimeSettingsReload = 'old'`)
    await send('Page.reload')
    await waitFor(`document.readyState === 'complete' && !document.documentElement.dataset.runtimeSettingsReload && !!document.querySelector('.preferences-save')`)
  }
  const choose = async name => {
    await evaluate(`(() => {
      const item = [...document.querySelectorAll('.preferences-nav button[data-settings-tab]')]
        .find(el => el.textContent.trim() === ${JSON.stringify(name)});
      if (!item) throw Error('Missing settings category');
      item.scrollIntoView({ block: 'center' });
      item.dataset.runtimeSettingsTab = 'target';
    })()`)
    await click('[data-runtime-settings-tab="target"]')
    await waitFor(`document.querySelector('.preferences-title h2')?.textContent === ${JSON.stringify(name)}`)
    await evaluate(`document.querySelector('[data-runtime-settings-tab="target"]').removeAttribute('data-runtime-settings-tab')`)
  }
  const field = async label => {
    await evaluate(`(() => {
      const item = [...document.querySelectorAll('.pref-field')]
        .find(el => el.querySelector('span')?.textContent === ${JSON.stringify(label)})?.querySelector('input');
      if (!item) throw Error('Missing settings input');
      item.dataset.runtimeSettingsField = ${JSON.stringify(label)};
    })()`)
    return `[data-runtime-settings-field=${JSON.stringify(label)}]`
  }
  const fill = async (label, value) => {
    const selector = await field(label)
    await evaluate(`document.querySelector(${JSON.stringify(selector)}).focus(); document.querySelector(${JSON.stringify(selector)}).select()`)
    await send('Input.insertText', { text: String(value) })
    await waitFor(`document.querySelector(${JSON.stringify(selector)}).value === ${JSON.stringify(String(value))}`)
  }
  const value = async label => evaluate(`document.querySelector(${JSON.stringify(await field(label))}).value`)
  const toggle = async label => {
    const expr = `[...document.querySelectorAll('.pref-toggle')].find(el => el.querySelector('strong')?.textContent === ${JSON.stringify(label)})?.querySelector('input')`
    await waitFor(`!!(${expr})`)
    await evaluate(`(${expr}).dataset.runtimeSwitch = ${JSON.stringify(label)}`)
    return `[data-runtime-switch=${JSON.stringify(label)}]`
  }
  const openAdvanced = async () => {
    await waitFor("!!document.querySelector('.settings-advanced')")
    if (!await evaluate("document.querySelector('.settings-advanced').open")) await click('.settings-advanced summary')
  }
  const directLabel = '自动安排的 Web 需求直接制作'
  const discoveryLabel = '按需加载低频工具'
  const mcpLabel = '按需加载 MCP 工具参数'
  const qualityLabel = '压缩时保留成品检查问题'
  const synopsisLabel = '长工具输出结构摘要'
  const historyLabel = '任务历史检索与工作便签'
  const goalLabel = '单智能体独立目标验收'
  const runtimeExperiments = { web_game_mind: 'GameMind 快速制作（实验）',
    web_player_observer: '玩家视角预测（实验）',
    inspect_run_status: '按需查询运行状态', memory_hybrid: '项目记忆混合排序', memory_shadow: '项目记忆影子评测' }
  const directedNotesLabel = '定向团队笔记投递'
  const escalateLabel = '原会话原地切换更强模型'
  const stagingLabel = '整次运行暂存副本原子发布'
  const resumes = '步数用完后原会话续跑次数（0 改为重新规划）'
  const retries = '限流与过载等待重试次数'
  const ceiling = '截断后最大输出 Tokens（0 关闭）'
  const save = async () => {
    await waitFor(`!document.querySelector('.preferences-save button.primary').disabled`)
    await click('.preferences-save button.primary')
    await waitFor(`document.querySelector('.preferences-save [role="status"]')?.textContent.includes('设置已保存并生效')`)
  }
  const snapshot = async (name, width, height, dark = false) => {
    await send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: width < 600 })
    await evaluate(`document.documentElement.dataset.theme = ${JSON.stringify(dark ? 'dark' : 'light')};
      [...document.querySelectorAll('.preferences-group h3')].find(el => el.textContent === '对照实验开关').scrollIntoView({block:'start'})`)
    assert.equal(await evaluate('document.documentElement.scrollWidth <= innerWidth'), true)
    const bounds = await evaluate(`[...document.querySelectorAll('.preferences-group')]
      .find(el => el.querySelector('h3').textContent === '对照实验开关').getBoundingClientRect().toJSON()`)
    assert.ok(bounds.left >= 0 && bounds.right <= width, JSON.stringify(bounds))
    await browser.screenshot(path.join(output, name + '.png'))
  }

  await send('Page.navigate', { url: base })
  await waitFor(`document.readyState === 'complete'`)
  await evaluate(`sessionStorage.setItem(${JSON.stringify('ruojing.session:' + base)}, ${JSON.stringify(token)});
    history.replaceState(history.state, '', '#/settings/agent')`)
  await reload()
  if (await evaluate(`!!document.querySelector('[aria-label="收起星灵"]')`)) await click('[aria-label="收起星灵"]')
  assert.deepEqual(await evaluate(`[...document.querySelectorAll('.preferences-content h3')].map(el => el.textContent)`),
    ['Web 游戏试玩与打磨', '执行范围', '对照实验开关', '长任务与恢复', '并发控制', '生成服务商并发', 'Claude Code CLI', 'DeepSeek Harness', 'JiuwenSwarm ACP', '动态子代理'])
  assert.equal(await evaluate("document.querySelector('.settings-advanced').open"), false)
  const handoffLabel = '交稿文件索引'
  const motionLabel = '动作分段连拍'
  const experimentState = async label => {
    const selector = await toggle(label)
    return evaluate('(() => {const input=document.querySelector(' + JSON.stringify(selector) +
      '); return [input.disabled, input.checked]})()')
  }
  assert.deepEqual(await experimentState(handoffLabel), [true, true])
  assert.deepEqual(await experimentState(motionLabel), [true, true])
  const visionLabel = '主专家直接看图'
  const visionChecked = async () => evaluate(`document.querySelector(${JSON.stringify(await toggle(visionLabel))}).checked`)
  assert.equal(await visionChecked(), true)
  await evaluate(`document.querySelector(${JSON.stringify(await toggle(visionLabel))}).closest('.pref-toggle').scrollIntoView({block:'center'})`)
  await snapshot('auto-vision', 1440, 1000)
  await openAdvanced()
  assert.equal(await evaluate(`document.querySelector(${JSON.stringify(await toggle(directLabel))}).checked`), false)
  assert.equal(await evaluate(`document.querySelector(${JSON.stringify(await toggle(discoveryLabel))}).checked`), false)
  assert.equal(await evaluate(`document.querySelector(${JSON.stringify(await toggle(mcpLabel))}).checked`), false)
  assert.equal(await evaluate(`document.querySelector(${JSON.stringify(await toggle(qualityLabel))}).checked`), true)
  assert.equal(await evaluate(`document.querySelector(${JSON.stringify(await toggle(synopsisLabel))}).checked`), true)
  assert.equal(await evaluate(`document.querySelector(${JSON.stringify(await toggle(historyLabel))}).checked`), false)
  assert.equal(await evaluate(`document.querySelector(${JSON.stringify(await toggle(goalLabel))}).checked`), false)
  for (const label of Object.values(runtimeExperiments)) {
    assert.equal(await evaluate(`document.querySelector(${JSON.stringify(await toggle(label))}).checked`), false)
  }
  assert.equal(await evaluate(`document.querySelector(${JSON.stringify(await toggle(directedNotesLabel))}).checked`), false)
  assert.equal(await evaluate(`document.querySelector(${JSON.stringify(await toggle(escalateLabel))}).checked`), false)
  assert.equal(await evaluate(`document.querySelector(${JSON.stringify(await toggle(stagingLabel))}).checked`), false)
  assert.equal(await value(resumes), '0')
  assert.equal(await value(retries), String(defaults.llm.max_rate_limit_retries))
  await snapshot('settings-desktop', 1440, 1000)
  await snapshot('settings-mobile', 390, 844)
  await snapshot('settings-mobile-dark', 390, 844, true)
  await snapshot('settings-desktop-dark', 1440, 1000, true)
  await evaluate(`document.documentElement.dataset.theme = 'light'`)
  mark('five settings groups, disabled experiment defaults, desktop and 390px light/dark layouts')

  await click(await toggle(directLabel))
  await click(await toggle(discoveryLabel))
  await click(await toggle(mcpLabel))
  await click(await toggle(qualityLabel))
  await click(await toggle(synopsisLabel))
  await click(await toggle(historyLabel))
  await click(await toggle(goalLabel))
  await click(await toggle(visionLabel))
  assert.equal(await visionChecked(), false)
  const freeSelector = await toggle('自由创作')
  const freeChecked = () => evaluate(`document.querySelector(${JSON.stringify(freeSelector)}).checked`)
  assert.equal(await freeChecked(), true)
  await click(freeSelector)
  assert.equal(await freeChecked(), false)
  await click(freeSelector)
  for (const label of Object.values(runtimeExperiments)) await click(await toggle(label))
  const draftSelector = await toggle('GameMind 自主起稿（实验）')
  const draftState = () => evaluate(`(() => {
    const field = document.querySelector(${JSON.stringify(draftSelector)})
    return [field.disabled, field.checked]
  })()`)
  const artLabel = 'GameMind 开工美术建议'
  const artSelector = await toggle(artLabel)
  const previewLabel = 'GameMind 首玩后美术建议'
  const previewSelector = await toggle(previewLabel)
  const previewState = () => evaluate(`(() => {
    const field = document.querySelector(${JSON.stringify(previewSelector)})
    return [field.disabled, field.checked]
  })()`)
  const artDisabled = () => evaluate(`document.querySelector(${JSON.stringify(artSelector)}).disabled`)
  const artChecked = () => evaluate(`document.querySelector(${JSON.stringify(artSelector)}).checked`)
  assert.equal(await artDisabled(), false)
  assert.equal(await artChecked(), false)
  assert.deepEqual(await previewState(), [false, true])
  await click(previewSelector)
  assert.equal(await artChecked(), false)
  await click(artSelector)
  assert.deepEqual(await previewState(), [false, false])
  assert.deepEqual(await draftState(), [false, false])
  assert.deepEqual(await experimentState(handoffLabel), [true, true])
  assert.deepEqual(await experimentState(motionLabel), [false, true])
  await click(draftSelector)
  assert.deepEqual(await experimentState(handoffLabel), [false, true])
  await click(await toggle(handoffLabel))
  await click(await toggle(motionLabel))
  assert.equal(await artDisabled(), true)
  assert.deepEqual(await previewState(), [true, false])
  await click(draftSelector)
  assert.equal(await artDisabled(), false)
  assert.deepEqual(await previewState(), [false, false])
  const freeDisabled = () => evaluate(`document.querySelector(${JSON.stringify(freeSelector)}).disabled`)
  assert.equal(await freeDisabled(), true)
  await click(await toggle(runtimeExperiments.web_game_mind))
  assert.equal(await freeDisabled(), false)
  assert.deepEqual(await draftState(), [true, false])
  assert.equal(await artDisabled(), true)
  assert.deepEqual(await previewState(), [true, false])
  assert.equal(await evaluate(`document.querySelector(${JSON.stringify(freeSelector)}).checked`), true)
  await click(await toggle(runtimeExperiments.web_game_mind))
  await click(draftSelector)
  await click(await toggle(directedNotesLabel))
  await click(await toggle(escalateLabel))
  await click(await toggle(stagingLabel))
  await fill(resumes, 2)
  await fill('整次运行 Token 总预算（0 关闭）', 1500000)
  await fill(retries, 0)
  await choose('大语言模型')
  await fill(ceiling, 65536)
  await save()
  const saved = await json('/api/settings')
  assert.equal(saved.agent.web_game_mind_draft, true)
  assert.equal(saved.agent.web_game_mind_handoff, false)
  assert.equal(saved.agent.web_game_mind_motion, false)
  assert.equal(saved.agent.web_game_mind_art_guidance, true)
  assert.equal(saved.agent.web_game_mind_preview_guidance, false)
  assert.equal(saved.agent.auto_direct_web, true)
  assert.equal(saved.agent.on_demand_tools, true)
  assert.equal(saved.agent.deferred_mcp_tools, true)
  assert.equal(saved.agent.quality_report_preview, false)
  assert.equal(saved.agent.tool_output_synopsis, false)
  assert.equal(saved.agent.task_continuity, true)
  assert.equal(saved.agent.agent_goal_loop, true)
  assert.equal(saved.agent.web_free_creation, true)
  assert.equal(saved.agent.native_image_input, false)
  for (const key of Object.keys(runtimeExperiments)) assert.equal(saved.agent[key], true)
  assert.equal(saved.agent.directed_team_notes, true)
  assert.equal(saved.agent.session_resume_escalate_model, true)
  assert.equal(saved.agent.staged_run_workspace, true)
  assert.equal(saved.agent.max_session_resumes, 2)
  assert.equal(saved.agent.max_run_tokens, 1500000)
  assert.equal(saved.llm.max_rate_limit_retries, 0)
  assert.equal(saved.llm.truncation_max_tokens, 65536)
  assert.equal(saved.llm.max_tokens, defaults.llm.max_tokens)
  await reload()
  assert.equal(await value(ceiling), '65536')
  await choose('Agent 运行')
  assert.deepEqual(await experimentState(handoffLabel), [false, false])
  assert.deepEqual(await experimentState(motionLabel), [false, false])
  mark('handoff and motion controls honor prerequisites and persist independent opt-outs')
  assert.equal(await visionChecked(), false)
  mark('automatic image selection is enabled by default and manual opt-out survives reload')
  await openAdvanced()
  assert.equal(await value(resumes), '2')
  assert.equal(await evaluate(`document.querySelector(${JSON.stringify(await toggle(previewLabel))}).checked`), false)
  assert.equal(await value(retries), '0')
  assert.equal(await evaluate(`document.querySelector(${JSON.stringify(await toggle(directLabel))}).checked`), true)
  assert.equal(await evaluate(`document.querySelector(${JSON.stringify(await toggle(discoveryLabel))}).checked`), true)
  assert.equal(await evaluate(`document.querySelector(${JSON.stringify(await toggle(mcpLabel))}).checked`), true)
  assert.equal(await evaluate(`document.querySelector(${JSON.stringify(await toggle(synopsisLabel))}).checked`), false)
  assert.equal(await evaluate(`document.querySelector(${JSON.stringify(await toggle(historyLabel))}).checked`), true)
  assert.equal(await evaluate(`document.querySelector(${JSON.stringify(await toggle(goalLabel))}).checked`), true)
  for (const label of Object.values(runtimeExperiments)) {
    assert.equal(await evaluate(`document.querySelector(${JSON.stringify(await toggle(label))}).checked`), true)
  }
  assert.equal(await evaluate(`document.querySelector(${JSON.stringify(await toggle('自由创作'))}).checked`), true)
  assert.equal(await freeDisabled(), true)
  assert.equal(await evaluate(`document.querySelector(${JSON.stringify(await toggle(artLabel))}).checked`), true)
  assert.equal(await evaluate(`document.querySelector(${JSON.stringify(await toggle(directedNotesLabel))}).checked`), true)
  assert.equal(await evaluate(`document.querySelector(${JSON.stringify(await toggle(escalateLabel))}).checked`), true)
  assert.equal(await evaluate(`document.querySelector(${JSON.stringify(await toggle(stagingLabel))}).checked`), true)
  mark('on-demand tools are off by default and survive saving and reopening the Agent form')
  mark('cross-category edits persist together and survive reload, including zero rate-limit retries')

  await choose('备份与迁移')
  await evaluate(`(() => {
    const original = URL.createObjectURL.bind(URL);
    URL.createObjectURL = blob => { window.runtimeSettingsBackup = blob.text(); return original(blob); };
  })()`)
  await click('.settings-transfer-row button')
  const backup = JSON.parse(await evaluate('window.runtimeSettingsBackup'))
  await writeFile(path.join(output, 'settings-backup.json'), JSON.stringify(backup, null, 2))
  mark('the production backup export includes the edited settings')

  await choose('Agent 运行')
  await openAdvanced()
  await click('.settings-reset')
  await waitFor(`document.querySelector('.preferences-save [role="status"]')?.textContent.includes('有未保存的修改')`)
  assert.equal((await json('/api/settings')).agent.max_session_resumes, 2)
  assert.equal(await value(resumes), '0')
  await save()
  const reset = await json('/api/settings')
  assert.deepEqual(reset.agent, defaults.agent)
  assert.deepEqual(reset.concurrency, defaults.concurrency)
  assert.equal(reset.llm.max_rate_limit_retries, defaults.llm.max_rate_limit_retries)
  assert.equal(reset.llm.truncation_max_tokens, 65536)
  await choose('大语言模型')
  await fill(ceiling, 0)
  await save()
  await reload()
  assert.equal(await value(ceiling), '0')
  await click('.settings-reset')
  await save()
  assert.equal((await json('/api/settings')).llm.truncation_max_tokens, defaults.llm.truncation_max_tokens)
  mark('page defaults require saving, reset the experiment switches, and keep unrelated fields intact; zero output escalation persists')

  await choose('备份与迁移')
  await send('DOM.enable')
  const { root: documentNode } = await send('DOM.getDocument')
  const { nodeId } = await send('DOM.querySelector', { nodeId: documentNode.nodeId, selector: '.settings-import-zone input[type="file"]' })
  await send('DOM.setFileInputFiles', { nodeId, files: [path.join(output, 'settings-backup.json')] })
  await waitFor(`!!document.querySelector('.settings-import-options')`)
  await click('.modal-footer button.primary')
  assert.equal((await json('/api/settings')).agent.max_session_resumes, 0)
  await save()
  const restored = await json('/api/settings')
  assert.equal(restored.agent.auto_direct_web, true)
  assert.equal(restored.agent.tool_output_synopsis, false)
  assert.equal(restored.agent.task_continuity, true)
  assert.equal(restored.agent.agent_goal_loop, true)
  assert.equal(restored.agent.web_game_mind_draft, true)
  assert.equal(restored.agent.web_free_creation, true)
  assert.equal(restored.agent.native_image_input, false)
  for (const key of Object.keys(runtimeExperiments)) assert.equal(restored.agent[key], true)
  assert.equal(restored.agent.deferred_mcp_tools, true)
  assert.equal(restored.agent.directed_team_notes, true)
  assert.equal(restored.agent.session_resume_escalate_model, true)
  assert.equal(restored.agent.staged_run_workspace, true)
  assert.equal(restored.agent.max_session_resumes, 2)
  assert.equal(restored.llm.max_rate_limit_retries, 0)
  assert.equal(restored.llm.truncation_max_tokens, 65536)
  mark('backup import previews changes and restores both switches and recovery limits after saving')

  await choose('大语言模型')
  const selectRole = '[aria-label="选择连接的专家"]'
  const group = `document.querySelector('${selectRole}').closest('section')`
  for (const [i, role] of ['designer', 'qa'].entries()) {
    await waitFor(`!!document.querySelector('${selectRole}')?.querySelector('option[value="${role}"]')`)
    await evaluate(`(() => { const el = document.querySelector('${selectRole}'); el.value = '${role}'; el.dispatchEvent(new Event('change', {bubbles:true})); })()`)
    await click(`${selectRole} + button`)
    await waitFor(`${group}.querySelectorAll('fieldset').length === ${i + 1}`)
    for (const [j, input] of [`http://127.0.0.1:${7710 + i}/v1`, 'test-' + role, 'fixture-only-' + role].entries()) {
      await evaluate(`${group}.querySelectorAll('fieldset')[${i}].querySelectorAll('input')[${j}].focus()`)
      await send('Input.insertText', {text: input})
    }
  }
  await save()
  await reload()
  await waitFor(`document.querySelector('${selectRole}') && ${group}.querySelectorAll('fieldset').length === 2`)
  const experts = (await json('/api/settings')).llm.expert_connections
  assert.deepEqual(experts.map(row => [row.role, row.model, row.base_url, row.api_key]), [
    ['designer', 'test-designer', 'http://127.0.0.1:7710/v1', '***'], ['qa', 'test-qa', 'http://127.0.0.1:7711/v1', '***']])
  const secrets = await evaluate(`[...${group}.querySelectorAll('input[type=password]')].map(el => [el.value, el.placeholder])`)
  assert.deepEqual(secrets, [['', '已保存密钥，输入以替换'], ['', '已保存密钥，输入以替换']])
  await evaluate(`${group}.scrollIntoView({block:'center'})`)
  await browser.screenshot(path.join(output, 'expert-connections-masked.png'))
  for (const remaining of [1, 0]) {
    await evaluate(`${group}.querySelector('fieldset > button').dataset.runtimeRemove = '1'`)
    await click('[data-runtime-remove]')
    await save()
    await reload()
    await waitFor(`document.querySelector('${selectRole}') && ${group}.querySelectorAll('fieldset').length === ${remaining}`)
    assert.deepEqual((await json('/api/settings')).llm.expert_connections.map(row => [row.role, row.api_key]),
      remaining ? [['qa', '***']] : [])
  }
  mark('two distinct expert endpoints save together, reopen masked, and can each be removed independently')

  const godot = await json('/api/projects', { name:'Godot 候选浏览器验收', engine:'godot', dimension:'2d' })
  const candidateUrl = `/api/projects/${godot.id}/workspace/skill-candidates`
  const panel = `document.querySelector('[aria-label="技能候选与评测"]')`
  await evaluate(`history.replaceState(history.state, '', ${JSON.stringify('#/projects/' + godot.id + '/context')})`)
  await send('Page.reload')
  await waitFor(`!!document.querySelector('.workspace-policies')`)
  assert.equal(await evaluate(`!!${panel}`), false)
  mark('empty Godot workspace has no candidate evaluation or estimated request count')
  await json(candidateUrl, {skill:{name:'Godot 输入方法', description:'在隔离夹具中评测移动输入', instructions:'按实际输入轴测试移动，并验证方向切换。', engines:['godot']}})
  const [{evaluation_scope: scope}] = await json(candidateUrl)
  assert.equal(scope.engine, 'godot')
  const cases = scope.development.length + scope.holdout.length
  await send('Page.reload')
  await waitFor(`${panel}?.innerText.includes('Godot 输入方法')`)
  assert.ok(await evaluate(`${panel}.innerText.includes(${JSON.stringify(scope.development.length + ' 道开发题和 ' + scope.holdout.length + ' 道留出题')})`))
  assert.ok(await evaluate(`${panel}.innerText.includes('最多 ${cases * 24} 次请求')`))
  const start = `[...${panel}.querySelectorAll('button')].find(el => el.textContent === '开始真实 A/B')`
  assert.ok(await evaluate(`!!(${start}) && !(${start}).disabled`))
  await evaluate(`${panel}.querySelector('input').focus(); ${panel}.querySelector('input').select()`)
  await send('Input.insertText', {text:'0'})
  await waitFor(`(${start}).disabled`)
  await evaluate(`${panel}.querySelector('input').select()`)
  await send('Input.insertText', {text:'2'})
  await waitFor(`!(${start}).disabled && ${panel}.innerText.includes('最多 ${cases * 48} 次请求')`)
  await evaluate(`${panel}.scrollIntoView({block:'center'})`)
  await browser.screenshot(path.join(output, 'godot-skill-candidates.png'))
  mark(`Godot candidate offers ${scope.development.length} development and ${scope.holdout.length} holdout cases, validates limits and recalculates request count`)

  assert.deepEqual(browser.errors, [])
  assert.deepEqual(browser.consoleErrors, [])
  await writeFile(path.join(output, 'result.json'), JSON.stringify({ checks, errors: browser.errors,
    consoleErrors: browser.consoleErrors, scope: 'production UI with isolated fixture storage; no live model requests' }, null, 2))
  console.log('OUTPUT: ' + output)
} catch (error) {
  if (browser) await browser.screenshot(path.join(output, 'failure.png')).catch(() => {})
  throw error
} finally {
  if (browser) await browser.close()
  server.kill()
  await writeFile(path.join(output, 'server.log'), serverLog)
}
