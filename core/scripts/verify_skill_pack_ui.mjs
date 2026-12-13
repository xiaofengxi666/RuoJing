// 多技能包广场：真实前端与 Core，隔离数据目录，不调用模型。
// 用法（core/ 目录下，先在 web/ 运行 npm run build）：node scripts/verify_skill_pack_ui.mjs [浏览器路径]
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdir, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', 'skill-pack-browser-' + Date.now())
await mkdir(output, { recursive: true })
const port = await new Promise(resolve => {
  const server = createServer()
  server.listen(0, '127.0.0.1', () => { const port = server.address().port; server.close(() => resolve(port)) })
})
const base = `http://127.0.0.1:${port}`
const token = 'skill-pack-acceptance-fixture-credential-0123456789'
const env = { ...process.env, RUOJING_HOME: path.join(output, 'data'), RUOJING_AUTH_TOKEN: token, RUOJING_CREATOR_ORIGINS: base,
  RUOJING_CORE_URL: base, RUOJING_WEB_DIST: process.env.RUOJING_WEB_DIST || path.join(root, 'web/dist'), PYTHONIOENCODING: 'utf-8' }
delete env.RUOJING_CREATOR_HOSTS
const child = spawn(process.env.RUOJING_PYTHON || 'python', ['-B', '-m', 'uvicorn', 'ruojing.app:app', '--port', String(port)],
  { cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
let log = '', browser
child.stdout.on('data', chunk => { log += chunk.toString() })
child.stderr.on('data', chunk => { log += chunk.toString() })
const checks = []
const mark = text => { checks.push(text); console.log('PASS: ' + text) }
const skills = async () => {
  const response = await fetch(base + '/api/skills', { headers: { Authorization: `Bearer ${token}` } })
  assert.ok(response.ok, await response.clone().text())
  return response.json()
}
try {
  for (let i = 0; i < 100; i++) {
    try { if ((await fetch(base + '/api/health')).ok) break } catch {}
    if (child.exitCode !== null) throw Error(log)
    await sleep(100)
  }
  const builtin = (await skills()).filter(item => item.builtin)
  const pack = builtin.filter(item => item.pack)
  const gamedev = pack.filter(item => item.pack.id === 'awesome-gamedev')
  const studio = pack.filter(item => item.pack.id === 'claude-code-game-studios')
  const craft = pack.filter(item => item.pack.id === 'ruojing-craft')
  const long = pack.find(item => item.instructions.length > 8000)
  browser = await openBrowser({ executable: process.argv[2] || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe', profile: path.join(output, 'edge') })
  const { evaluate, waitFor, send } = browser
  const press = async (text, scope = 'document') => {
    const button = `[...((${scope})?.querySelectorAll('button:enabled') ?? [])].find(item => item.textContent.trim().startsWith(${JSON.stringify(text)}))`
    await waitFor(`!!(${button})`, text)
    await evaluate(`(${button}).click()`)
  }
  const confirmPress = async text => {
    await press(text)
    await browser.confirm()
  }
  const closeDetails = async () => {
    await press('关闭', `document.querySelector('.modal-footer')`)
    await waitFor(`!document.querySelector('.modal')`, '技能详情关闭')
  }
  const cards = `[...document.querySelectorAll('.skill-card')]`
  const openPackTools = async () => {
    await waitFor("!!document.querySelector('.skill-pack-tools')")
    if (!await evaluate("document.querySelector('.skill-pack-tools').open")) await browser.click('.skill-pack-tools > summary')
  }
  const search = async text => {
    await evaluate(`(() => { const input = document.querySelector('[aria-label="搜索 Skill"]'); const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set; set.call(input, ${JSON.stringify(text)}); input.dispatchEvent(new Event('input', { bubbles: true })) })()`)
  }
  const reload = async () => {
    await browser.reload()
    await waitFor(`!!document.querySelector('.skill-pack-banner') && ${cards}.length > 0`, '刷新后的技能库')
  }
  const { identifier: initialViewScript } = await send('Page.addScriptToEvaluateOnNewDocument', { source: `sessionStorage.setItem('ruojing.session:'+location.origin,${JSON.stringify(token)});localStorage.setItem('ruojing.view','skills')` })
  await send('Page.navigate', { url: base })
  await waitFor(`!!document.querySelector('.skill-pack-banner') && ${cards}.length > 0`, '技能库加载')
  assert.equal(await evaluate("document.querySelector('.ecosystem-nav [aria-current]')?.textContent"), '我的扩展')
  assert.equal(await evaluate("document.querySelector('.extensions-tabs [aria-current]')?.textContent"), '技能库')
  assert.equal(await evaluate("document.querySelector('.skill-pack-tools').open"), false)
  await openPackTools()
  const banner = await evaluate(`document.querySelector('.skill-pack-banner').innerText`)
  assert.ok(banner.includes(`${gamedev.length} 个技能`) && banner.includes('awesome-gamedev-agent-skills') && banner.includes('Apache-2.0'))
  const studioBanner = await evaluate(`document.querySelector('[aria-label="游戏工作室技能包"]').innerText`)
  assert.ok(studioBanner.includes(`${studio.length} 个技能`) && studioBanner.includes('Claude Code Game Studios') && studioBanner.includes('MIT'))
  const craftBanner = await evaluate(`document.querySelector('[aria-label="若境实战技能包"]').innerText`)
  assert.ok(craftBanner.includes(`${craft.length} 个技能`) && craftBanner.includes('若境实战方法') && craftBanner.includes('Apache-2.0') && craftBanner.includes('由若境团队编写'))
  assert.equal(await evaluate(`document.querySelectorAll('.skill-pack-banner').length`), 3)
  assert.equal(await evaluate(`${cards}.length`), builtin.length)
  assert.ok(await evaluate(`${cards}.some(card => card.innerText.includes('若境 · 动作战斗'))`))
  mark(`技能库分别展示 ${gamedev.length} 个开发技能、${studio.length} 个工作室技能与 ${craft.length} 个若境原创技能的来源、数量和许可`)
  const design = (await skills()).find(item => item.id === 'game-design')
  await search(design.name)
  await waitFor(`${cards}.length === 1`, '定位常驻玩法方法')
  await press('查看指令')
  await waitFor(`!!document.querySelector('.builtin-method')`, '打开常驻方法正文')
  const method = await evaluate(`document.querySelector('.builtin-method').innerText`)
  assert.ok(method.includes(`v${design.version}`) && method.includes(design.instructions.split('\n')[0].split('：')[1]))
  await closeDetails()
  await search('')
  mark('可从技能库读到当前常驻玩法方法')
  const selectCategory = async name => {
    await evaluate(`(() => { const select = document.querySelector('[aria-label="按技能分类筛选"]'); select.value = [...select.options].find(option => option.text === ${JSON.stringify(name)}).value; select.dispatchEvent(new Event('change', { bubbles: true })) })()`)
  }
  await selectCategory('Godot')
  const godot = pack.filter(item => item.category === 'godot')
  await waitFor(`${cards}.length === ${godot.length}`, 'Godot 分类')
  assert.ok(await evaluate(`${cards}.every(card => card.innerText.includes('精选 · Godot') && card.classList.contains('is-off'))`))
  mark(`按分类筛选 Godot：${godot.length} 个，默认均未启用`)
  await sleep(500)  // 等筛选高亮与弹窗的过渡动画结束再截图
  await browser.screenshot(path.join(output, 'skill-pack-desktop.png'))
  await openPackTools()
  await press(`启用列表中 ${godot.length} 个`)
  await waitFor(`document.querySelector('.pref-notice')?.innerText.includes('已启用 ${godot.length} 个技能包技能') && !${cards}.some(card => card.classList.contains('is-off'))`, '整组启用')
  const enabled = (await skills()).filter(item => item.pack && item.enabled).map(item => item.id).sort()
  assert.deepEqual(enabled, godot.map(item => item.id).sort())
  mark('整组启用只作用于当前筛选结果，并已写入后端')
  await press('游戏工作室', `document.querySelector('.skill-filter-row')`)
  await waitFor(`${cards}.length === ${studio.length}`, '工作室来源筛选')
  assert.equal(await evaluate(`document.querySelectorAll('.skill-pack-banner').length`), 1)
  await press(`启用列表中 ${studio.length} 个`)
  await waitFor(`!${cards}.some(card => card.classList.contains('is-off'))`, '工作室包启用')
  assert.deepEqual((await skills()).filter(item => item.pack && item.enabled).map(item => item.id).sort(),
    [...godot, ...studio].map(item => item.id).sort())
  await search('任务就绪与交接')
  await waitFor(`${cards}.length === 1`, '工作室包内搜索')
  await press('停用列表中 1 个')
  await waitFor(`${cards}.every(card => card.classList.contains('is-off'))`, '仅停用搜索结果')
  assert.deepEqual((await skills()).filter(item => item.pack && item.enabled).map(item => item.id).sort(),
    [...godot, ...studio.filter(item => item.id !== 'studio-story-readiness')].map(item => item.id).sort())
  await press('查看指令')
  await waitFor(`!!document.querySelector('.skill-editor-status')`, '中文交接技能详情')
  assert.ok(await evaluate(`document.querySelector('.skill-instructions').value.includes('正文为适配若境的中文改编') && document.querySelector('.skill-instructions').value.includes('references/handoff-checklist.md')`))
  assert.ok(await evaluate(`![...document.querySelectorAll('button')].find(b => b.textContent.includes('复制为自定义')).disabled`))
  await closeDetails()
  await search('')
  await waitFor(`${cards}.length === ${studio.length}`, '恢复工作室列表')
  await browser.screenshot(path.join(output, 'studio-pack-desktop.png'))
  mark('工作室包可独立启用、按搜索结果停用；中文指令与按需交接资料可查看和复制')
  await reload()
  await waitFor(`${cards}.length === ${studio.length}`, '刷新后恢复工作室来源筛选')
  assert.equal(await evaluate(`${cards}.filter(card => card.classList.contains('is-off')).length`), 1)
  mark('重新加载页面后保留两个技能包各自的启用状态')
  const previouslyEnabled = (await skills()).filter(item => item.pack && item.enabled).map(item => item.id)
  await press('若境实战', `document.querySelector('.skill-filter-row')`)
  await waitFor(`${cards}.length === ${craft.length}`, '若境原创来源筛选')
  assert.equal(await evaluate(`document.querySelectorAll('.skill-pack-banner').length`), 1)
  assert.ok(await evaluate(`${cards}.every(card => card.classList.contains('is-off'))`))
  const narrative = craft.find(item => item.id === 'craft-choice-payoff')
  await search(narrative.name)
  await waitFor(`${cards}.length === 1`, '定位叙事专项')
  assert.ok(await evaluate(`${cards}[0].querySelector('.skill-roles').innerText.includes('互动叙事设计师')`))
  await press('查看指令')
  await waitFor(`!!document.querySelector('.skill-instructions')`, '打开专项正文')
  assert.equal(await evaluate(`document.querySelector('.skill-instructions').value`), narrative.instructions)
  assert.ok(narrative.references.includes('references/branch-ledger.md'))
  await closeDetails()
  await search('')
  await waitFor(`${cards}.length === ${craft.length}`, '恢复专项列表')
  mark('叙事专项可独立检索，查看指令与运行时提供的正文一致')
  await openPackTools()
  await press(`启用列表中 ${craft.length} 个`)
  await waitFor(`!${cards}.some(card => card.classList.contains('is-off'))`, '若境实战包启用')
  assert.deepEqual((await skills()).filter(item => item.pack && item.enabled).map(item => item.id).sort(),
    [...previouslyEnabled, ...craft.map(item => item.id)].sort())
  await reload()
  await press('若境实战', `document.querySelector('.skill-filter-row')`)
  await waitFor(`${cards}.length === ${craft.length} && !${cards}.some(card => card.classList.contains('is-off'))`, '原创包启用状态持久化')
  const combat = craft.find(item => item.id === 'craft-action-combat')
  assert.ok(combat?.references.includes('references/hit-and-defense.md'))
  await press('查看指令', `${cards}.find(card => card.querySelector('h3')?.textContent === ${JSON.stringify(combat.name)})`)
  await waitFor(`!!document.querySelector('.skill-editor-status')`, '原创战斗技能详情')
  const craftStatus = await evaluate(`document.querySelector('.skill-editor-status').innerText`)
  assert.ok(craftStatus.includes('若境原创技能包') && craftStatus.includes('Apache-2.0') && craftStatus.includes(`${combat.references.length} 份资料`))
  assert.ok(await evaluate(`document.querySelector('.skill-instructions').value.startsWith('> 本 Skill 是若境原创的制作方法')`))
  await browser.screenshot(path.join(output, 'craft-pack-detail.png'))
  await press('复制为自定义')
  await waitFor(`!![...document.querySelectorAll('button')].find(b => b.textContent.trim() === '保存 Skill')`, '原创技能复制为自定义')
  assert.ok(await evaluate(`!document.querySelector('.pref-fieldset').disabled && document.querySelector('.skill-instructions').value.includes('references/hit-and-defense.md')`))
  await confirmPress('关闭')
  await openPackTools()
  await press(`停用列表中 ${craft.length} 个`)
  await waitFor(`${cards}.every(card => card.classList.contains('is-off'))`, '若境实战包停用')
  assert.deepEqual((await skills()).filter(item => item.pack && item.enabled).map(item => item.id).sort(), previouslyEnabled.sort())
  await reload()
  await press('若境实战', `document.querySelector('.skill-filter-row')`)
  await waitFor(`${cards}.length === ${craft.length} && ${cards}.every(card => card.classList.contains('is-off'))`, '原创包停用状态持久化')
  await browser.screenshot(path.join(output, 'craft-pack-desktop.png'))
  mark(`若境原创包可独立启停并持久化，动作战斗技能正确展示来源和 ${combat.references.length} 份资料，可复制为自定义技能`)
  await press('全部', `document.querySelector('.skill-filter-row')`)
  await search(long.name)
  await waitFor(`${cards}.length === 1`, '搜索长正文技能')
  await press('查看指令')
  await waitFor(`!!document.querySelector('.skill-editor-status')`, '打开技能详情')
  const status = await evaluate(`document.querySelector('.skill-editor-status').innerText`)
  assert.ok(status.includes(long.upstream) && status.includes('正文超过 8000 字'))
  assert.ok(await evaluate(`[...document.querySelectorAll('button')].find(b => b.textContent.includes('复制为自定义')).disabled`))
  assert.ok(await evaluate(`document.querySelector('.skill-instructions').value.startsWith('> 本 Skill 来自 awesome-gamedev-agent-skills')`))
  mark('详情显示原文路径与适配说明；超过 8000 字的技能不能直接复制为自定义')
  await sleep(500)
  await browser.screenshot(path.join(output, 'skill-pack-detail.png'))
  await closeDetails()
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await reload()
  await selectCategory('Unity')
  await waitFor(`${cards}.length === ${pack.filter(item => item.category === 'unity').length}`, 'Unity 分类')
  assert.ok(await evaluate(`document.documentElement.scrollWidth <= innerWidth + 1`), '手机视口不能横向滚动')
  assert.ok(await evaluate(`[...document.querySelectorAll('.is-ecosystem button')].every(button => button.getBoundingClientRect().right <= innerWidth)`), '四个生态入口完整可见')
  assert.ok(await evaluate("!document.querySelector('.skill-pack-tools').open && document.querySelector('.skill-card h3').getBoundingClientRect().bottom < innerHeight"), '首屏可见技能')
  assert.ok(await evaluate(`[...document.querySelectorAll('.skill-pack-banner, .skill-card')].every(el => el.getBoundingClientRect().right <= innerWidth + 1)`))
  mark('手机视口下技能库不横向溢出')
  await sleep(500)
  await browser.screenshot(path.join(output, 'skill-pack-mobile.png'))
  await press('游戏工作室', `document.querySelector('.skill-filter-row')`)
  await waitFor(`${cards}.length === ${studio.length}`, '手机工作室包')
  assert.ok(await evaluate(`document.documentElement.scrollWidth <= innerWidth + 1`))
  await browser.screenshot(path.join(output, 'studio-pack-mobile.png'))
  mark('工作室技能包在 390px 手机视口正常显示')
  await press('若境实战', `document.querySelector('.skill-filter-row')`)
  await waitFor(`${cards}.length === ${craft.length}`, '手机若境实战包')
  assert.ok(await evaluate(`document.documentElement.scrollWidth <= innerWidth + 1`))
  assert.ok(await evaluate(`[...document.querySelectorAll('.skill-pack-banner, .skill-card')].every(el => el.getBoundingClientRect().right <= innerWidth + 1)`))
  await browser.screenshot(path.join(output, 'craft-pack-mobile.png'))
  mark('若境原创技能包在 390px 手机视口正常显示')
  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false })
  await send('Page.removeScriptToEvaluateOnNewDocument', { identifier: initialViewScript })
  await send('Page.navigate', { url: base + '/#/ecosystem/experts' })
  await waitFor("!!document.querySelector('.team-template-row')")
  await browser.screenshot(path.join(output, 'team-templates.png'))
  await browser.click('.team-template-members summary')
  await waitFor("document.querySelector('.team-template-members[open] .skill-roles')?.innerText.includes('系统与数值策划')")
  const templates = await evaluate(`[...document.querySelectorAll('.team-template-row')].map(card => ({
    name: card.querySelector('h3').textContent, members: [...card.querySelectorAll('.skill-roles span')].map(item => item.textContent),
    count: Number(card.querySelector('summary').textContent.match(/(\\d+) 组技能/)?.[1])
  }))`)
  assert.equal(templates.length, 17)
  for (const { name, members, count } of templates) {
    assert.ok(count > 0 && members.length >= 3, name)
    const card = `[...document.querySelectorAll('.team-template-row')].find(card => card.querySelector('h3')?.textContent === ${JSON.stringify(name)})`
    await press('以此创建', card)
    await waitFor(`!!document.querySelector('.team-member-editor .selected')`, '模板成员加载')
    await waitFor(`document.querySelector('.team-presets summary')?.textContent.includes('已选 ${count} 组')`, name + '带入按需技能组合')
    assert.equal(await evaluate(`document.querySelectorAll('.team-presets input:checked').length`), count, name)
    assert.ok(await evaluate(`[...document.querySelectorAll('.team-presets input:checked')].every(field => !field.closest('label').textContent.includes('当前没有适用成员'))`), name)
    const selected = await evaluate(`[...document.querySelectorAll('.team-member-editor .selected strong')].map(member => member.textContent)`)
    assert.ok(members.every(member => selected.includes(member)), name)
    if (name === '资源经营小组') {
      const binding = `[...document.querySelectorAll('.modal .pref-checks label')].find(label => label.textContent === '玩法与关卡设计')?.querySelector('input')`
      await waitFor(`!!(${binding})`, '可绑定制作方法')
      await evaluate(`(${binding}).click()`)
      await evaluate(`document.querySelector('.modal select').value = 'dsl'; document.querySelector('.modal select').dispatchEvent(new Event('change', { bubbles: true }))`)
      await waitFor(`[...document.querySelectorAll('.team-member-editor .selected strong')].some(node => node.textContent === 'DSL 游戏工程师')`, '切换 DSL 工程师')
      assert.ok(await evaluate(`[...document.querySelectorAll('.team-member-editor .selected strong')].some(node => node.textContent === '游戏体验官') && (${binding}).checked`))
      await waitFor(`document.querySelector('.team-presets input[aria-label="数值成长与存档"]')?.checked`, '切换引擎后保留兼容的技能组合')
      await browser.click('.team-presets summary')
      await browser.click('.team-presets input[aria-label="益智解谜技能组合"]')
      await waitFor(`document.querySelector('.team-presets summary').textContent.includes('已选 3 组')`)
      await browser.screenshot(path.join(output, 'team-presets.png'))
      mark('切换 DSL 引擎保留兼容的技能绑定和固定体验官')
    }
    await press('保存专家团')
    await waitFor(`!document.querySelector('.team-member-editor')`, '模板保存')
  }
  await press('我的专家团', `document.querySelector('.capability-tabs')`)
  for (const { name } of templates) await waitFor(`[...document.querySelectorAll('.capability-card h3')].some(title => title.textContent === ${JSON.stringify(name)})`, name)
  mark('全部团队模板均能带入适用岗位和技能组合并保存到我的专家团')
  const teamResponse = await fetch(base + '/api/teams', { headers: { Authorization: `Bearer ${token}` } })
  assert.ok(teamResponse.ok)
  const storedTeams = await teamResponse.json()
  for (const { name, count } of templates) {
    const stored = storedTeams.find(item => item.name === name)
    assert.equal(stored.skill_presets.length, count + Number(name === '资源经营小组'), name)
    const scoped = await fetch(base + '/api/skills?team_id=' + encodeURIComponent(stored.id), { headers: { Authorization: `Bearer ${token}` } })
    assert.ok(scoped.ok, name)
    const applicable = (await scoped.json()).filter(skill => skill.enabled && (!skill.roles.length || stored.members.some(member => skill.roles.includes(member.role))))
    assert.deepEqual(new Set(applicable.flatMap(skill => skill.team_presets ?? [])), new Set(stored.skill_presets), name)
  }
  assert.deepEqual(storedTeams.find(item => item.name === '资源经营小组').skill_presets, ['progression', 'interface', 'puzzle'])
  assert.deepEqual(storedTeams.find(item => item.name === '分支关卡小组').skill_presets, ['rpg-narrative', 'level-generation'])
  for (const [name, presets] of [['游戏创意总监', ['player-research', 'game-polish']], ['美术总监', ['art-direction', 'effects-audio']], ['玩家研究专家', ['player-research', 'interface']]]) {
    const team = storedTeams.find(item => item.name === name)
    assert.deepEqual(team.skill_presets, presets)
    assert.ok(team.members.every(member => member.instructions.trim()), name)
  }
  mark('三支体验打磨团队保留逐岗指令和独立技能组合')
  mark('团队组合支持模板带入、跨引擎筛选、增选与独立保存')
  assert.equal((await skills()).find(item => item.id === 'gamedev-puzzle').enabled, false)
  await press('使用', `[...document.querySelectorAll('.capability-card')].find(card => card.querySelector('h3')?.textContent === '资源经营小组')`)
  await waitFor(`!!document.querySelector('#home-idea') && [...document.querySelectorAll('.composer-chip-label')].some(item => item.textContent === '资源经营小组')`, '首页带入团队')
  await evaluate(`(() => { const el = document.querySelector('#home-idea'); Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(el, '/gamedev-puzzle'); el.dispatchEvent(new Event('input', { bubbles: true })) })()`)
  await waitFor(`document.getElementById('home-skill-option-gamedev-puzzle')?.disabled === false`, '查到仅由团队启用的方法')
  await browser.click('#home-skill-option-gamedev-puzzle')
  await waitFor(`document.querySelector('.home-skill-tag-name')?.textContent === '益智解谜' && !document.querySelector('.home-skill-issue')`, '指定团队方法')
  await browser.screenshot(path.join(output, 'team-skill-home.png'))
  mark('全局关闭的技能可在首页随团队选择')
  await send('Page.navigate', { url: base + '/#/ecosystem/experts' })
  await waitFor("!!document.querySelector('.capability-tabs')", '返回团队页面')
  const created = await fetch(base + '/api/skills', { method: 'POST',
    headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
    body: JSON.stringify({ name: '项目专用回归', description: 'Godot 的合成验收夹具', instructions: '确认重开后状态复位。', roles: ['qa'], engines: ['godot'] }) })
  assert.ok(created.ok, await created.clone().text())
  const custom = await created.json()
  await press('专家角色', `document.querySelector('.capability-tabs')`)
  await waitFor("!!document.querySelector('.expert-role-grid article') && location.hash.endsWith('/experts/roles')", '专家角色目录')
  await browser.click('[aria-label="搜索专家角色"]')
  await send('Input.insertText', { text: '没有这个角色' })
  await waitFor("document.querySelector('.store-no-results')?.textContent.includes('没有匹配的专家角色')", '角色搜索空状态')
  await press('清除搜索', "document.querySelector('.store-no-results')")
  await browser.click('[aria-label="搜索专家角色"]')
  await send('Input.insertText', { text: '测试工程师' })
  await waitFor("document.querySelectorAll('.expert-role-grid article').length === 1", '角色搜索')
  await browser.screenshot(path.join(output, 'expert-roles.png'))
  await press('查看适用技能', `[...document.querySelectorAll('.expert-role-grid article')].find(card => card.querySelector('h3').textContent === '测试工程师')`)
  await reload()
  assert.equal(await evaluate(`document.querySelector('[aria-label="按专家筛选 Skill"]').value`), 'qa')
  await search(custom.id)
  await waitFor(`${cards}.length === 1 && ${cards}[0].querySelector('h3').textContent === ${JSON.stringify(custom.name)}`, '岗位目录包含自定义方法')
  const filterEngine = async id => {
    const select = `document.querySelector('[aria-label="按引擎筛选 Skill"]')`
    await waitFor(`[...${select}.options].some(option => option.value === ${JSON.stringify(id)})`, `引擎选项 ${id} 加载`)
    await evaluate(`(() => { const input = ${select}; input.value = ${JSON.stringify(id)}; input.dispatchEvent(new Event('change', { bubbles: true })) })()`)
    assert.equal(await evaluate(`${select}.value`), id)
  }
  await filterEngine('web')
  await waitFor(`${cards}.length === 0`, '排除其他引擎的自定义方法')
  await filterEngine('godot')
  await waitFor(`${cards}.length === 1`, '恢复适用的自定义方法')
  await filterEngine('all')
  mark('自定义 Skill 可按岗位和引擎交集检索')
  await search('gamedev-godot-gdscript-headless-testing')
  await waitFor(`${cards}.length === 1 && ${cards}[0].querySelector('h3').textContent === 'Godot 无头玩法回归'`, '通过技能 ID 定位 Godot 无头玩法回归')
  await press('创建任务', `${cards}[0]`)
  await waitFor(`document.querySelector('.home-skill-tag-name')?.textContent === 'Godot 无头玩法回归' && [...document.querySelectorAll('.composer-chip-label')].some(el => el.textContent === '测试工程师')`, '新任务预选方法与 QA')
  assert.ok(await evaluate(`document.querySelector('.creation-current')?.textContent.includes('Godot') && !document.querySelector('.home-skill-issue')`))
  mark('专家团队按岗位查看技能，刷新保留筛选，创建任务带入 QA、Godot 引擎与所选技能')
  const shared = await fetch(base + '/api/skills', { method: 'POST',
    headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
    body: JSON.stringify({ name: '跨引擎输入回归', description: '用于切换目标引擎的合成夹具', instructions: '检查暂停和重开。', roles: ['engine_engineer', 'qa'], engines: ['godot', 'unreal'] }) })
  assert.ok(shared.ok, await shared.clone().text())
  const sharedSkill = await shared.json()
  await send('Page.navigate', { url: base + '/#/ecosystem/experts' })
  await press('专家角色', `document.querySelector('.capability-tabs')`)
  await press('查看适用技能', `[...document.querySelectorAll('.expert-role-grid article')].find(card => card.querySelector('h3').textContent === '引擎工程师')`)
  await waitFor(`document.querySelector('[aria-label="按专家筛选 Skill"]')?.value === 'engine_engineer'`, '引擎工程师技能目录')
  await search('gamedev-unity-physics')
  await waitFor(`${cards}.length === 1 && ${cards}[0].querySelector('h3').textContent === 'Unity 3D 物理'`, '工程师的 Unity 技能')
  if (await evaluate(`${cards}[0].classList.contains('is-off')`)) {
    await openPackTools()
    await press('启用列表中 1 个')
  }
  await press('创建任务', `${cards}[0]`)
  await waitFor(`document.querySelector('.creation-current')?.textContent.includes('Unity') && [...document.querySelectorAll('.composer-chip-label')].some(el => el.textContent === '引擎工程师')`, '首页选用 Unity 引擎工程师')
  const input = `document.querySelector('#home-idea')`
  await evaluate(`(() => { const el = ${input}; Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(el, '/' + ${JSON.stringify(sharedSkill.name)}); el.dispatchEvent(new Event('input', { bubbles: true })) })()`)
  const option = `document.getElementById('home-skill-option-${sharedSkill.id}')`
  await waitFor(`(${option})?.disabled === false`, '切换到跨引擎方法')
  await evaluate(`(${option}).click()`)
  await waitFor(`document.querySelector('.home-skill-tag-name')?.textContent === ${JSON.stringify(sharedSkill.name)}`, '首页更新工程方法')
  assert.ok(await evaluate(`document.querySelector('.creation-current')?.textContent.includes('UE5') && [...document.querySelectorAll('.composer-chip-label')].some(el => el.textContent === '引擎工程师') && !document.querySelector('.home-skill-issue')`))
  mark('首页从斜杠菜单更换技能，按同一工程师的职责将 Unity 切到 Unreal')
  await send('Page.navigate', { url: base + '/#/ecosystem/extensions/builtins' })
  await press('添加观察台', `document.querySelector('.minute-extension')`)
  await waitFor(`document.querySelector('.modal-body')?.innerText.includes('首局观察台')`)
  await press('安装插件', `document.querySelector('.modal-footer')`)
  await press('打开观察台', `document.querySelector('.minute-extension')`)
  await waitFor(`document.querySelector('.plugin-panel-frame')?.sandbox.value === 'allow-scripts'`)
  await sleep(400)
  const sessions = [undefined]
  for (const target of (await send('Target.getTargets')).targetInfos.filter(info => info.type === 'iframe')) {
    sessions.push((await send('Target.attachToTarget', { targetId: target.targetId, flatten: true })).sessionId)
  }
  let observe
  for (const session of sessions) {
    const frames = [(await send('Page.getFrameTree', {}, session)).frameTree]
    while (frames.length) {
      const current = frames.pop()
      frames.push(...(current.childFrames ?? []))
      if (current.frame.url !== 'about:srcdoc') continue
      const { executionContextId } = await send('Page.createIsolatedWorld', { frameId: current.frame.id, worldName: 'minute-acceptance' }, session)
      observe = async expression => {
        const result = await send('Runtime.evaluate', { contextId: executionContextId, expression, returnByValue: true }, session)
        assert.equal(result.exceptionDetails, undefined)
        return result.result.value
      }
      break
    }
    if (observe) break
  }
  assert.ok(observe, '观察台应在独立面板中加载')
  const timeline = await observe(`(() => {
    const click = id => document.getElementById(id).click()
    const mark = name => [...document.querySelectorAll('#markers button')].find(button => button.dataset.name === name).click()
    click('start'); mark('可操作'); mark('误触'); click('undo'); mark('给予提示'); mark('首次生效'); click('stop')
    return document.getElementById('record').value
  })()`)
  assert.match(timeline, /首次生效（有提示）/)
  assert.match(timeline, /提前结束/)
  assert.match(timeline, /窗口内未见：首帧可见/)
  assert.doesNotMatch(timeline, /误触/)
  await browser.screenshot(path.join(output, 'first-minute.png'))
  assert.ok(await observe(`document.getElementById('reset').click(); document.getElementById('clear').click(); !document.getElementById('record').value.includes('首次生效')`))
  if (process.env.RUOJING_MINUTE_TIMING === '1') {
    await observe(`document.getElementById('start').click()`)
    const deadline = Date.now() + 65000
    while (Date.now() < deadline && !await observe(`document.getElementById('stop').hidden`)) await sleep(500)
    assert.ok(await observe(`[...document.querySelectorAll('#markers button')].every(button => button.disabled)`))
    assert.match(await observe(`document.getElementById('record').value`), /60\.0 秒　观察结束/)
    mark('首局观察台真实计时满 60 秒后停止，不能继续打点')
  }
  await browser.click('.modal-header button[aria-label="关闭弹窗"]')
  await press('已安装插件', `document.querySelector('.extensions-tabs')`)
  await waitFor(`document.querySelector('.plugin-panels')?.innerText.includes('首局观察台')`)
  mark('首局观察台经确认安装，在隔离面板标记提示、撤销误触、提前结束并清空匿名记录')
  assert.deepEqual(browser.errors, [])
  assert.deepEqual(browser.consoleErrors, [])
  mark('页面没有脚本异常或控制台错误')
  await writeFile(path.join(output, 'result.json'), JSON.stringify({ checks, pack_skills: pack.length, output }, null, 2))
  console.log(`证据目录：${output}`)
} finally {
  await browser?.close()
  child.kill()
}
