// Isolated UI acceptance: no model calls, SDK installation, device installation or IDE launches.
// Build web/ first, then: node core/scripts/verify_local_toolchains_ui.mjs [Chromium executable]
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdir, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', 'local-toolchains-ui-' + Date.now())
await mkdir(output, { recursive: true })
const port = await new Promise(resolve => {
  const server = createServer()
  server.listen(0, '127.0.0.1', () => { const port = server.address().port; server.close(() => resolve(port)) })
})
const base = `http://127.0.0.1:${port}`, token = 'toolchain-ui-fixture-01234567890123456789'
const headers = { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' }
const env = { ...process.env, RUOJING_HOME: path.join(output, 'data'), RUOJING_AUTH_TOKEN: token,
  RUOJING_CREATOR_ORIGINS: base, RUOJING_WEB_DIST: path.join(root, 'web/dist'), PYTHONIOENCODING: 'utf-8' }
delete env.RUOJING_CREATOR_HOSTS
const child = spawn('python', ['-B', '-m', 'uvicorn', 'ruojing.app:app', '--port', String(port)],
  { cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
let serverLog = '', browser
child.stdout.on('data', data => { serverLog += data.toString() })
child.stderr.on('data', data => { serverLog += data.toString() })
const request = async (url, body) => {
  const response = await fetch(base + url, { headers, method: body ? 'POST' : 'GET', body: body ? JSON.stringify(body) : undefined })
  assert.ok(response.ok, await response.clone().text())
  return response.json()
}
const checks = []
try {
  for (let i = 0; i < 80; i++) {
    try { await request('/api/health'); break } catch { await sleep(150) }
  }
  const projects = []
  for (const engine of ['wechat', 'android']) {
    projects.push(await request('/api/projects', { name: engine === 'wechat' ? '微信工具链验证' : 'Android 工具链验证', engine, dimension: '2d' }))
  }
  browser = await openBrowser({ executable: process.argv[2] || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    profile: path.join(output, 'browser') })
  const { send, evaluate, waitFor } = browser
  await send('Page.addScriptToEvaluateOnNewDocument', { source: `sessionStorage.setItem('ruojing.session:'+location.origin,${JSON.stringify(token)})` })
  await send('Page.navigate', { url: base })
  await evaluate(`localStorage.setItem('ruojing.view','settings');localStorage.setItem('ruojing.settingsTab','engines')`)
  await send('Page.navigate', { url: base })
  await waitFor(`document.body.innerText.includes('微信与 Android 开发环境') && document.body.innerText.includes('官方安装说明')`, '平台环境配置与安装入口')
  await evaluate(`Array.from(document.querySelectorAll('h2,h3')).find(el => el.textContent.includes('微信与 Android')).scrollIntoView({block:'start'})`)
  await browser.screenshot(path.join(output, 'settings-desktop.png'))
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  assert.ok(await evaluate('document.documentElement.scrollWidth <= innerWidth + 1'), 'settings mobile overflow')
  await browser.screenshot(path.join(output, 'settings-mobile.png'))
  if (await evaluate(`!!document.querySelector('.settings-dirty-dot')`)) {
    await evaluate(`Array.from(document.querySelectorAll('button')).find(button => button.textContent.includes('保存设置')).click()`)
    await waitFor(`!document.querySelector('.settings-dirty-dot') && document.body.innerText.includes('设置已保存并生效')`, '保存自动检测路径')
  }
  checks.push('桌面/移动设置页显示平台路径、缺失组件和官方安装入口，无横向溢出')
  for (const project of projects) {
    await evaluate(`localStorage.setItem('ruojing.view','project');localStorage.setItem('ruojing.lastProject',${JSON.stringify(project.id)});localStorage.setItem('ruojing.tab','workspace')`)
    await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false })
    await send('Page.navigate', { url: base })
    await waitFor(`document.querySelector('.workspace-panel')?.innerText.includes('检测环境')`, '平台工程工具栏')
    assert.ok(await evaluate(`document.querySelector('.workspace-panel').innerText.includes('打开开发工具')`))
    assert.equal(await evaluate(`document.querySelector('.workspace-panel').innerText.includes('导出 Web 版本')`), false)
    await evaluate(`(() => {const select=document.querySelector('.workspace-panel select');select.value='source';select.dispatchEvent(new Event('change',{bubbles:true}));})()`)
    await evaluate(`Array.from(document.querySelectorAll('.workspace-panel .panel-toolbar button')).find(b => b.textContent.trim()==='导出').click()`)
    await waitFor(`document.querySelector('.build-result.ok')?.innerText.includes('源码已打包')`, '源码导出而非运行验收')
    await browser.screenshot(path.join(output, project.engine + '-workspace.png'))
    await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
    assert.ok(await evaluate('document.documentElement.scrollWidth <= innerWidth + 1'), 'workspace mobile overflow')
    const status = (await request('/api/capabilities/status')).capabilities.find(row => row.id === 'engine.' + project.engine)
    assert.equal(status.last_execution.operation, 'export')
    assert.equal(status.executions.some(row => row.operation === 'run'), false)
    checks.push(project.engine + ' 工程工具栏和源码下载正常，未将导出标为运行通过')
  }
  assert.deepEqual(browser.errors, [])
  assert.deepEqual(browser.consoleErrors, [])
  await writeFile(path.join(output, 'result.json'), JSON.stringify({ checks, output }, null, 2))
  console.log(JSON.stringify({ checks, output }, null, 2))
} finally {
  await browser?.close()
  child.kill()
  await writeFile(path.join(output, 'server.log'), serverLog)
}
