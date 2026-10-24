// 技能广场中的「游戏开发精选」技能包：真实前端与 Core，临时数据目录，不调用模型。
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
  const long = pack.find(item => item.instructions.length > 8000)
  browser = await openBrowser({ executable: process.argv[2] || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe', profile: path.join(output, 'edge') })
  const { evaluate, waitFor, click, send } = browser
  const press = async (text, scope = 'document') => {
    await waitFor(`[...${scope}.querySelectorAll('button')].some(b=>b.textContent.trim().startsWith(${JSON.stringify(text)})&&!b.disabled)`, text)
    await evaluate(`(() => {document.querySelector('[data-pack-click]')?.removeAttribute('data-pack-click');[...${scope}.querySelectorAll('button')].find(b=>b.textContent.trim().startsWith(${JSON.stringify(text)})).dataset.packClick='1'})()`)
    await click('[data-pack-click]')
  }
  const cards = `[...document.querySelectorAll('.skill-card')]`
  await send('Page.addScriptToEvaluateOnNewDocument', { source: `sessionStorage.setItem('ruojing.session:'+location.origin,${JSON.stringify(token)});localStorage.setItem('ruojing.view','skills')` })
  await send('Page.navigate', { url: base })
  await waitFor(`!!document.querySelector('.skill-pack-banner') && ${cards}.length > 0`, '技能广场加载')
  const banner = await evaluate(`document.querySelector('.skill-pack-banner').innerText`)
  assert.ok(banner.includes(`${pack.length} 个技能`) && banner.includes('awesome-gamedev-agent-skills') && banner.includes('Apache-2.0'))
  assert.equal(await evaluate(`${cards}.length`), 6 + pack.length)
  mark(`技能广场列出若境内置 6 个与精选 ${pack.length} 个技能，显示来源与许可证`)
  await press('Godot', `document.querySelector('.skill-filter-row')`)
  const godot = pack.filter(item => item.category === 'godot')
  await waitFor(`${cards}.length === ${godot.length}`, 'Godot 分类')
  assert.ok(await evaluate(`${cards}.every(card => card.innerText.includes('精选 · Godot') && card.classList.contains('is-off'))`))
  mark(`按分类筛选 Godot：${godot.length} 个，默认均未启用`)
  await sleep(500)  // 等筛选高亮与弹窗的过渡动画结束再截图
  await browser.screenshot(path.join(output, 'skill-pack-desktop.png'))
  await press(`启用列表中 ${godot.length} 个`)
  await waitFor(`document.querySelector('.pref-notice')?.innerText.includes('已启用 ${godot.length} 个精选技能') && !${cards}.some(card => card.classList.contains('is-off'))`, '整组启用')
  const enabled = (await skills()).filter(item => item.pack && item.enabled).map(item => item.id).sort()
  assert.deepEqual(enabled, godot.map(item => item.id).sort())
  mark('整组启用只作用于当前筛选结果，并已写入后端')
  await press('全部', `document.querySelector('.skill-filter-row')`)
  await evaluate(`(() => { const input = document.querySelector('[aria-label="搜索 Skill"]'); const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set; set.call(input, ${JSON.stringify(long.name)}); input.dispatchEvent(new Event('input', { bubbles: true })) })()`)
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
  await send('Page.reload')
  await waitFor(`!!document.querySelector('.skill-pack-banner') && ${cards}.length > 0`, '手机技能广场')
  await press('Unity', `document.querySelector('.skill-filter-row')`)
  await waitFor(`${cards}.length === ${pack.filter(item => item.category === 'unity').length}`, 'Unity 分类')
  assert.ok(await evaluate(`document.documentElement.scrollWidth <= innerWidth + 1`), '手机视口不能横向滚动')
  assert.ok(await evaluate(`[...document.querySelectorAll('.skill-pack-banner, .skill-card')].every(el => el.getBoundingClientRect().right <= innerWidth + 1)`))
  mark('手机视口下技能广场不横向溢出')
  await sleep(500)
  await browser.screenshot(path.join(output, 'skill-pack-mobile.png'))
  assert.deepEqual(browser.errors, [])
  assert.deepEqual(browser.consoleErrors, [])
  mark('页面没有脚本异常或控制台错误')
  await writeFile(path.join(output, 'result.json'), JSON.stringify({ checks, pack_skills: pack.length, output }, null, 2))
  console.log(`证据目录：${output}`)
} finally {
  await browser?.close()
  child.kill()
}
