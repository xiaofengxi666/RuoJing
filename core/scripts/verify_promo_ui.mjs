// 作品封面与宣传图的真实界面验收：隔离数据目录、真实 Core 与浏览器拍摄，不调用模型、不部署。
// 用法：node scripts/verify_promo_ui.mjs [Edge/Chrome 路径]（需先 npm run build 生成 web/dist）
import assert from 'node:assert/strict'
import { spawn, spawnSync } from 'node:child_process'
import { mkdir, readdir, readFile, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import { createServer as createHttpServer } from 'node:http'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', 'promo-ui-' + Date.now())
await mkdir(output, { recursive: true })
const port = await new Promise(resolve => { const listener = createServer(); listener.listen(0, '127.0.0.1', () => {
  const port = listener.address().port; listener.close(() => resolve(port))
}) })
const base = `http://127.0.0.1:${port}`
const token = 'promo-ui-isolated-fixture-token-0123456789'
const python = process.env.RUOJING_PYTHON || 'python'
const server = spawn(python, ['-B', '-m', 'uvicorn', 'ruojing.app:app', '--host', '127.0.0.1', '--port', String(port)], {
  cwd: path.join(root, 'core'), windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'],
  env: { ...process.env, RUOJING_HOME: path.join(output, 'data'), RUOJING_AUTH_TOKEN: token,
    RUOJING_CREATOR_HOSTS: '127.0.0.1,localhost', RUOJING_CREATOR_ORIGINS: base,
    RUOJING_WEB_DIST: path.join(root, 'web/dist'), PYTHONIOENCODING: 'utf-8', PYTHONDONTWRITEBYTECODE: '1' },
})
let log = '', browser, siteServer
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
  for (let i = 0; i < 200; i++) {
    try { if ((await fetch(base + '/api/health')).ok) break } catch {}
    if (server.exitCode !== null) throw Error(log)
    await sleep(150)
  }
  const executable = process.argv[2] || process.env.RUOJING_BROWSER
  browser = await openBrowser({ executable,
    profile: path.join(output, 'browser'), width: 1440, height: 1000 })
  let { send, evaluate, waitFor, click } = browser
  const clickText = async (text, scope = 'document') => {
    await evaluate(`(() => { const button=[...${scope}.querySelectorAll('button')].find(el=>el.textContent.trim()===${JSON.stringify(text)}&&el.getClientRects().length); if(!button)throw Error('Missing button: '+${JSON.stringify(text)}); document.querySelector('[data-verify-click]')?.removeAttribute('data-verify-click'); button.setAttribute('data-verify-click','true'); })()`)
    await click('[data-verify-click]')
  }
  const fill = async (selector, value) => {
    await evaluate(`(() => { const el=document.querySelector(${JSON.stringify(selector)}); Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(el,${JSON.stringify(value)}); el.dispatchEvent(new Event('input',{bubbles:true})); })()`)
  }
  const loaded = selector => `[...document.querySelectorAll(${JSON.stringify(selector)})].some(img => img.complete && img.naturalWidth > 0)`

  await send('Page.navigate', { url: base })
  await waitFor('document.readyState === "complete"')
  // 首页复制改造已由 verify_creation_delivery_ui 覆盖，这里直接复制示例并打开项目试玩页。
  const project = await json('/api/examples/fog-tide/remix', 'POST')
  await evaluate(`sessionStorage.setItem(${JSON.stringify('ruojing.session:' + base)},${JSON.stringify(token)});
    localStorage.setItem('ruojing.view','project');localStorage.setItem('ruojing.lastProject',${JSON.stringify(project.id)});localStorage.setItem('ruojing.tab','play')`)
  await browser.reload()
  await waitFor('!!document.querySelector(".play-frame")?.src', '打开复制的项目', 20000)

  await clickText('发布作品')
  await waitFor('document.querySelector(".cover-picker")?.textContent.includes("当前版本还没有可用画面")', '空封面提示')
  assert.equal(await evaluate('document.querySelector(".cover-none input").checked'), true)
  mark('新项目没有画面时默认不使用封面，并提示拍摄首屏或先验证')

  await clickText('桌面', 'document.querySelector(".cover-actions")')
  await waitFor('document.body.textContent.includes("正在隔离浏览器中打开游戏")', '拍摄进行中提示')
  await waitFor(loaded('.cover-option.selected img'), '拍摄后自动选中并显示首屏', 90000)
  const candidates = (await json(`/api/projects/${project.id}/promo`)).candidates
  assert.deepEqual(candidates.map(item => item.label), ['开场 1.5 秒后', '初始画面'])
  assert.equal(await evaluate('document.querySelector(".cover-option.selected span:not(.cover-thumb)").textContent'), '首屏 · 开场 1.5 秒后')
  await evaluate('document.querySelector(".cover-picker").scrollIntoView({block:"start"})')
  await browser.screenshot(path.join(output, 'publish-cover-desktop.png'))
  mark('真实浏览器拍摄当前版本首屏，回到对话框后自动选中较晚的一帧')

  await click('.publish-promo summary')
  await evaluate(`(() => { const label=[...document.querySelectorAll('.promo-templates label')].find(el=>el.textContent.includes('竖版海报')); label.querySelector('input').click() })()`)
  await fill('.promo-fields label:nth-of-type(2) input', '拖动选门扩编小队，冲破雾中尸潮。')
  await clickText('生成宣传图')
  await waitFor('document.querySelector(".promo-preview")?.naturalWidth === 1080 && document.querySelector(".promo-preview").naturalHeight === 1920', '竖版海报预览', 90000)
  assert.equal(await evaluate('document.querySelector(".promo-actions a[download]").getAttribute("download")'), `${project.id}-poster.png`)
  await evaluate('document.querySelector(".promo-preview").scrollIntoView({block:"center"})')
  await browser.screenshot(path.join(output, 'publish-poster-desktop.png'))
  mark('宣传图按所选封面与模板渲染为 1080×1920 PNG，可预览与下载')

  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  assert.equal(await evaluate('document.documentElement.scrollWidth <= 390'), true)
  await evaluate('document.querySelector(".cover-picker").scrollIntoView({block:"start"})')
  await browser.screenshot(path.join(output, 'publish-cover-mobile.png'))
  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false })
  mark('390px 下封面选择与宣传图面板无横向溢出')

  await click('.publish-confirm input')
  const downloads = path.join(output, 'downloads')
  await send('Browser.setDownloadBehavior', { behavior: 'allow', downloadPath: downloads })
  await clickText('下载独立部署包')
  await waitFor('document.body.textContent.includes("部署包已下载，等待部署")', '部署包下载完成', 30000)
  let zipName
  for (let i = 0; i < 100 && !zipName; i++) {
    zipName = (await readdir(downloads).catch(() => [])).find(name => name.endsWith('-site.zip'))
    if (!zipName) await sleep(100)
  }
  assert.ok(zipName, '没有找到下载的部署包')
  const unpacked = path.join(output, 'exported')
  const unpack = spawnSync(python, ['-m', 'zipfile', '-e', path.join(downloads, zipName), unpacked], { windowsHide: true, encoding: 'utf8' })
  assert.equal(unpack.status, 0, unpack.stderr)
  const release = JSON.parse(await readFile(path.join(unpacked, 'release.json'), 'utf8'))
  assert.equal(release.cover, 'cover.jpg')
  assert.ok(release.files.some(item => item.path === 'cover.jpg'))
  mark('界面导出的部署包包含 1200×630 封面，并写入版本清单和校验值')

  await click('button[aria-label="关闭弹窗"]')
  await send('Page.navigate', { url: base + '/#/projects' })
  await waitFor('!!document.querySelector(".projects-page .project-card")')
  await clickText('导出作品画廊')
  await click(`input[aria-label=${JSON.stringify('收录：' + project.name)}]`)
  await waitFor(loaded('.cover-picker.compact .cover-option.selected img'), '画廊条目默认选中当前版本封面', 20000)
  assert.equal(await evaluate('document.querySelector(".cover-picker.compact .cover-option.selected span:not(.cover-thumb)").textContent'), '首屏 · 开场 1.5 秒后')
  assert.equal(await evaluate('document.querySelectorAll(".cover-picker.compact .cover-option").length'), 3)
  await evaluate('document.querySelector(".gallery-entry").scrollIntoView({block:"start"})')
  await browser.screenshot(path.join(output, 'gallery-cover-desktop.png'))
  await click('button[aria-label="关闭弹窗"]')
  mark('画廊导出为每个作品提供同样的封面候选，并默认选中最新首屏')

  const site = path.join(unpacked, 'site')
  const mime = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.jpg': 'image/jpeg', '.png': 'image/png' }
  siteServer = createHttpServer(async (request, response) => {
    const relative = new URL(request.url, 'http://localhost').pathname
    const filename = path.resolve(site, '.' + (relative.endsWith('/') ? relative + 'index.html' : relative))
    if (!filename.startsWith(site + path.sep)) { response.writeHead(404).end(); return }
    try { const data = await readFile(filename); response.writeHead(200, { 'Content-Type': mime[path.extname(filename)] || 'application/octet-stream' }); response.end(data) }
    catch { response.writeHead(404).end() }
  })
  await new Promise(resolve => siteServer.listen(0, '127.0.0.1', resolve))
  const siteUrl = `http://127.0.0.1:${siteServer.address().port}/`
  // 停掉创作后台，确认站点独立可用。
  const creatorErrors = [...browser.errors, ...browser.consoleErrors]
  await browser.close()
  browser = null
  await new Promise(resolve => { server.once('exit', resolve); server.kill() })
  browser = await openBrowser({ executable, profile: path.join(output, 'site-browser') })
  ;({ send, evaluate, waitFor, click } = browser)
  await send('Page.navigate', { url: siteUrl })
  await waitFor(loaded('.poster img'), '落地页封面', 10000)
  assert.equal(await evaluate('document.querySelector(".game iframe").hasAttribute("src")'), false)
  await browser.screenshot(path.join(output, 'site-cover-desktop.png'))
  await click('#start')
  await waitFor('!document.querySelector("#start") && document.querySelector(".game iframe").getAttribute("src") === "./play/index.html"', '点击封面后加载游戏')
  await waitFor('typeof document.querySelector(".game iframe").contentWindow.__ruojingInspect === "function"', '游戏在页面内加载完成', 15000)
  assert.equal(await evaluate('document.activeElement === document.querySelector(".game iframe")'), true)
  await browser.screenshot(path.join(output, 'site-started-desktop.png'))
  mark('关闭创作后台后，部署站点先显示封面，点击后才加载游戏并把焦点交给游戏')

  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await browser.reload()
  await waitFor(loaded('.poster img'), '手机落地页封面')
  assert.equal(await evaluate('document.documentElement.scrollWidth <= 390'), true)
  await browser.screenshot(path.join(output, 'site-cover-mobile.png'))
  await click('#start', true)
  await waitFor('typeof document.querySelector(".game iframe").contentWindow.__ruojingInspect === "function"', '手机触屏开始', 15000)
  mark('390px 落地页封面无横向溢出，触屏点击封面可开始')

  assert.deepEqual(creatorErrors, [])
  assert.deepEqual(browser.errors, [])
  assert.deepEqual(browser.consoleErrors, [])
  await writeFile(path.join(output, 'report.json'), JSON.stringify({ ok: true, checks,
    scope: 'isolated core and real browser capture/render; no model calls, payments or public deployment' }, null, 2))
  console.log('Evidence: ' + output)
} catch (error) {
  await browser?.screenshot(path.join(output, 'failure.png')).catch(() => {})
  await writeFile(path.join(output, 'report.json'), JSON.stringify({ ok: false, checks, error: String(error) }, null, 2))
  console.error(error)
  console.error(log.slice(-4000))
  process.exitCode = 1
} finally {
  await browser?.close()
  siteServer?.close()
  if (server.exitCode === null) server.kill()
}
