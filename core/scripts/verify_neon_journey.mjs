// Local Windows/Web acceptance for the Neon Breakout creation and release flow.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { mkdtemp, mkdir, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const args = new Map()
for (let index = 2; index < process.argv.length; index += 2) args.set(process.argv[index], process.argv[index + 1])
const executable = args.get('--browser') || process.env.RUOJING_BROWSER
assert.ok(executable, 'Pass --browser or set RUOJING_BROWSER')
const python = args.get('--python') || process.env.RUOJING_PYTHON || path.join(root, '.venv', 'Scripts', 'python.exe')
const output = path.resolve(args.get('--output') || await mkdtemp(path.join(tmpdir(), 'rj-neon-')))
await mkdir(output, { recursive: true })
const port = await new Promise(resolve => {
  const listener = createServer().listen(0, '127.0.0.1', () => {
    const address = listener.address()
    listener.close(() => resolve(address.port))
  })
})
const base = 'http://127.0.0.1:' + port
const core = spawn(python, ['-B', '-m', 'uvicorn', 'ruojing.app:app', '--host', '127.0.0.1', '--port', String(port)], {
  cwd: path.join(root, 'core'), windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'],
  env: { ...process.env, RUOJING_HOME: path.join(output, 'core'), RUOJING_WEB_DIST: path.join(root, 'web', 'dist'),
    RUOJING_AUTH_TOKEN: '', RUOJING_CREATOR_ORIGINS: base, RUOJING_CREATOR_HOSTS: '127.0.0.1,localhost',
    RUOJING_COMMUNITY_PUBLIC_URL: '', PYTHONIOENCODING: 'utf-8', PYTHONDONTWRITEBYTECODE: '1' },
})
let pair = '', stdout = '', token, author, player
const results = []
function mark(message) { results.push(message); console.log('PASS: ' + message) }
core.stdout.on('data', chunk => {
  if (pair) return
  stdout += chunk
  pair = stdout.match(/若境本机配对码（仅本次启动有效）：([-\w]{32})/u)?.[1] ?? ''
})
core.stderr.resume()
const call = async (route, method = 'GET', body) => {
  const response = await fetch(base + route, {
    method, headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  assert.ok(response.ok, method + ' ' + route + ' returned ' + response.status + ' ' + await response.clone().text())
  return response.json()
}
const clickText = async (browser, label, within = 'body') => {
  await browser.waitFor('Array.from(document.querySelectorAll(' + JSON.stringify(within + ' button:enabled') + ')).some(el=>el.innerText.trim()===' + JSON.stringify(label) + ')', label)
  await browser.evaluate('(() => {document.querySelector("[data-journey]")?.removeAttribute("data-journey");const el=[...document.querySelectorAll(' + JSON.stringify(within + ' button:enabled') + ')].find(el=>el.innerText.trim()===' + JSON.stringify(label) + ');el.dataset.journey="1";})()')
  await browser.click('[data-journey]')
}
const inputText = async (browser, selector, value) => {
  await browser.evaluate('(() => {const el=document.querySelector(' + JSON.stringify(selector) + ');const proto=Object.getPrototypeOf(el);Object.getOwnPropertyDescriptor(proto,"value").set.call(el,' + JSON.stringify(value) + ');el.dispatchEvent(new Event("input",{bubbles:true}));})()')
}
const viewport = async (browser, mobile) => {
  await browser.send('Emulation.setDeviceMetricsOverride', { width: mobile ? 390 : 1440, height: mobile ? 844 : 900, deviceScaleFactor: 1, mobile })
  await browser.send('Emulation.setTouchEmulationEnabled', { enabled: mobile, maxTouchPoints: 1 })
}
const launch = async (url, speed, mobile = false) => {
  await viewport(player, mobile)
  await player.send('Page.navigate', { url })
  await player.waitFor('window.__ruojingInspect?.().phase==="menu"', 'game menu')
  await player.click('#start', mobile)
  await player.waitFor('window.__ruojingInspect?.().phase==="playing"', 'game responds to start')
  if (mobile) {
    await player.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x: 180, y: 660 }] })
    await player.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] })
  } else {
    const key = { key: ' ', code: 'Space', windowsVirtualKeyCode: 32 }
    await player.send('Input.dispatchKeyEvent', { type: 'keyDown', ...key })
    await player.send('Input.dispatchKeyEvent', { type: 'keyUp', ...key })
  }
  await player.waitFor('window.__ruojingInspect?.().ball.speed===' + speed, 'observed launch speed ' + speed)
}

try {
  for (let index = 0; index < 120 && !pair; index++) await sleep(100)
  assert.ok(pair, 'Isolated Core did not print a pairing code')
  author = await openBrowser({ executable, profile: path.join(output, 'author'), width: 1440, height: 900 })
  const preview = () => author.evaluate('document.querySelector("iframe.play-frame")?.src')
  await author.send('Page.navigate', { url: base })
  await author.waitFor('!!document.querySelector("#pair-code:enabled")', 'pairing page')
  await author.click('#pair-code')
  await author.send('Input.insertText', { text: pair })
  await clickText(author, '连接', '.access-gate')
  await author.waitFor('!!document.querySelector("[aria-label*=霓虹打砖块]")', 'first play entry')
  token = await author.evaluate('sessionStorage.getItem(' + JSON.stringify('ruojing.session:' + base) + ')')
  assert.equal((await call('/api/projects')).length, 0)
  assert.equal(await author.evaluate('!!document.querySelector(".first-run-modal")'), false)
  await viewport(author, true)
  await author.waitFor('innerWidth===390', '390px home')
  assert.ok(await author.evaluate('(() => {const r=document.querySelector(".example-card").getBoundingClientRect();return r.top>=0&&r.bottom<innerHeight&&r.right<=innerWidth;})()'))
  await author.screenshot(path.join(output, 'home-mobile.png'))
  await viewport(author, false)
  await author.screenshot(path.join(output, 'home-desktop.png'))

  const prompt = '制作一个使用键盘与手机触屏的迷你游戏'
  await inputText(author, '#home-idea', prompt)
  await author.waitFor('!!document.querySelector(".creation-start:enabled")', 'home creation enabled')
  await author.click('.creation-start')
  await author.waitFor('!!document.querySelector(".first-run-modal") && document.body.innerText.includes("连接创作模型")', 'model prompt on demand')
  await clickText(author, '稍后设置', '.first-run-modal')
  assert.equal(await author.evaluate('document.querySelector("#home-idea").value'), prompt)
  assert.equal((await call('/api/projects')).length, 0)
  mark('新配置直接进入首页，首次创作才提示连接模型，并保留原需求')

  const example = '[aria-label="立即试玩「霓虹打砖块」"]'
  await author.click(example)
  await author.waitFor('!!document.querySelector("iframe[title*=模板试玩]")', 'example iframe')
  player = await openBrowser({ executable, profile: path.join(output, 'player'), width: 1440, height: 900 })
  await launch(await author.evaluate('document.querySelector("iframe[title*=模板试玩]").src'), 410)
  assert.equal((await call('/api/projects')).length, 0)
  await clickText(author, '复制这个游戏', '[role=dialog]')
  await author.waitFor('!!document.querySelector("iframe.play-frame")', 'copied project preview')
  const projects = await call('/api/projects')
  assert.equal(projects.length, 1)
  const project = '/api/projects/' + projects[0].id
  const tuning = () => call(project + '/example-tuning')
  mark('无模型配置实际开局和发球，试玩不创建项目，复制只创建一个副本')

  await clickText(author, '调参数')
  await author.waitFor('document.querySelector(".ball-speed-field input")?.value==="410"', 'default ball speed')
  await inputText(author, '.ball-speed-field input', '701')
  await author.waitFor('document.querySelector(".ball-speed-panel [role=alert]")?.innerText.includes("700")', 'out-of-range feedback')
  await inputText(author, '.ball-speed-field input', '328')
  await clickText(author, '预览改动')
  await author.waitFor('document.body.innerText.includes("正在试玩未保存的 328")', 'draft ball speed')
  await launch(await preview(), 328)
  assert.equal((await tuning()).speed, 410)
  await clickText(author, '保存球速')
  await author.waitFor('document.body.innerText.includes("已保存球速") && !document.body.innerText.includes("未保存的调参预览")', 'saved ball speed')
  await author.send('Page.reload')
  await author.waitFor('!!document.querySelector("iframe.play-frame")', 'reloaded preview')
  await launch(await preview(), 328, true)
  await clickText(author, '调参数')
  await clickText(author, '撤销球速改动')
  await author.waitFor('document.body.innerText.includes("已撤销球速改动") && document.querySelector(".ball-speed-field input")?.value==="410"', 'undo ball speed')
  assert.equal((await tuning()).speed, 410)
  await author.waitFor('!document.body.innerText.includes("已有新版本，当前试玩进度保持不变")', 'restored preview')
  await launch(await preview(), 410)
  await inputText(author, '.ball-speed-field input', '328')
  await clickText(author, '保存球速')
  await author.waitFor('document.body.innerText.includes("已保存球速")', 'restore tuned candidate')
  await author.screenshot(path.join(output, 'tuning.png'))
  mark('预览、保存、刷新、越界提示和撤销均已实际验收，实测球速 410 → 328 → 410 px/s')

  const runRegression = async () => {
    await clickText(author, '运行回归', '.play-panel')
    await clickText(author, '运行回归', '[role=dialog]')
    await author.waitFor('!document.body.innerText.includes("正在重放") && !!document.querySelector("[aria-label=最近一次回归]")', 'playtest evidence', 150000)
    return (await call(project + '/playtest-regression')).report
  }
  const report = await runRegression()
  assert.equal(report.revision, (await tuning()).current_revision)
  assert.equal(report.results.length, 2)
  assert.ok(report.results.every(row => row.status === 'passed' && row.evidence.checks.length >= 5),
    JSON.stringify(report.results.map(row => [row.name, row.device, row.status, row.detail])))
  const totalChecks = report.results.reduce((total, row) => total + row.evidence.checks.length, 0)
  await author.screenshot(path.join(output, 'regression.png'))
  await clickText(author, '关闭', '[role=dialog]')

  const source = project + '/file?path=src%2Frules.js'
  const original = await call(source)
  const broken = original.content.replace(/^      score: 0,\r?\n/m, '')
  assert.notEqual(original.content, broken)
  const damaged = await call(source, 'PUT', { content: broken, expected_revision: original.revision })
  await author.waitFor('document.body.innerText.includes("玩法回归已过期")', 'old regression is stale')
  const failed = await runRegression()
  assert.ok(failed.results.every(row => row.status === 'failed' && row.evidence?.checks.some(check => !check.passed && check.area === 'restart')),
    JSON.stringify(failed.results.map(row => [row.name, row.device, row.status, row.detail])))
  await author.waitFor('document.body.innerText.includes("按回归结果生成修复草稿")', 'repair action')
  await clickText(author, '关闭', '[role=dialog]')
  await call(source, 'PUT', { content: original.content, expected_revision: damaged.revision })
  const recovered = await runRegression()
  assert.ok(recovered.results.every(row => row.status === 'passed'))
  await clickText(author, '关闭', '[role=dialog]')
  mark(`双端 ${totalChecks} 项断言通过，重开未清分会使旧报告过期并定位到重开断言，恢复后复验通过`)

  await clickText(author, '发布作品')
  await author.waitFor(`document.querySelector('[role=dialog]')?.innerText.includes('玩法回归通过 · ${totalChecks} 项断言')`, 'publication regression summary')
  await clickText(author, '发布到社区', '[role=dialog]')
  await author.waitFor('!!document.querySelector(".community-publish-form .publish-confirm input:enabled")', 'community form')
  await author.click('.community-publish-form .publish-confirm input')
  await clickText(author, '发布作品', '.community-publish-form')
  await author.waitFor('document.querySelector(".published-release")?.innerText.includes("本机可访问")', 'published link and access state')
  await author.waitFor('Boolean(document.querySelector(".published-release-url")?.href)', 'published link is ready')
  const url = await author.evaluate('document.querySelector(".published-release-url").href')
  assert.match(url, /\/releases\/rel_[a-f0-9]+\/$/)
  const publicPage = await fetch(url)
  assert.equal(publicPage.status, 200)
  const trialConfig = await fetch(new URL('./play/src/config.js', publicPage.url))
  assert.match(await trialConfig.text(), /TRIAL = true/)
  await launch(new URL('./play/index.html', publicPage.url).href, 328, true)
  await author.screenshot(path.join(output, 'publication.png'))
  mark('发布入口显示相同回归结果，固定试玩链接可匿名打开，手机触屏实际发球')

  assert.equal(author.errors.length, 0)
  assert.equal(player.errors.length, 0)
  await writeFile(path.join(output, 'neon-journey-report.json'), JSON.stringify({ passed: true, results, regression: recovered }, null, 2))
  console.log(output)
} finally {
  await Promise.all([author?.close(), player?.close()])
  if (core.exitCode === null) {
    if (process.platform === 'win32') {
      const stop = spawn('taskkill', ['/PID', String(core.pid), '/T', '/F'], { windowsHide: true, stdio: 'ignore' })
      await once(stop, 'exit')
    } else core.kill()
  }
}
