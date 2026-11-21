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
  RUOJING_CORE_URL: base, RUOJING_WEB_DIST: path.join(root, 'web/dist'), PYTHONIOENCODING: 'utf-8' }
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
  const pack = (await skills()).filter(item => item.pack)
  const gamedev = pack.filter(item => item.pack.id === 'awesome-gamedev')
  const studio = pack.filter(item => item.pack.id === 'claude-code-game-studios')
  const craft = pack.filter(item => item.pack.id === 'ruojing-craft')
  const long = pack.find(item => item.instructions.length > 8000)
  browser = await openBrowser({ executable: process.argv[2] || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe', profile: path.join(output, 'edge') })
  const { evaluate, waitFor, click, send } = browser
  const press = async (text, scope = 'document') => {
    await waitFor(`[...(${scope}?.querySelectorAll('button') ?? [])].some(b=>b.textContent.trim().startsWith(${JSON.stringify(text)})&&!b.disabled)`, text)
    await evaluate(`(() => {document.querySelector('[data-pack-click]')?.removeAttribute('data-pack-click');[...${scope}.querySelectorAll('button')].find(b=>b.textContent.trim().startsWith(${JSON.stringify(text)})).dataset.packClick='1'})()`)
    await click('[data-pack-click]')
  }
  const confirmPress = async text => {
    const clicking = press(text)
    let handled = false
    for (let i = 0; i < 40 && !handled; i++) {
      await sleep(100)
      try { await send('Page.handleJavaScriptDialog', { accept: true }); handled = true } catch {}
    }
    await clicking
    assert.ok(handled, `点击「${text}」应弹出未保存确认框`)
  }
  const cards = `[...document.querySelectorAll('.skill-card')]`
  const search = async text => {
    await evaluate(`(() => { const input = document.querySelector('[aria-label="搜索 Skill"]'); const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set; set.call(input, ${JSON.stringify(text)}); input.dispatchEvent(new Event('input', { bubbles: true })) })()`)
  }
  const reload = async () => {
    await evaluate('window.__skillPackBeforeReload = true')
    await send('Page.reload')
    await waitFor(`!window.__skillPackBeforeReload && !!document.querySelector('.skill-pack-banner') && ${cards}.length > 0`, '刷新后的技能广场')
  }
  const { identifier: initialViewScript } = await send('Page.addScriptToEvaluateOnNewDocument', { source: `sessionStorage.setItem('ruojing.session:'+location.origin,${JSON.stringify(token)});localStorage.setItem('ruojing.view','skills')` })
  await send('Page.navigate', { url: base })
  await waitFor(`!!document.querySelector('.skill-pack-banner') && ${cards}.length > 0`, '技能广场加载')
  const banner = await evaluate(`document.querySelector('.skill-pack-banner').innerText`)
  assert.ok(banner.includes(`${gamedev.length} 个技能`) && banner.includes('awesome-gamedev-agent-skills') && banner.includes('Apache-2.0'))
  const studioBanner = await evaluate(`document.querySelector('[aria-label="游戏工作室技能包"]').innerText`)
  assert.ok(studioBanner.includes(`${studio.length} 个技能`) && studioBanner.includes('Claude Code Game Studios') && studioBanner.includes('MIT'))
  const craftBanner = await evaluate(`document.querySelector('[aria-label="若境实战技能包"]').innerText`)
  assert.ok(craftBanner.includes(`${craft.length} 个技能`) && craftBanner.includes('若境实战方法') && craftBanner.includes('Apache-2.0') && craftBanner.includes('由若境团队编写'))
  assert.equal(await evaluate(`document.querySelectorAll('.skill-pack-banner').length`), 3)
  assert.equal(await evaluate(`${cards}.length`), 6 + pack.length)
  assert.ok(await evaluate(`${cards}.some(card => card.innerText.includes('若境 · 动作战斗'))`))
  mark(`技能广场分别展示 ${gamedev.length} 个开发技能、${studio.length} 个工作室技能与 ${craft.length} 个若境原创技能的来源、数量和许可`)
  const design = (await skills()).find(item => item.id === 'game-design')
  await search(design.name)
  await waitFor(`${cards}.length === 1`, '定位常驻玩法方法')
  await press('查看指令')
  await waitFor(`!!document.querySelector('.builtin-method')`, '打开常驻方法正文')
  const method = await evaluate(`document.querySelector('.builtin-method').innerText`)
  assert.ok(method.includes(`v${design.version}`) && method.includes(design.instructions.split('\n')[0].split('：')[1]))
  await press('关闭')
  await search('')
  mark('可从技能广场读到当前常驻玩法方法')
  await press('Godot', `document.querySelector('.skill-filter-row')`)
  const godot = pack.filter(item => item.category === 'godot')
  await waitFor(`${cards}.length === ${godot.length}`, 'Godot 分类')
  assert.ok(await evaluate(`${cards}.every(card => card.innerText.includes('精选 · Godot') && card.classList.contains('is-off'))`))
  mark(`按分类筛选 Godot：${godot.length} 个，默认均未启用`)
  await sleep(500)  // 等筛选高亮与弹窗的过渡动画结束再截图
  await browser.screenshot(path.join(output, 'skill-pack-desktop.png'))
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
  await press('关闭')
  await search('')
  await waitFor(`${cards}.length === ${studio.length}`, '恢复工作室列表')
  await browser.screenshot(path.join(output, 'studio-pack-desktop.png'))
  mark('工作室包可独立启用、按搜索结果停用；中文指令与按需交接资料可查看和复制')
  await reload()
  await press('游戏工作室', `document.querySelector('.skill-filter-row')`)
  await waitFor(`${cards}.length === ${studio.length}`, '恢复工作室来源筛选')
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
  await press('关闭')
  await search('')
  await waitFor(`${cards}.length === ${craft.length}`, '恢复专项列表')
  mark('叙事专项可独立检索，查看指令与运行时提供的正文一致')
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
  await press('关闭')
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await reload()
  await press('Unity', `document.querySelector('.skill-filter-row')`)
  await waitFor(`${cards}.length === ${pack.filter(item => item.category === 'unity').length}`, 'Unity 分类')
  assert.ok(await evaluate(`document.documentElement.scrollWidth <= innerWidth + 1`), '手机视口不能横向滚动')
  assert.ok(await evaluate(`[...document.querySelectorAll('.skill-pack-banner, .skill-card')].every(el => el.getBoundingClientRect().right <= innerWidth + 1)`))
  mark('手机视口下技能广场不横向溢出')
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
  await send('Emulation.clearDeviceMetricsOverride')
  await send('Page.removeScriptToEvaluateOnNewDocument', { identifier: initialViewScript })
  await evaluate(`localStorage.setItem('ruojing.view','experts')`)
  await send('Page.reload')
  const templates = [['资源经营小组', ['系统与数值策划', '游戏交互设计师']], ['分支关卡小组', ['关卡设计师', '互动叙事设计师']]]
  for (const [name, members] of templates) {
    const card = `[...document.querySelectorAll('.capability-card')].find(card => card.querySelector('h3')?.textContent === ${JSON.stringify(name)})`
    await press('以此创建', card)
    await waitFor(`!!document.querySelector('.team-member-editor .selected')`, '模板成员加载')
    const selected = await evaluate(`[...document.querySelectorAll('.team-member-editor .selected strong')].map(member => member.textContent)`)
    assert.ok(members.every(member => selected.includes(member)), name)
    await press('保存专家团')
    await waitFor(`!document.querySelector('.team-member-editor')`, '模板保存')
  }
  await press('我的专家团', `document.querySelector('.capability-tabs')`)
  for (const [name] of templates) await waitFor(`[...document.querySelectorAll('.capability-card h3')].some(title => title.textContent === ${JSON.stringify(name)})`, name)
  mark('四个专项专家可从两种团队模板选择并保存到我的专家团')
  assert.deepEqual(browser.errors, [])
  assert.deepEqual(browser.consoleErrors, [])
  mark('页面没有脚本异常或控制台错误')
  await writeFile(path.join(output, 'result.json'), JSON.stringify({ checks, pack_skills: pack.length, output }, null, 2))
  console.log(`证据目录：${output}`)
} finally {
  await browser?.close()
  child.kill()
}
