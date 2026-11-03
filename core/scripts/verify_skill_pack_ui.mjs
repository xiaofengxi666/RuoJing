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
  const long = pack.find(item => item.instructions.length > 8000)
  browser = await openBrowser({ executable: process.argv[2] || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe', profile: path.join(output, 'edge') })
  const { evaluate, waitFor, click, send } = browser
  const press = async (text, scope = 'document') => {
    await waitFor(`[...(${scope}?.querySelectorAll('button') ?? [])].some(b=>b.textContent.trim().startsWith(${JSON.stringify(text)})&&!b.disabled)`, text)
    await evaluate(`(() => {document.querySelector('[data-pack-click]')?.removeAttribute('data-pack-click');[...${scope}.querySelectorAll('button')].find(b=>b.textContent.trim().startsWith(${JSON.stringify(text)})).dataset.packClick='1'})()`)
    await click('[data-pack-click]')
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
  await send('Page.addScriptToEvaluateOnNewDocument', { source: `sessionStorage.setItem('ruojing.session:'+location.origin,${JSON.stringify(token)});localStorage.setItem('ruojing.view','skills')` })
  await send('Page.navigate', { url: base })
  await waitFor(`!!document.querySelector('.skill-pack-banner') && ${cards}.length > 0`, '技能广场加载')
  const banner = await evaluate(`document.querySelector('.skill-pack-banner').innerText`)
  assert.ok(banner.includes(`${gamedev.length} 个技能`) && banner.includes('awesome-gamedev-agent-skills') && banner.includes('Apache-2.0'))
  const studioBanner = await evaluate(`document.querySelector('[aria-label="游戏工作室技能包"]').innerText`)
  assert.ok(studioBanner.includes(`${studio.length} 个技能`) && studioBanner.includes('Claude Code Game Studios') && studioBanner.includes('MIT'))
  assert.equal(await evaluate(`document.querySelectorAll('.skill-pack-banner').length`), 2)
  assert.equal(await evaluate(`${cards}.length`), 6 + pack.length)
  mark(`技能广场分别展示 ${gamedev.length} 个开发技能与 ${studio.length} 个工作室技能的来源、数量和许可`)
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
  assert.deepEqual(browser.errors, [])
  assert.deepEqual(browser.consoleErrors, [])
  mark('页面没有脚本异常或控制台错误')
  await writeFile(path.join(output, 'result.json'), JSON.stringify({ checks, pack_skills: pack.length, output }, null, 2))
  console.log(`证据目录：${output}`)
} finally {
  await browser?.close()
  child.kill()
}
