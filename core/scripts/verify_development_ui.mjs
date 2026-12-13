// Real browser and API with isolated storage and clearly labelled synthetic model results.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdir, readdir, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', 'development-ui-' + Date.now())
const data = path.join(output, 'data'), downloads = path.join(output, 'downloads')
await mkdir(data, { recursive: true }); await mkdir(downloads, { recursive: true })
await writeFile(path.join(data, 'settings.json'), JSON.stringify({ llm: { base_url: 'http://127.0.0.1:1/v1', api_key: 'isolated-synthetic-key', model: 'isolated-acceptance-model' } }))
const port = await new Promise(resolve => {
  const server = createServer(); server.listen(0, '127.0.0.1', () => { const value = server.address().port; server.close(() => resolve(value)) })
})
const base = 'http://127.0.0.1:' + port
const token = 'isolated-development-ui-token-0123456789'
const env = { ...process.env, RUOJING_HOME: data, RUOJING_AUTH_TOKEN: token, RUOJING_CREATOR_ORIGINS: base,
  RUOJING_WEB_DIST: process.env.RUOJING_WEB_DIST || path.join(root, 'web/dist'), RUOJING_DEVELOPMENT_FIXTURE: 'isolated-synthetic', PYTHONUTF8: '1' }
delete env.RUOJING_CREATOR_HOSTS
const child = spawn(process.env.RUOJING_PYTHON || 'python', ['-B', 'scripts/serve_development_acceptance.py', '--port', String(port)],
  { cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
let log = '', browser
child.stdout.on('data', chunk => { log += chunk.toString() })
child.stderr.on('data', chunk => { log += chunk.toString() })
const checks = []
const mark = label => { checks.push(label); console.log('PASS: ' + label) }
const api = async (route, method = 'GET', body) => {
  const response = await fetch(base + route, { method, headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' }, body: body === undefined ? undefined : JSON.stringify(body) })
  assert.ok(response.ok, await response.clone().text())
  return response.json()
}
try {
  let ready = false
  for (let i = 0; i < 100; i++) {
    try { if ((await fetch(base + '/api/health')).ok) { ready = true; break } } catch { /* startup */ }
    if (child.exitCode !== null) throw Error(log)
    await sleep(100)
  }
  assert.ok(ready, 'Fixture server did not start: ' + log)
  browser = await openBrowser({ executable: process.argv[2] || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe', profile: path.join(output, 'edge'), width: 1440, height: 1100 })
  const { evaluate, waitFor, click, send } = browser
  await send('Browser.setDownloadBehavior', { behavior: 'allow', downloadPath: downloads })
  const press = async (text, scope = '.development-page') => {
    const expression = "[...document.querySelectorAll(" + JSON.stringify(scope + ' button') + ")].find(b=>(b.textContent.trim()===" + JSON.stringify(text) + "||b.getAttribute('aria-label')===" + JSON.stringify(text) + ")&&!b.disabled)"
    await waitFor('!!(' + expression + ')', text)
    await evaluate("document.querySelector('[data-development-click]')?.removeAttribute('data-development-click');(" + expression + ").dataset.developmentClick='1'")
    await click('[data-development-click]')
  }
  const fill = async (selector, value) => {
    await evaluate("(() => {const input=document.querySelector(" + JSON.stringify(selector) + ");if(!input)throw Error('Missing field'); const proto=input.tagName==='TEXTAREA'?HTMLTextAreaElement.prototype:input.tagName==='SELECT'?HTMLSelectElement.prototype:HTMLInputElement.prototype;Object.getOwnPropertyDescriptor(proto,'value').set.call(input," + JSON.stringify(value) + ");input.dispatchEvent(new Event(input.tagName==='SELECT'?'change':'input',{bubbles:true}));})()")
  }
  const field = async (label, value, scope = '.development-panel') => {
    await evaluate("(() => {document.querySelector('[data-development-field]')?.removeAttribute('data-development-field');const row=[...document.querySelectorAll(" + JSON.stringify(scope + ' .pref-field') + ")].find(f=>f.querySelector(':scope > span')?.textContent===" + JSON.stringify(label) + ");const input=row?.querySelector('input,textarea,select');if(!input)throw Error('Missing field: '+" + JSON.stringify(label) + ");input.dataset.developmentField='1';})()")
    await fill('[data-development-field]', value)
  }
  const shortcut = async (key, code, virtualKey) => {
    await send('Input.dispatchKeyEvent', { type: 'keyDown', key, code, windowsVirtualKeyCode: virtualKey, modifiers: 2 })
    await send('Input.dispatchKeyEvent', { type: 'keyUp', key, code, windowsVirtualKeyCode: virtualKey, modifiers: 0 })
  }
  const confirmPress = async (text, accept, scope) => {
    await press(text, scope)
    await browser.confirm(accept)
  }
  const scrollTop = () => evaluate("document.querySelectorAll('.main-workspace,.development-page').forEach(node=>node.scrollTop=0)")
  await api('/api/settings', 'PUT', { image: { default: 'openai', openai: {
    api_key: 'isolated-image-key', base_url: 'http://127.0.0.1:1/v1', model: 'gpt-image-1',
  } } })
  const capabilitySkill = await api('/api/skills', 'POST', {
    name: '合成生图能力验收', description: '原画必需，拾取音效可用 WebAudio 合成。', instructions: '制作道具的参考图和拾取音效。',
    roles: ['artist', 'sound_designer'], engines: ['web'], capabilities: [
      { id: 'image', required: true }, { id: 'sfx', required: false, fallback: 'WebAudio 合成' },
    ],
  })
  await send('Page.addScriptToEvaluateOnNewDocument', { source: "sessionStorage.setItem('ruojing.session:'+location.origin," + JSON.stringify(token) + ")" })
  await send('Page.navigate', { url: base })
  const ecosystemEntry = '.rail button[aria-label="生态与扩展"]'
  await waitFor("!!document.querySelector('.home')", 'creation home')
  const selectCapabilitySkill = async () => {
    await fill('#home-idea', '/' + capabilitySkill.name)
    const option = `document.getElementById('home-skill-option-${capabilitySkill.id}')`
    await waitFor(`(${option})?.disabled === false`, 'select generated media skill')
    await evaluate(`${option}.click()`)
    await waitFor(`!!document.querySelector('button[aria-label="移除技能 ${capabilitySkill.name}"]')`, 'media skill attached')
    await fill('#home-idea', '制作带拾取音效的 3D 道具。')
  }
  await selectCapabilitySkill()
  await waitFor("!!document.querySelector('.home .capability-check-status.is-blocked')", 'required capability stays off')
  assert.equal(await evaluate("document.querySelector('.creation-start').disabled"), true)
  assert.ok(await evaluate("document.querySelector('.home .capability-checks').innerText.includes('WebAudio 合成')"))
  await press('开启AI 图像生成', '.home .capability-checks')
  await waitFor("!!document.querySelector('.home .capability-check-status.is-ready') && !document.querySelector('.creation-start').disabled", 'explicitly enable image generation')
  await press('高级设置', '.home')
  await click('#home-advanced-options .creation-generators label:first-of-type input')
  await press(`移除技能 ${capabilitySkill.name}`, '.home .composer-skill')
  await selectCapabilitySkill()
  await waitFor("!!document.querySelector('.home .capability-check-status.is-blocked')", 'reselecting skill preserves explicit off')
  assert.equal(await evaluate("document.querySelector('#home-advanced-options .creation-generators label:first-of-type input').checked"), false)
  await press('高级设置', '.home')
  mark('正式创作显示必需项缺口和音效降级，手动开启生图后可提交，关闭再选择 Skill 仍保持关闭')

  assert.equal(await evaluate(`document.querySelectorAll('.rail [aria-label="专家中心"], .rail [aria-label="技能中心"]').length`), 0)
  await click(ecosystemEntry)
  await waitFor("document.querySelector('.store-heading h1')?.textContent === '扩展市场'", '生态入口打开扩展市场')
  assert.deepEqual(await evaluate("[...document.querySelectorAll('.ecosystem-nav button')].map(button => button.textContent)"), ['扩展市场', '我的扩展', '专家团队', '生态开发'])
  for (const label of ['专家团队', '我的扩展']) {
    await press(label, '.ecosystem-nav')
    const expected = JSON.stringify(label)
    const selected = `document.querySelector('.ecosystem-nav [aria-current="page"]')?.textContent === ${expected} && document.querySelector('.capability-page h1')?.textContent === ${expected}`
    await waitFor(selected, label)
    assert.equal(await evaluate(`document.querySelector('${ecosystemEntry}').getAttribute('aria-current')`), 'page')
    await browser.reload()
    await waitFor(selected, '刷新后恢复' + label)
  }
  await press('生态开发', '.ecosystem-nav')
  await waitFor("document.querySelectorAll('.development-type').length===3 && !document.querySelector('.development-type').disabled", 'development home')
  await browser.screenshot(path.join(output, 'development-desktop.png'))
  mark('从侧栏进入扩展市场，专家团队和我的扩展跨刷新保留，生态开发可创建三类资源')
  await press('从项目提炼')
  await waitFor("!!document.querySelector('.development-convert-empty')", 'empty source project picker')
  assert.ok(await evaluate("[...document.querySelectorAll('.development-convert .modal-footer button')].find(button=>button.textContent==='创建转换草稿').disabled"))
  await press('取消', '.development-convert')

  await click('.development-type:nth-child(1)')
  await waitFor("!!document.querySelector('.development-workbench')", 'skill editor')
  await field('名称', '合成测试 · 页面编辑')
  await shortcut('s', 'KeyS', 83)
  await waitFor("document.body.innerText.includes('结构与引用已校验')", 'manual save')
  let drafts = await api('/api/development/drafts')
  const skillId = drafts[0].id
  assert.equal((await api('/api/development/drafts/' + skillId)).artifact.name, '合成测试 · 页面编辑')
  await press('编辑完整 JSON')
  await fill('.development-json', '{')
  await press('校验并保存')
  await waitFor("document.body.innerText.includes('JSON 格式不正确')", 'JSON error')
  let current = await api('/api/development/drafts/' + skillId)
  await fill('.development-json', JSON.stringify(Object.fromEntries(Object.entries(current.artifact).reverse()), null, 4))
  await press('格式化')
  assert.equal(await evaluate("!!document.querySelector('.development-state.warn')"), false, 'formatting and key order do not change the saved content')
  await press('回到表单')
  mark('快捷保存持久化，JSON 错误可修正，格式化和字段顺序不误报未保存修改')

  await fill('.development-composer textarea', '补充手机触控、暂停与恢复的检查步骤。')
  await evaluate("document.querySelector('.development-composer textarea').focus()")
  await shortcut('Enter', 'Enter', 13)
  await press('开发项目')
  await waitFor("[...document.querySelectorAll('.development-project strong')].some(node=>node.textContent==='合成测试 · 手机交付检查')", 'background generation updates the library', 15000)
  await click('.development-project')
  await waitFor("document.querySelector('.development-draft-head h2')?.textContent==='合成测试 · 手机交付检查'", 'reopen generated draft')
  current = await api('/api/development/drafts/' + skillId)
  assert.equal(current.calls[0].status, 'completed')
  assert.equal(current.calls[0].prompt_tokens, 80)
  await press('版本与记录')
  await waitFor("document.body.innerText.includes('80 输入 / 60 输出 Token')", 'generation usage')
  await press('恢复此版')
  await waitFor("document.querySelector('.development-draft-head h2')?.textContent==='合成测试 · 页面编辑'", 'restore')
  mark('合成模型生成、真实调用记录和历史版本恢复贯通')

  await press('安装到本机')
  await waitFor("document.body.innerText.includes('此稿已安装')", 'installed skill')
  assert.equal((await api('/api/skills')).filter(item => item.development_source?.draft_id === skillId).length, 1)
  await press('导出')
  for (let i = 0; i < 30 && !(await readdir(downloads)).some(name => name.endsWith('.json')); i++) await sleep(100)
  assert.ok((await readdir(downloads)).some(name => name.includes(skillId)), 'downloaded saved skill resource')
  await press('试运行')
  await press('创建试运行项目')
  await waitFor("!!document.querySelector('.development-record') && document.body.innerText.includes('查看任务与调用记录')", 'trial created')
  current = await api('/api/development/drafts/' + skillId)
  assert.equal(current.trials.length, 1)
  const trial = current.trials[0]
  assert.ok(trial.run_id)
  const run = await api('/api/runs/' + trial.run_id)
  assert.equal(run.context.skills[0].project_id, trial.project_id)
  await browser.screenshot(path.join(output, 'development-trial.png'))
  mark('安装副本、导出文件、独立试运行和冻结的项目技能上下文可核对')

  await press('内容编辑')
  await field('名称', '合成测试 · 保留未保存编辑')
  await confirmPress('我的扩展', false, '.ecosystem-nav')
  assert.equal(await evaluate("document.querySelector('[data-development-field]').value"), '合成测试 · 保留未保存编辑')
  await sleep(2300)
  assert.equal(await evaluate("document.querySelector('[data-development-field]').value"), '合成测试 · 保留未保存编辑', 'trial polling preserves local edits')
  await confirmPress('开发项目', false)
  assert.ok(await evaluate("!!document.querySelector('.development-workbench')"), 'declining to discard keeps the editor open')
  await confirmPress('放弃修改', true)
  await waitFor("!document.querySelector('.development-state.warn')", 'discard changes')
  await press('创建副本')
  await waitFor("document.querySelector('.development-draft-head h2')?.textContent.endsWith(' · 副本')", 'independent copy')
  const copiedSummary = (await api('/api/development/drafts')).find(item => item.id !== skillId)
  const copied = await api('/api/development/drafts/' + copiedSummary.id)
  assert.equal(copied.artifact.instructions, current.artifact.instructions)
  assert.deepEqual([copied.calls.length, copied.trials.length, copied.installations.length, copied.history.length], [0, 0, 0, 0])
  await press('试运行')
  await fill('textarea[aria-label="测试任务"]', '合成测试 · 会话中保留的测试任务')
  await press('开发项目')
  await waitFor("document.querySelectorAll('.development-project').length===2", 'two skill drafts')
  await click('.development-project[aria-label=' + JSON.stringify('打开开发项目：' + copied.name) + ']')
  await waitFor("!!document.querySelector('.development-workbench')", 'copied editor')
  await press('试运行')
  assert.equal(await evaluate("document.querySelector('textarea[aria-label=\"测试任务\"]').value"), '合成测试 · 会话中保留的测试任务')
  mark('轮询保留本地编辑，离开与放弃确认有效，复制不带入旧记录，测试任务可恢复')

  await press('内容编辑')
  await field('名称', '合成测试 · 尚未提交的本地编辑')
  const remoteCopy = await api('/api/development/drafts/' + copied.id)
  await api('/api/development/drafts/' + copied.id, 'PUT', { expected_version: remoteCopy.version, artifact: { ...remoteCopy.artifact, instructions: remoteCopy.artifact.instructions + '\n另一窗口的合成修改。' } })
  await evaluate("window.dispatchEvent(new Event('focus'))")
  await waitFor("document.body.innerText.includes('另一窗口已更新此项目')", 'external update conflict')
  assert.equal(await evaluate("document.querySelector('[data-development-field]').value"), '合成测试 · 尚未提交的本地编辑')
  await confirmPress('重新载入', true)
  await waitFor("!document.querySelector('.development-state.warn')", 'explicit reload after conflict')
  mark('跨窗口内容冲突有提示，刷新前保留本地输入并要求确认')

  await press('开发项目')
  await click('.development-type:nth-child(2)')
  await waitFor("document.body.innerText.includes('专家与分工')", 'expert editor')
  await field('名称', '合成测试 · Godot 专家组')
  await field('制作引擎', 'godot')
  await press('校验并保存')
  await waitFor("document.body.innerText.includes('结构与引用已校验')", 'expert saved')
  await press('安装到本机')
  await waitFor("document.body.innerText.includes('此稿已安装')", 'expert installed')
  const teams = await api('/api/teams')
  assert.equal(teams[0].engine, 'godot')
  assert.ok(teams[0].members.some(member => member.role === 'godot_engineer'))
  assert.ok(!teams[0].members.some(member => member.role === 'playtester'))
  mark('专家预设切换引擎时正确调整成员，并可安装到我的专家团')

  await press('安装与分享')
  await press('打开我的专家团')
  await waitFor("document.querySelector('.capability-tabs [aria-current=page]')?.textContent==='我的专家团'", 'installed team library')
  await evaluate("localStorage.setItem('ruojing.homeMode', 'agent')")
  await press('使用', '.capability-card')
  await waitFor(`!!document.querySelector('.hero-composer') && document.querySelector('.hero-composer')?.innerText.includes(${JSON.stringify(teams[0].name)})`, 'installed team selected on home')
  assert.equal(await evaluate("localStorage.getItem('ruojing.homeMode')"), 'team')
  mark('使用已安装的专家团，首页会切换到专家团模式并显示所选团队')
  await click(ecosystemEntry)
  await press('生态开发', '.ecosystem-nav')
  await waitFor("document.querySelectorAll('.development-type:not(:disabled)').length===3", 'development ready')
  await click('.development-type:nth-child(3)')
  await waitFor("document.body.innerText.includes('包内 Skill')", 'plugin editor')
  await field('名称', '合成测试 · 交付插件包')
  await field('名称', '合成测试 · 包内检查', '.development-nested')
  await press('校验并保存')
  await waitFor("document.body.innerText.includes('结构与引用已校验')", 'plugin saved')
  await press('添加 Skill')
  await press('添加 Skill')
  await evaluate("const row=[...document.querySelectorAll('.development-nested')].find(node=>node.querySelector('summary')?.textContent==='新技能 2');row.open=true;row.dataset.syntheticSkill='remove'")
  await press('移除此 Skill', '[data-synthetic-skill="remove"]')
  await press('添加 Skill')
  const nestedNames = await evaluate("[...document.querySelectorAll('.development-nested > summary')].map(node=>node.textContent)")
  assert.ok(nestedNames.includes('新技能 3') && nestedNames.includes('新技能 4'), 'adding after removal chooses a unique skill name')
  await confirmPress('放弃修改', true)
  await press('安装到本机')
  await waitFor("document.body.innerText.includes('此稿已安装')", 'plugin installed')
  const plugins = await api('/api/extensions/plugins')
  assert.equal(plugins[0].skills[0].name, '合成测试 · 包内检查')
  assert.deepEqual(plugins[0].canvas[0].skill_ids, [plugins[0].id + '-0'])
  await scrollTop()
  await browser.screenshot(path.join(output, 'development-plugin.png'))
  await evaluate("document.documentElement.dataset.theme='dark'")
  await sleep(300)
  await browser.screenshot(path.join(output, 'development-dark.png'))
  mark('插件编辑维护画布技能引用，安装后得到真实技能 ID')

  await evaluate("document.documentElement.dataset.theme='light'")
  await click('.rail button[aria-label="创作画布"]')
  // 画布数据返回后编辑器才挂载，专注模式开关在编辑器里；只等外壳会漏掉「退出专注」。
  await waitFor("!!document.querySelector('.cv-shell .cv-editor')", 'canvas opened')
  if (await evaluate("[...document.querySelectorAll('.cv-shell button')].some(button=>button.textContent.trim()==='退出专注')")) await press('退出专注', '.cv-shell')
  await press('结构与复用', '.cv-left-tabs')
  await waitFor("!!document.querySelector('.cv-plugin-templates .cv-library-row')", 'installed plugin template in canvas', 15000)
  await click('.cv-plugin-templates .cv-library-row button')
  await waitFor("!!document.querySelector('[role=dialog]')", 'plugin template preview')
  await press('追加到画布', '[role=dialog]')
  let canvas
  for (let i = 0; i < 40; i++) {
    canvas = await api('/api/projects/' + trial.project_id + '/canvas')
    if (canvas.doc?.nodes.some(node => node.exec?.skill_ids?.includes(plugins[0].id + '-0'))) break
    await sleep(100)
  }
  assert.ok(canvas.doc, 'canvas document persisted after plugin template insertion')
  const templateNode = canvas.doc.nodes.find(node => node.exec?.skill_ids?.includes(plugins[0].id + '-0'))
  assert.ok(templateNode)
  assert.equal(templateNode.exec.role, 'qa')
  assert.ok(templateNode.data.when && templateNode.data.then)
  await browser.screenshot(path.join(output, 'development-canvas-template.png'))
  mark('已安装插件模板在画布中预览、插入并保存，真实 Skill 绑定保留')
  await click(ecosystemEntry)
  await press('生态开发', '.ecosystem-nav')
  await waitFor("document.querySelectorAll('.development-project').length===4", 'return to development')
  await fill('input[aria-label="搜索开发项目"]', '页面编辑')
  await waitFor("document.querySelectorAll('.development-project').length===2", 'search matches original and copied skill')
  await fill('select[aria-label="筛选开发状态"]', 'installed')
  await waitFor("document.querySelectorAll('.development-project').length===1", 'combined search and installation filter')
  await fill('input[aria-label="搜索开发项目"]', '不存在的合成项目')
  await waitFor("!!document.querySelector('.development-empty') && !document.querySelector('.development-project')", 'empty search result')
  await press('清除筛选')
  await waitFor("document.querySelectorAll('.development-project').length===4", 'clear filters')
  await click('.development-filters button:nth-child(3)')
  await waitFor("document.querySelectorAll('.development-project').length===1", 'expert type filter')
  await click('.development-filters button:nth-child(1)')
  await fill('select[aria-label="开发项目排序"]', 'name')
  const nameOrder = ['合成测试 · 交付插件包', '合成测试 · 页面编辑', '合成测试 · 页面编辑 · 副本', '合成测试 · Godot 专家组']
  await waitFor("JSON.stringify([...document.querySelectorAll('.development-project strong')].map(node=>node.textContent))===" + JSON.stringify(JSON.stringify(nameOrder)), 'Chinese locale name order')
  await fill('select[aria-label="开发项目排序"]', 'updated')
  await scrollTop()
  await browser.screenshot(path.join(output, 'development-library.png'))
  await evaluate("document.documentElement.dataset.theme='dark'")
  await sleep(300)
  await browser.screenshot(path.join(output, 'development-library-dark.png'))
  await evaluate("document.documentElement.dataset.theme='light'")
  await sleep(300)
  mark('项目搜索、类型与状态组合筛选、空结果恢复及名称排序可用')

  const knownDrafts = new Set((await api('/api/development/drafts')).map(item => item.id))
  const sourceBefore = await api('/api/projects/' + trial.project_id)
  const sourceCanvasBefore = await api('/api/projects/' + trial.project_id + '/canvas')
  for (const [kind, label] of [['skill', 'Skill'], ['expert', '专家预设'], ['plugin', '技能插件包']]) {
    await press('从项目提炼')
    await waitFor("!!document.querySelector('.development-source-preview')", 'source project preview')
    await press('转为' + (kind === 'skill' ? ' ' : '') + label, '.development-convert')
    await fill('input[aria-label="转换资源名称"]', '合成项目转换 · ' + label)
    await fill('textarea[aria-label="项目提炼重点"]', '复用暂停、恢复和手机触控检查的交接方法。')
    await click('.development-convert input[role="switch"]')
    if (kind === 'plugin') await browser.screenshot(path.join(output, 'development-project-conversion.png'))
    await press('创建并 AI 提炼', '.development-convert')
    await waitFor("!!document.querySelector('.development-source-banner') && document.querySelector('.development-draft-head h2')?.textContent==='合成测试 · 手机交付检查' && !document.querySelector('.development-generating')", 'project converted and refined as ' + kind, 15000)
    const added = (await api('/api/development/drafts')).find(item => !knownDrafts.has(item.id))
    assert.ok(added)
    knownDrafts.add(added.id)
    const converted = await api('/api/development/drafts/' + added.id)
    assert.equal(converted.kind, kind)
    assert.equal(converted.source_project.project_id, trial.project_id)
    assert.equal(converted.calls.at(-1).status, 'completed')
    assert.ok(converted.source_project.context.includes('合成'))
    if (kind === 'plugin') {
      assert.equal(converted.artifact.skills.length, 2)
      assert.ok(converted.artifact.canvas.length > 0)
      assert.ok(converted.artifact.canvas.every(template => template.skill_ids.length === 0))
    }
    if (kind === 'expert') assert.ok(converted.artifact.members.some(member => member.role === 'web_engineer'))
    await press('开发项目')
    await waitFor('document.querySelectorAll(".development-project").length===' + knownDrafts.size, 'converted resource listed')
  }
  assert.equal((await api('/api/projects/' + trial.project_id)).updated_at, sourceBefore.updated_at)
  assert.deepEqual((await api('/api/projects/' + trial.project_id + '/canvas')).doc, sourceCanvasBefore.doc)
  mark('已有游戏项目可转换成三类独立草稿，AI 提炼保留来源，原项目与画布不变')
  await scrollTop()
  await browser.screenshot(path.join(output, 'development-library-converted.png'))
  await click('.development-project')
  await waitFor("!!document.querySelector('.development-workbench')", 'reopen saved project')

  await send('Emulation.setDeviceMetricsOverride', { width: 1024, height: 900, deviceScaleFactor: 1, mobile: false })
  await scrollTop()
  assert.ok(await evaluate('document.documentElement.scrollWidth <= innerWidth + 1'), 'tablet has no horizontal overflow')
  await browser.screenshot(path.join(output, 'development-tablet-editor.png'))

  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: false })
  await evaluate("document.documentElement.dataset.theme='light'")
  await scrollTop()
  await sleep(250)
  assert.ok(await evaluate('document.documentElement.scrollWidth <= innerWidth + 1'), 'mobile viewport has no horizontal overflow')
  await browser.screenshot(path.join(output, 'development-mobile-editor.png'))
  assert.equal(await evaluate("document.querySelector('.development-chat > header button').getAttribute('aria-expanded')"), 'false')
  await press('展开 AI 对话')
  await waitFor("!document.querySelector('#development-chat-body').hidden", 'expand assistant on mobile')
  await press('收起 AI 对话')
  await evaluate("document.querySelector('#development-tab-edit').focus()")
  await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'ArrowRight', code: 'ArrowRight', windowsVirtualKeyCode: 39 })
  await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'ArrowRight', code: 'ArrowRight', windowsVirtualKeyCode: 39 })
  await waitFor("document.querySelector('#development-tab-trial').getAttribute('aria-selected')==='true'", 'keyboard tab navigation')
  await press('开发项目')
  await scrollTop()
  await browser.screenshot(path.join(output, 'development-mobile.png'))
  assert.ok(await evaluate('document.documentElement.scrollWidth <= innerWidth + 1'))
  assert.equal(browser.errors.length, 0, JSON.stringify(browser.errors))
  assert.equal(browser.consoleErrors.length, 0, JSON.stringify(browser.consoleErrors))
  mark('390px 窄屏、深色主题与浏览器运行时无错误')
  await writeFile(path.join(output, 'result.json'), JSON.stringify({ fixture: 'isolated synthetic model; no paid provider calls or marketplace publication', checks, output }, null, 2))
  console.log('OUTPUT: ' + output)
} finally {
  if (browser) await browser.close()
  child.kill()
  await writeFile(path.join(output, 'server.log'), log)
}
