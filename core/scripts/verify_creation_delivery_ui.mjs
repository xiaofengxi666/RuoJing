// Real production UI with isolated example projects. Execution is held in a queue; no model/payment calls.
import assert from 'node:assert/strict'
import { spawn, spawnSync } from 'node:child_process'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import { createServer as createHttpServer } from 'node:http'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', 'creation-delivery-ui-' + Date.now())
await mkdir(output, { recursive: true })
const port = await new Promise(resolve => { const listener = createServer(); listener.listen(0, '127.0.0.1', () => {
  const port = listener.address().port; listener.close(() => resolve(port))
}) })
const base = `http://127.0.0.1:${port}`
const token = 'creation-delivery-isolated-ui-fixture-0123456789'
const python = process.env.RUOJING_PYTHON || 'python'
const server = spawn(python, ['-B', 'scripts/serve_iteration_acceptance.py', '--output', path.join(output, 'data'), '--port', String(port)], {
  cwd: path.join(root, 'core'), windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'],
  env: { ...process.env, RUOJING_AUTH_TOKEN: token, RUOJING_CREATOR_HOSTS: '127.0.0.1,localhost', RUOJING_CREATOR_ORIGINS: base,
    RUOJING_WEB_DIST: path.join(root, 'web/dist'), PYTHONIOENCODING: 'utf-8', PYTHONDONTWRITEBYTECODE: '1' },
})
let log = '', browser, publicServer, galleryServer
server.stdout.on('data', data => { log += data.toString() })
server.stderr.on('data', data => { log += data.toString() })
const checks = []
const mark = name => { checks.push(name); console.log('PASS: ' + name) }
const call = async (url, method = 'GET', body) => {
  const response = await fetch(base + url, { method, headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' }, body: body ? JSON.stringify(body) : undefined })
  assert.ok(response.ok, await response.clone().text())
  return response
}
const json = async (...args) => (await call(...args)).json()
try {
  for (let i = 0; i < 100; i++) {
    try { if ((await fetch(base + '/api/health')).ok) break } catch {}
    if (server.exitCode !== null) throw Error(log)
    await sleep(150)
  }
  browser = await openBrowser({ executable: process.argv[2] || process.env.RUOJING_BROWSER,
    profile: path.join(output, 'browser'), width: 1600, height: 1050 })
  const { send, evaluate, waitFor, click } = browser
  await json('/api/runtime/overview')
  mark('生产运行总览接口可用，首页待处理事项正常加载')
  const clickText = async text => {
    await evaluate(`(() => { const button=[...document.querySelectorAll('button')].find(el=>el.textContent.trim()===${JSON.stringify(text)}&&el.getClientRects().length); if(!button)throw Error('Missing button'); document.querySelector('[data-verify-click]')?.removeAttribute('data-verify-click'); button.setAttribute('data-verify-click','true'); })()`)
    await click('[data-verify-click]')
  }
  await send('Page.navigate', { url: base })
  await waitFor('document.readyState === "complete"')
  await evaluate(`sessionStorage.setItem(${JSON.stringify('ruojing.session:' + base)},${JSON.stringify(token)}); localStorage.setItem('ruojing.view','home')`)
  await send('Page.reload')
  // Use the 2D example whose play state and start button are checked in the exported package.
  const examples = (await json('/api/examples')).sort((a, b) => Number(b.id === 'merge-drop') - Number(a.id === 'merge-drop'))
  assert.equal(examples[0]?.id, 'merge-drop')
  // The shelf can also feature game templates alongside the examples.
  const shelfReady = `${JSON.stringify(examples.map(item => item.name))}.every(name =>
    [...document.querySelectorAll(".example-card h3")].some(el => el.textContent === name))`
  await waitFor(shelfReady, 'all example games are available')
  assert.equal(await evaluate('document.querySelector("#home-advanced-options").getClientRects().length'), 0)
  await click('.creation-options-toggle')
  assert.equal(await evaluate('document.querySelector(".creation-options-toggle").getAttribute("aria-expanded")'), 'true')
  await click('.creation-options-toggle')
  await browser.screenshot(path.join(output, 'home-desktop.png'))
  mark('首页默认简洁，高级选项可展开收起，可玩模板直接可见')

  const count = (await json('/api/projects')).length
  await click(`button[aria-label=${JSON.stringify(`立即试玩「${examples[0].name}」`)}]`)
  await waitFor('!!document.querySelector(".example-preview iframe")?.src')
  await sleep(300)
  assert.equal((await json('/api/projects')).length, count)
  await click('button[aria-label="关闭弹窗"]')
  mark('模板直接试玩，不创建项目')

  await click(`button[aria-label=${JSON.stringify(`复制改造「${examples[0].name}」`)}]`)
  await waitFor('!!document.querySelector(".play-frame")?.src')
  const project = (await json('/api/projects')).find(item => item.example_id === examples[0].id)
  assert.ok(project)
  assert.equal(await evaluate('document.querySelector("#project-tab-play").getAttribute("aria-selected")'), 'true')
  assert.equal(await evaluate('document.querySelector(".team-layout")'), null)
  assert.equal(await evaluate('document.querySelector(".play-panel").getBoundingClientRect().width >= document.querySelector(".tab-body").clientWidth * .98'), true)
  await browser.screenshot(path.join(output, 'play-desktop.png'))
  await clickText('降低难度')
  await waitFor('document.querySelector("textarea[aria-label=给专家团的需求]")?.value.includes("降低")')
  assert.equal(await evaluate('document.querySelector("#project-tab-team").getAttribute("aria-selected")'), 'true')
  assert.equal(await evaluate('document.querySelector(".play-panel")'), null)
  assert.equal(await evaluate('document.querySelector(".team-layout").getBoundingClientRect().width >= document.querySelector(".tab-body").clientWidth * .98'), true)
  await browser.screenshot(path.join(output, 'creation-desktop.png'))
  mark('专家团与试玩为独立标签页，各占完整内容区；快捷修改返回专家团并填入需求')

  await click('button[aria-label="发送给专家团"]')
  await waitFor('!!document.querySelector(".run-card")')
  await click('.chat-play')
  await waitFor('document.body.textContent.includes("正在制作新版本")')
  const runs = await json(`/api/projects/${project.id}/runs`)
  assert.ok(runs.length)
  await json(`/api/runs/${runs[0].id}/cancel`, 'POST')
  await waitFor('!document.body.textContent.includes("正在制作新版本")')
  await waitFor('!!document.querySelector(".play-frame")?.src')
  const originalSrc = await evaluate('document.querySelector(".play-frame").src')
  mark('创作页正常排队，独立试玩页同步制作状态（受控执行器，无模型调用）')

  const fileUrl = `/api/projects/${project.id}/file?path=src%2Fconfig.js`
  const before = await json(fileUrl)
  await json(fileUrl, 'PUT', { content: before.content + '\n// isolated UI revision check\n', expected_revision: before.revision })
  await waitFor('document.body.textContent.includes("已有新版本")')
  assert.equal(await evaluate('document.querySelector(".play-frame").src'), originalSrc)
  await clickText('试玩新版本')
  await waitFor(`document.querySelector('.play-frame').src!==${JSON.stringify(originalSrc)}`)
  mark('工程更新后提示切换，用户操作前保持旧版本')

  await clickText('发布作品')
  await waitFor('!!document.querySelector(".publish-confirm")')
  assert.equal(await evaluate('document.querySelector("input[name=publish-scope]:checked").value'), 'trial')
  await click('.publish-confirm input')
  await send('Browser.setDownloadBehavior', { behavior: 'allow', downloadPath: path.join(output, 'downloads') })
  await clickText('下载独立部署包')
  await waitFor('document.body.textContent.includes("部署包已下载，等待部署")')
  await browser.screenshot(path.join(output, 'publication-desktop.png'))
  await click('button[aria-label="关闭弹窗"]')
  mark('发布流程默认试玩版，下载后明确标为等待部署')

  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  assert.equal(await evaluate('document.querySelector(".team-layout")'), null)
  assert.equal(await evaluate('document.documentElement.scrollWidth <= 390'), true)
  await evaluate('document.querySelector(".play-panel").scrollIntoView({block:"start"})')
  await browser.screenshot(path.join(output, 'play-mobile.png'))
  await click('#project-tab-team')
  await waitFor('!!document.querySelector(".team-layout")')
  assert.equal(await evaluate('document.querySelector(".play-panel")'), null)
  assert.equal(await evaluate('document.documentElement.scrollWidth <= 390'), true)
  await browser.screenshot(path.join(output, 'creation-mobile.png'))
  await click('.chat-play')
  await send('Page.reload')
  await waitFor('!!document.querySelector(".play-frame")?.src')
  assert.equal(await evaluate('document.querySelector("#project-tab-play").getAttribute("aria-selected")'), 'true')
  mark('390px 创作与试玩各自显示，均无横向溢出，刷新保留选中的试玩标签页')

  await send('Page.navigate', { url: base + '/#/' })
  await waitFor(shelfReady, 'all example games are available on mobile')
  assert.equal(await evaluate('document.documentElement.scrollWidth <= 390'), true)
  await browser.screenshot(path.join(output, 'home-mobile.png'))
  mark('390px 首页与模板无横向溢出')

  const dsl = await json('/api/projects', 'POST', { name: 'DSL 网页交付样例', engine: 'dsl', dimension: '2d' })
  // This fixture was created outside the page. Reload the project list with the new route.
  await evaluate(`history.replaceState(null, '', '#/projects/${dsl.id}/play')`)
  await browser.reload()
  await waitFor("document.querySelector('.verification-panel')?.innerText.includes('生成网页版本')")
  await clickText('生成网页版本')
  await waitFor("document.querySelector('.verification-panel')?.innerText.includes('验证当前版本') && !!document.querySelector('.play-frame')?.src", 'DSL 网页快照', 30000)
  assert.equal(await evaluate('document.documentElement.scrollWidth <= 390'), true)
  await clickText('验证当前版本')
  await waitFor("!!document.querySelector('.verification-form')")
  await clickText('取消')
  await clickText('发布作品')
  await waitFor("document.querySelector('input[name=publish-scope]:checked')?.value==='full'")
  assert.equal(await evaluate("!!document.querySelector('input[name=publish-scope][value=trial]')"), false)
  await click('.publish-confirm input')
  await clickText('下载独立部署包')
  await waitFor("!!document.querySelector('.publish-result')")
  await browser.screenshot(path.join(output, 'dsl-publication-mobile.png'))
  await click('button[aria-label="关闭弹窗"]')
  mark('DSL 原项目在 390px 可生成并加载网页、打开固定验收清单、下载公开完整版')

  const info = await json(`/api/projects/${project.id}/publication`)
  const exported = await call(`/api/projects/${project.id}/publication/download`, 'POST', {
    scope: 'trial', expected_revision: info.current_revision, public_content_confirmed: true,
  })
  const zipPath = path.join(output, 'site.zip')
  const unpacked = path.join(output, 'exported')
  await writeFile(zipPath, Buffer.from(await exported.arrayBuffer()))
  const unpack = spawnSync(python, ['-m', 'zipfile', '-e', zipPath, unpacked], { windowsHide: true, encoding: 'utf8' })
  assert.equal(unpack.status, 0, unpack.stderr)
  const site = path.join(unpacked, 'site')
  const mime = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css' }
  publicServer = createHttpServer(async (request, response) => {
    const relative = new URL(request.url, 'http://localhost').pathname
    const filename = path.resolve(site, '.' + (relative.endsWith('/') ? relative + 'index.html' : relative))
    if (!filename.startsWith(site + path.sep)) { response.writeHead(404).end(); return }
    try { const data = await readFile(filename); response.writeHead(200, { 'Content-Type': mime[path.extname(filename)] || 'application/octet-stream' }); response.end(data) }
    catch { response.writeHead(404).end() }
  })
  await new Promise(resolve => publicServer.listen(0, '127.0.0.1', resolve))
  const siteUrl = `http://127.0.0.1:${publicServer.address().port}`
  await send('Page.navigate', { url: siteUrl })
  await waitFor('!!document.querySelector("iframe") && document.querySelector("h1")?.textContent.length>0')
  await browser.screenshot(path.join(output, 'published-site-mobile.png'))
  await send('Page.navigate', { url: siteUrl + '/play/index.html' })
  await waitFor('typeof window.__ruojingInspect === "function"')
  await click('#start', true)
  await waitFor('window.__ruojingInspect().phase === "playing"')
  mark('导出站点独立加载，手机真实点击可开始游戏，无创作后台依赖')

  // Build a collection through the production dialog and test the exact downloaded archive.
  const collection = [project]
  for (const example of examples.slice(1)) collection.push(await json(`/api/examples/${example.id}/remix`, 'POST'))
  await send('Emulation.setDeviceMetricsOverride', { width: 1600, height: 1050, deviceScaleFactor: 1, mobile: false })
  await send('Page.navigate', { url: base + '/#/projects' })
  await waitFor('!!document.querySelector(".projects-page .project-card")')
  await clickText('导出作品画廊')
  const dslChoice = `input[aria-label=${JSON.stringify('收录：' + dsl.name)}]`
  await click(dslChoice)
  await waitFor(`document.querySelector('[data-gallery-project="${dsl.id}"] select')?.value==='full'`)
  assert.deepEqual(await evaluate(`[...document.querySelector('[data-gallery-project="${dsl.id}"] select').options].map(option=>option.value)`), ['full'])
  await click(dslChoice)
  mark('DSL 网页可加入画廊，默认且仅可选择完整版')
  for (const item of collection) await click(`input[aria-label=${JSON.stringify('收录：' + item.name)}]`)
  await waitFor('document.querySelectorAll(".gallery-entry select").length === 3')
  await waitFor('document.querySelectorAll(".gallery-entry input[type=radio]:checked").length === 3', 'all cover previews have settled')
  assert.deepEqual(await evaluate('[...document.querySelectorAll(".gallery-entry select")].map(el=>el.value)'), ['trial', 'trial', 'trial'])
  assert.equal(await evaluate('[...document.querySelectorAll(".gallery-entry textarea")].every(el=>el.value === "")'), true)
  const fill = async (selector, value) => {
    await evaluate(`(() => { const el=document.querySelector(${JSON.stringify(selector)}); const proto=el.tagName==='TEXTAREA'?HTMLTextAreaElement.prototype:HTMLInputElement.prototype; Object.getOwnPropertyDescriptor(proto,'value').set.call(el,${JSON.stringify(value)}); el.dispatchEvent(new Event('input',{bubbles:true})); })()`)
  }
  await fill('input[aria-label="画廊名称"]', '若境 · 周末游乐场')
  await fill('textarea[aria-label="画廊介绍"]', '三个小世界，随时开玩。挑一个感兴趣的游戏，在浏览器里开始你的挑战。')
  await evaluate(`(() => {const select=document.querySelector('[data-gallery-project="${collection[1].id}"] select');select.value='full';select.dispatchEvent(new Event('change',{bubbles:true}));})()`)
  for (const item of collection) await fill(`[data-gallery-project="${item.id}"] textarea`, `打开「${item.name}」，从一局小游戏开始今天的灵感。`)
  await click('.publish-confirm input:enabled')
  await waitFor('document.querySelector(".publish-confirm input").checked')
  await fill('input[aria-label="画廊名称"]', '若境 · 周末游乐场精选')
  await waitFor('document.querySelector(".publish-confirm input").checked === false')
  await click('.publish-confirm input:enabled')
  await waitFor('!!document.querySelector(".modal-footer .primary:enabled")')
  await evaluate('document.querySelector(".modal-body").scrollTop=0')
  await browser.screenshot(path.join(output, 'gallery-export-desktop.png'))
  await clickText('下载画廊部署包')
  await waitFor('document.body.textContent.includes("画廊部署包已下载，等待部署")')
  mark('画廊逐项检查版本、默认试玩版、单独编辑公开简介，修改内容后重新确认')
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  assert.equal(await evaluate('document.documentElement.scrollWidth <= 390'), true)
  await evaluate('document.querySelector(".modal-body").scrollTop=0')
  await browser.screenshot(path.join(output, 'gallery-export-mobile.png'))
  mark('390px 画廊导出对话框无横向溢出')

  const galleryZip = path.join(output, 'downloads', 'ruojing-gallery.zip')
  for (let i=0;i<50;i++) { try { await readFile(galleryZip); break } catch { await sleep(100) } }
  const galleryDirectory = path.join(output, 'gallery-exported')
  const galleryUnpack = spawnSync(python, ['-m', 'zipfile', '-e', galleryZip, galleryDirectory], { windowsHide: true, encoding: 'utf8' })
  assert.equal(galleryUnpack.status, 0, galleryUnpack.stderr)
  const release = JSON.parse(await readFile(path.join(galleryDirectory, 'release.json'), 'utf8'))
  assert.equal(release.games.length, 3)
  assert.deepEqual(release.games.map(game => game.scope), ['trial', 'full', 'trial'])
  const gallerySite = path.join(galleryDirectory, 'site')
  const mount = '/collections/weekend/'
  galleryServer = createHttpServer(async (request, response) => {
    const url = new URL(request.url, 'http://localhost')
    if (!url.pathname.startsWith(mount)) { response.writeHead(404).end(); return }
    const relative = url.pathname.slice(mount.length)
    const filename = path.resolve(gallerySite, relative.endsWith('/') || !relative ? relative + 'index.html' : relative)
    if (!filename.startsWith(gallerySite + path.sep)) { response.writeHead(404).end(); return }
    try { const data = await readFile(filename); response.writeHead(200, { 'Content-Type': mime[path.extname(filename)] || 'application/octet-stream' }); response.end(data) }
    catch { response.writeHead(404).end() }
  })
  await new Promise(resolve => galleryServer.listen(0, '127.0.0.1', resolve))
  const galleryUrl = `http://127.0.0.1:${galleryServer.address().port}${mount}`
  await send('Page.navigate', { url: 'about:blank' })
  await new Promise(resolve => { server.once('exit', resolve); server.kill() })
  await send('Emulation.setDeviceMetricsOverride', { width: 1600, height: 1050, deviceScaleFactor: 1, mobile: false })
  await send('Page.navigate', { url: galleryUrl })
  await waitFor('document.querySelectorAll(".card").length === 3')
  assert.equal(await evaluate('document.querySelectorAll("iframe").length'), 0)
  await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Tab', code: 'Tab', windowsVirtualKeyCode: 9 })
  await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Tab', code: 'Tab', windowsVirtualKeyCode: 9 })
  assert.equal(await evaluate('document.activeElement.className'), 'skip')
  await evaluate('document.activeElement.blur()')
  await browser.screenshot(path.join(output, 'gallery-desktop.png'))
  await fill('#search', collection[0].name)
  await waitFor('document.querySelectorAll(".card:not([hidden])").length === 1')
  await send('Page.reload')
  await waitFor('document.querySelectorAll(".card:not([hidden])").length === 1')
  await fill('#search', '没有对应作品的普通搜索词')
  assert.equal(await evaluate('document.querySelector("#empty").hidden'), false)
  await click('#reset')
  assert.equal(await evaluate('document.activeElement.id'), 'search')
  await evaluate('document.querySelector("#scope").value="full";document.querySelector("#scope").dispatchEvent(new Event("change",{bubbles:true}))')
  assert.equal(await evaluate('document.querySelectorAll(".card:not([hidden])").length'), 1)
  await evaluate('document.querySelector("#scope").value="all";document.querySelector("#scope").dispatchEvent(new Event("change",{bubbles:true}))')
  mark('关闭创作后台后画廊独立运行，键盘可导航，搜索和范围筛选可用，刷新保留搜索')
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  assert.equal(await evaluate('document.documentElement.scrollWidth <= 390'), true)
  await browser.screenshot(path.join(output, 'gallery-mobile.png'))
  await click('.card', true)
  await waitFor('!!document.querySelector("iframe")')
  assert.equal(await evaluate('document.documentElement.scrollWidth <= 390'), true)
  await browser.screenshot(path.join(output, 'gallery-game-mobile.png'))
  await click('a[href="../../"]', true)
  await waitFor('document.querySelectorAll(".card").length === 3')
  await click('.card', true)
  await waitFor('!!document.querySelector("iframe")')
  await click('a[href="./play/index.html"]', true)
  await waitFor('typeof window.__ruojingInspect === "function"')
  await click('#start', true)
  await waitFor('window.__ruojingInspect().phase === "playing"')
  mark('子目录部署下手机画廊、作品深链接、返回画廊和全屏触屏开始游戏均可用')
  assert.deepEqual(browser.errors, [])
  assert.deepEqual(browser.consoleErrors, [])
  await writeFile(path.join(output, 'report.json'), JSON.stringify({ ok: true, checks, scope: 'isolated UI and browser checks; no live generation, payments or public deployment' }, null, 2))
  console.log('Evidence: ' + output)
} catch (error) {
  await browser?.screenshot(path.join(output, 'failure.png')).catch(() => {})
  await writeFile(path.join(output, 'report.json'), JSON.stringify({ ok: false, checks, error: String(error) }, null, 2))
  console.error('Evidence: ' + output)
  throw error
} finally {
  await browser?.close()
  if (publicServer) await new Promise(resolve => publicServer.close(resolve))
  if (galleryServer) await new Promise(resolve => galleryServer.close(resolve))
  server.kill()
  await writeFile(path.join(output, 'server.log'), log)
}
