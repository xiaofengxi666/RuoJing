// Opt-in, isolated Web/Windows delivery and settings UI acceptance; no model/API keys required.
// Run after building web/: node core/scripts/verify_capabilities_ui.mjs [Chromium executable]
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import { createServer as httpServer } from 'node:http'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', 'aot-capabilities-' + Date.now())
await mkdir(output, { recursive: true })
const port = await new Promise(resolve => {
  const server = createServer()
  server.listen(0, '127.0.0.1', () => { const value = server.address().port; server.close(() => resolve(value)) })
})
const base = `http://127.0.0.1:${port}`
const token = 'capabilities-local-fixture-01234567890123456789'
const headers = { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' }
const env = { ...process.env, RUOJING_HOME: path.join(output, 'data'), RUOJING_AUTH_TOKEN: token,
  RUOJING_CREATOR_ORIGINS: base, RUOJING_WEB_DIST: path.join(root, 'web/dist'), PYTHONIOENCODING: 'utf-8' }
delete env.RUOJING_CREATOR_HOSTS
const child = spawn(process.env.RUOJING_PYTHON || 'python', ['-B', '-m', 'uvicorn', 'ruojing.app:app', '--port', String(port)],
  { cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
let log = '', browser, staticServer
child.stdout.on('data', data => { log += data.toString() })
child.stderr.on('data', data => { log += data.toString() })
const request = async (url, body) => {
  const response = await fetch(base + url, { headers, method: body ? 'POST' : 'GET', body: body ? JSON.stringify(body) : undefined })
  assert.ok(response.ok, await response.clone().text())
  return response.json()
}
const checks = [], builds = []
const mark = message => { checks.push(message); console.log('PASS: ' + message) }
const python = async (args) => {
  const process = spawn(env.RUOJING_PYTHON || 'python', args, { cwd: root, env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
  let output = ''
  process.stdout.on('data', data => { output += data.toString() })
  process.stderr.on('data', data => { output += data.toString() })
  const timer = setTimeout(() => process.kill(), 60_000)
  try {
    await new Promise((resolve, reject) => {
      process.on('error', reject)
      process.on('exit', code => code === 0 ? resolve() : reject(Error(output || `Python exited ${code}`)))
    })
    return output
  } finally { clearTimeout(timer) }
}
try {
  for (let i = 0; i < 100; i++) {
    try { if ((await fetch(base + '/api/health')).ok) break } catch {}
    if (child.exitCode !== null) throw Error(log)
    await sleep(100)
  }
  const initial = await request('/api/capabilities/status')
  assert.ok(initial.capabilities.every(item => item.last_execution === null))
  assert.equal(initial.capabilities.find(item => item.id === 'llm').connection, 'unknown')
  const project = await request('/api/projects', { name: 'AOT 双平台验收', engine: 'aot', dimension: '2d' })
  for (const action of ['validate', 'run']) {
    const result = await request(`/api/projects/${project.id}/build`, { action })
    assert.ok(result.ok, result.log)
    builds.push(result)
  }
  assert.match(builds[1].log, /确定性状态一致/)
  assert.ok(builds[1].artifacts.includes('build/windows/game.exe'))
  assert.ok(builds[1].artifacts.includes('build/windows/window-smoke.bmp'))
  mark('真实 Cargo 编译、Windows EXE、WASM 状态一致性和浏览器初始化通过')
  const failed = await request(`/api/projects/${project.id}/build`, { action: 'export', target: 'android' })
  assert.equal(failed.error_code, 'AOT_UNSUPPORTED_TARGET')
  const observed = await request('/api/capabilities/status')
  const aot = observed.capabilities.find(item => item.id === 'engine.aot')
  assert.equal(aot.last_execution.status, 'failed')
  assert.equal(aot.last_execution.target, 'android')
  assert.ok(aot.executions.some(item => item.operation === 'run' && item.status === 'succeeded'))
  mark('不支持的导出目标明确失败，成功运行记录与失败导出记录分别保存')

  browser = await openBrowser({ executable: process.argv[2] || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    profile: path.join(output, 'edge') })
  const { send, evaluate, waitFor } = browser
  const settingsScript = await send('Page.addScriptToEvaluateOnNewDocument', { source: `sessionStorage.setItem('ruojing.session:'+location.origin,${JSON.stringify(token)});localStorage.setItem('ruojing.view','settings');localStorage.setItem('ruojing.settingsTab','overview')` })
  await send('Page.navigate', { url: base })
  await waitFor(`document.querySelector('.capability-status-table')?.innerText.includes('AOT_UNSUPPORTED_TARGET')`, '真实状态页展示失败结果')
  await evaluate(`document.querySelector('.capability-status-table').scrollIntoView({block:'start'})`)
  await browser.screenshot(path.join(output, 'capabilities-desktop.png'))
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await evaluate(`document.querySelector('.capability-status-table').scrollIntoView({block:'start'})`)
  assert.ok(await evaluate(`document.documentElement.scrollWidth <= innerWidth + 1`), 'mobile page overflow')
  await browser.screenshot(path.join(output, 'capabilities-mobile.png'))
  const after = await request('/api/capabilities/status')
  assert.equal(after.capabilities.find(item => item.id === 'llm').last_execution, null)
  assert.ok(after.capabilities.filter(item => ['image', 'model3d'].includes(item.kind)).every(item => item.last_execution === null))
  mark('桌面与手机状态页可显示四类边界，读取未触发模型或素材生成')

  await send('Page.removeScriptToEvaluateOnNewDocument', { identifier: settingsScript.identifier })
  await evaluate(`localStorage.setItem('ruojing.view','project');localStorage.setItem('ruojing.lastProject',${JSON.stringify(project.id)});localStorage.setItem('ruojing.tab','workspace')`)
  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false })
  await send('Page.navigate', { url: base })
  await waitFor(`!!document.querySelector('.workspace-panel select[aria-label="导出平台"]')`, '工程页导出平台选择')
  await evaluate(`(() => {const select=document.querySelector('.workspace-panel select');select.value='windows';select.dispatchEvent(new Event('change',{bubbles:true}));})()`)
  await evaluate(`Array.from(document.querySelectorAll('.workspace-panel .panel-toolbar button')).find(button=>button.textContent.trim()==='导出').click()`)
  await waitFor(`document.querySelector('.build-result.ok')?.innerText.includes('build/windows/game.exe')`, 'Windows 窗口版导出成功', 60000)
  await browser.screenshot(path.join(output, 'aot-windows-export.png'))
  mark('工程页选择 Windows 原生窗口并导出，显示正确平台与下载入口')
  const standalone = path.join(output, 'standalone')
  await mkdir(standalone, { recursive: true })
  const nativeDownload = await fetch(base + `/api/projects/${project.id}/artifact?path=build/windows/game.exe`, { headers })
  assert.ok(nativeDownload.ok)
  const exe = path.join(standalone, 'game.exe')
  await writeFile(exe, Buffer.from(await nativeDownload.arrayBuffer()))
  await python(['core/scripts/verify_aot_windows.py', exe, path.join(output, 'windows-interactive')])
  mark('下载后的 EXE 在仅系统 PATH 下正常打开窗口，输入、计分、暂停、重开、缩放、失焦与关闭通过')
  await request(`/api/projects/${project.id}/build`, { action: 'export', target: 'web' })
  const webDownload = await fetch(base + `/api/projects/${project.id}/artifact?path=build/web/index.html`, { headers })
  assert.ok(webDownload.ok)
  const archive = path.join(standalone, 'web.zip'), webRoot = path.join(standalone, 'web')
  await writeFile(archive, Buffer.from(await webDownload.arrayBuffer()))
  await python(['-c', 'import sys,zipfile; z=zipfile.ZipFile(sys.argv[1]); assert set(z.namelist()) == {"index.html","main.js","style.css","game.wasm"}, z.namelist(); z.extractall(sys.argv[2])', archive, webRoot])
  staticServer = httpServer(async (req, res) => {
    const name = req.url.split('?')[0] === '/' ? 'index.html' : req.url.split('?')[0].slice(1)
    if (!['index.html', 'main.js', 'style.css', 'game.wasm'].includes(name)) { res.writeHead(404); res.end(); return }
    res.setHeader('Content-Type', {html:'text/html; charset=utf-8',js:'text/javascript',css:'text/css',wasm:'application/wasm'}[name.split('.').at(-1)])
    res.end(await readFile(path.join(webRoot, name)))
  })
  await new Promise(resolve => staticServer.listen(0, '127.0.0.1', resolve))

  await send('Emulation.setDeviceMetricsOverride', { width: 1000, height: 750, deviceScaleFactor: 1, mobile: false })
  await send('Page.navigate', { url: `http://127.0.0.1:${staticServer.address().port}/` })
  await waitFor(`typeof window.__ruojingInspect === 'function' && window.__ruojingInspect().ready`, 'WASM 游戏就绪')
  const before = await evaluate('window.__ruojingInspect()')
  await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'ArrowRight', code: 'ArrowRight', windowsVirtualKeyCode: 39 })
  await sleep(650)
  await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'ArrowRight', code: 'ArrowRight', windowsVirtualKeyCode: 39 })
  const moved = await evaluate('window.__ruojingInspect()')
  assert.ok(moved.player.x > before.player.x && moved.score > before.score && moved.ticks > before.ticks)
  await browser.screenshot(path.join(output, 'aot-web-input.png'))
  mark('浏览器真实方向键输入经桥接推进 Rust 核心并完成计分')
  await browser.click('#pause')
  const paused = await evaluate('window.__ruojingInspect()')
  assert.ok(paused.paused)
  await sleep(150)
  assert.equal((await evaluate('window.__ruojingInspect()')).ticks, paused.ticks)
  await browser.click('#restart')
  const restarted = await evaluate('window.__ruojingInspect()')
  assert.equal(restarted.score, 0)
  assert.deepEqual(restarted.player, { x: 80, y: 180 })
  await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'ArrowLeft', code: 'ArrowLeft', windowsVirtualKeyCode: 37 })
  await sleep(450)
  await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'ArrowLeft', code: 'ArrowLeft', windowsVirtualKeyCode: 37 })
  assert.equal((await evaluate('window.__ruojingInspect()')).player.x, 16)
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await browser.click('#restart', true)
  await browser.click('#game', true)
  assert.equal(await evaluate('document.documentElement.scrollWidth <= innerWidth + 1'), true)
  await browser.screenshot(path.join(output, 'aot-web-mobile.png'))
  mark('下载解压后的 Web 包独立运行，暂停、重开、边界碰撞及手机控制按钮通过')
  assert.deepEqual(browser.errors, [])
  assert.deepEqual(browser.consoleErrors, [])
  await writeFile(path.join(output, 'result.json'), JSON.stringify({ checks, project_id: project.id, builds, failure: failed,
    interaction: { before, after: moved }, capabilities: after, output }, null, 2))
  console.log('证据目录：' + output)
} finally {
  await writeFile(path.join(output, 'server.log'), log)
  await browser?.close()
  staticServer?.close()
  child.kill()
}
