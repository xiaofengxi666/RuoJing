// Production UI, isolated source snapshots and controlled model replies; no live generation or publication.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', 'templates-ui-' + Date.now())
await mkdir(output, { recursive: true })
const port = await new Promise(resolve => { const listener = createServer(); listener.listen(0, '127.0.0.1', () => {
  const value = listener.address().port; listener.close(() => resolve(value))
}) })
const base = `http://127.0.0.1:${port}`
const token = 'isolated-template-ui-fixture-0123456789'
const server = spawn(process.env.RUOJING_PYTHON || 'python', ['-B', 'scripts/serve_template_acceptance.py', '--output', path.join(output, 'data'), '--port', String(port)], {
  cwd: path.join(root, 'core'), windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'],
  env: { ...process.env, RUOJING_AUTH_TOKEN: token, RUOJING_CREATOR_HOSTS: '127.0.0.1,localhost', RUOJING_CREATOR_ORIGINS: base,
    RUOJING_WEB_DIST: path.join(root, 'web/dist'), PYTHONIOENCODING: 'utf-8', PYTHONDONTWRITEBYTECODE: '1' },
})
let log = '', browser
server.stdout.on('data', data => { log += data.toString() })
server.stderr.on('data', data => { log += data.toString() })
const checks = []
const mark = text => { checks.push(text); console.log('PASS: ' + text) }
const json = async (url, method = 'GET', body) => {
  const response = await fetch(base + url, { method, headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' }, body: body === undefined ? undefined : JSON.stringify(body) })
  assert.ok(response.ok, await response.clone().text())
  return response.status === 204 ? undefined : response.json()
}
try {
  for (let attempt = 0; attempt < 100; attempt++) {
    try { if ((await fetch(base + '/api/health')).ok) break } catch { /* wait for the isolated server */ }
    if (server.exitCode !== null) throw Error(log)
    await sleep(150)
  }
  const fixture = JSON.parse(await readFile(path.join(output, 'data', 'manifest.json'), 'utf8'))
  browser = await openBrowser({ executable: process.argv[2] || process.env.RUOJING_BROWSER,
    profile: path.join(output, 'browser'), width: 1440, height: 1000 })
  const { send, evaluate, waitFor, click } = browser
  const clickText = async text => {
    await evaluate(`(() => { const item=[...document.querySelectorAll('button')].find(el=>el.textContent.trim()===${JSON.stringify(text)}&&el.getClientRects().length); if(!item)throw Error('Missing button: '+${JSON.stringify(text)}); document.querySelector('[data-template-click]')?.removeAttribute('data-template-click'); item.setAttribute('data-template-click','true'); })()`)
    await click('[data-template-click]')
  }
  const fill = async (label, text) => {
    await evaluate(`(() => {const label=[...document.querySelectorAll('.modal label')].find(el=>el.textContent.trim().startsWith(${JSON.stringify(label)})); const el=label?.querySelector('input,textarea'); if(!el)throw Error('Missing field'); const prototype=el.tagName==='TEXTAREA'?HTMLTextAreaElement.prototype:HTMLInputElement.prototype; Object.getOwnPropertyDescriptor(prototype,'value').set.call(el,${JSON.stringify(text)});el.dispatchEvent(new Event('input',{bubbles:true}));})()`)
  }
  await send('Page.navigate', { url: base })
  await waitFor('document.readyState === "complete"')
  await evaluate(`sessionStorage.setItem(${JSON.stringify('ruojing.session:' + base)},${JSON.stringify(token)});localStorage.setItem('ruojing.view','project');localStorage.setItem('ruojing.tab','context');localStorage.setItem('ruojing.lastProject',${JSON.stringify(fixture.project_id)})`)
  await send('Page.reload')
  await waitFor('!!document.querySelector("button[title=保存为模板]")')
  await click('button[title="保存为模板"]')
  await waitFor('document.querySelector(".template-editor select")?.options.length === 1')
  await clickText('AI 整理模板说明')
  await waitFor('document.querySelector(".template-customization input")?.value === "主题"')
  await evaluate('document.querySelector(".modal-body").scrollTop = 0')
  await browser.screenshot(path.join(output, 'template-summary-desktop.png'))
  await click('.template-checkbox input')
  await clickText('从这次制作提炼 Skill')
  await waitFor('!!document.querySelector(".template-skill-draft textarea")')
  await clickText('保存为 Skill 候选')
  await waitFor('document.body.textContent.includes("候选已保存")')
  assert.equal((await json(`/api/projects/${fixture.project_id}/workspace/skill-candidates`)).length, 1)
  assert.equal((await json(`/api/projects/${fixture.project_id}/workspace`)).skills.length, 1)
  await browser.screenshot(path.join(output, 'template-editor-desktop.png'))
  mark('已验收版本可生成模板草稿；提炼 Skill 只保存候选，未自动启用')
  await clickText('保存模板')
  await waitFor('!document.querySelector(".modal")')
  const templates = await json('/api/templates')
  const template = templates.find(item => item.source.version_id === fixture.version_id)
  assert.equal(template?.name, '星海跑酷模板')
  assert.equal(template.skills.length, 1)
  assert.equal(template.source.version_id, fixture.version_id)
  await send('Page.navigate', { url: base + '/#/' })
  const useSaved = `button[aria-label=${JSON.stringify(`使用模板「${template.name}」`)}]`
  await waitFor(`!!document.querySelector(${JSON.stringify(useSaved)})`)
  await evaluate('document.querySelector(".template-shelf").scrollIntoView({block:"center"})')
  await browser.screenshot(path.join(output, 'template-library-desktop.png'))
  const count = (await json('/api/projects')).length
  await click(`button[aria-label=${JSON.stringify(`试玩模板「${template.name}」`)}]`)
  await waitFor('!!document.querySelector(".template-preview iframe")?.src')
  assert.equal((await json('/api/projects')).length, count)
  await click('button[aria-label="关闭弹窗"]')
  mark('模板进入首页创作库，固定副本可直接试玩且不创建项目')
  await click(useSaved)
  assert.equal(await evaluate('document.querySelector(".template-remix select").value'), 'web')
  await fill('新项目名称', '森林跑酷副本')
  await fill('主题', '森林')
  await fill('其他改造要求', '保留触屏控制，并降低初始难度')
  await browser.screenshot(path.join(output, 'template-remix-desktop.png'))
  await clickText('创建独立项目')
  await waitFor('[...document.querySelectorAll("textarea")].some(el => el.value.includes("主题：森林"))')
  const copy = (await json('/api/projects')).find(item => item.name === '森林跑酷副本')
  assert.ok(copy && copy.id !== fixture.project_id)
  assert.equal((await json(`/api/projects/${copy.id}/runs`)).length, 0)
  assert.equal((await json(`/api/projects/${copy.id}/workspace`)).skills.length, 1)
  assert.equal((await json(`/api/projects/${copy.id}/versions`)).versions[0].accepted, false)
  const usage = await json(`/api/projects/${fixture.project_id}/usage`)
  assert.ok(JSON.stringify(usage).includes('template_draft'))
  mark('创建独立项目并复制所选 Skill，改造要求进入输入框，无自动模型制作或验收通过标记')

  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await send('Page.navigate', { url: base + '/#/' })
  await waitFor(`!!document.querySelector(${JSON.stringify(useSaved)})`)
  await evaluate('document.querySelector(".template-shelf").scrollIntoView({block:"center"})')
  assert.equal(await evaluate('document.documentElement.scrollWidth <= 390'), true)
  await browser.screenshot(path.join(output, 'template-library-mobile.png'))
  await click(useSaved, true)
  await waitFor('!!document.querySelector(".template-remix") && getComputedStyle(document.querySelector(".modal")).opacity === "1"')
  assert.equal(await evaluate('document.documentElement.scrollWidth <= 390'), true)
  assert.equal(await evaluate('(() => {const r=document.querySelector(".modal").getBoundingClientRect();return r.left >= 0 && r.right <= 390 && r.top >= 0 && r.bottom <= 844})()'), true)
  await browser.screenshot(path.join(output, 'template-remix-mobile.png'))
  await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Escape', code: 'Escape' })
  await waitFor('!document.querySelector(".modal")')
  mark('390px 手机布局无横向溢出，模板弹窗支持 Esc 关闭')

  const harbor = templates.find(item => item.id === 'tpl_00000000a11a')
  await click('.template-shelf-heading button', true)
  await waitFor('location.hash === "#/templates" && !!document.querySelector(".templates-page-grid article")')
  assert.equal(await evaluate('document.querySelector(".templates-filter-toggle").getAttribute("aria-expanded")'), 'false')
  await send('Input.dispatchMouseEvent', { type: 'mouseWheel', x: 190, y: 580, deltaX: 0, deltaY: 600 })
  await waitFor('document.querySelector(".templates-page").scrollTop > 0', '模板列表可以滚动')
  await click('input[aria-label="搜索模板"]', true)
  await send('Input.insertText', { text: harbor.name })
  const useHarbor = `button[aria-label=${JSON.stringify(`使用模板「${harbor.name}」`)}]`
  await waitFor(`!!document.querySelector(${JSON.stringify(useHarbor)})`, 'harbor template is visible')
  await click(useHarbor, true)
  await waitFor('!!document.querySelector(".template-remix select option[value=cocos]")')
  assert.equal(await evaluate('document.querySelector(".template-remix select").value'), 'godot')
  const chooseEngine = value => evaluate(`(() => {const select = document.querySelector(".template-remix select"); select.value = ${JSON.stringify(value)}; select.dispatchEvent(new Event("change", {bubbles: true}))})()`)
  await chooseEngine('aot')
  await waitFor('document.querySelector(".template-remix [role=status]")?.textContent.includes("按此维度改编")')
  await chooseEngine('cocos')
  await fill('新项目名称', '雨港 Cocos 版')
  await evaluate('Promise.all(document.querySelector(".modal-backdrop").getAnimations({subtree:true}).map(animation => animation.finished))')
  await browser.screenshot(path.join(output, 'template-engine-mobile.png'))
  await click('.template-modal .modal-footer .primary:enabled', true)
  await waitFor('[...document.querySelectorAll("textarea")].some(el => el.value.includes("Cocos Creator") && el.value.includes("Godot 4"))')
  const port = (await json('/api/projects')).find(item => item.name === '雨港 Cocos 版')
  assert.equal(port.engine, 'cocos')
  assert.equal(port.dimension, '3d')
  assert.equal((await json(`/api/projects/${port.id}/runs`)).length, 0)
  mark('内置雨港模板可选择 Cocos Creator，创建 3D 工程并进入待发送的跨引擎制作需求')
  assert.deepEqual(browser.errors, [])
  assert.deepEqual(browser.consoleErrors, [])
  await writeFile(path.join(output, 'report.json'), JSON.stringify({ ok: true, checks, scope: 'isolated UI, synthetic source acceptance and controlled model; no live AI quality, payment or public publication claims' }, null, 2))
  console.log('Evidence: ' + output)
} catch (error) {
  await browser?.screenshot(path.join(output, 'failure.png')).catch(() => {})
  await writeFile(path.join(output, 'report.json'), JSON.stringify({ ok: false, checks, error: String(error) }, null, 2))
  console.error('Evidence: ' + output)
  throw error
} finally {
  await browser?.close()
  server.kill()
  await writeFile(path.join(output, 'server.log'), log)
}
