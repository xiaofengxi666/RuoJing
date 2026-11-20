// Real Edge acceptance of export choices, warnings, asset state and download/failure paths.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { cp, mkdir, readFile, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.resolve(process.env.RUOJING_DSL_DELIVERY_UI_OUTPUT || path.join(root, '.validation/dsl-delivery-p0-ui'))
const data = path.join(output, 'data')
await mkdir(data, { recursive: true })
await writeFile(path.join(data, 'settings.json'), JSON.stringify({ llm: { base_url: 'http://127.0.0.1:1/v1', api_key: 'isolated-fixture', model: 'isolated-fixture' } }))
const port = await new Promise(resolve => {
  const server = createServer()
  server.listen(0, '127.0.0.1', () => { const port = server.address().port; server.close(() => resolve(port)) })
})
const base = 'http://127.0.0.1:' + port
const token = 'isolated-dsl-delivery-token-0123456789'
const env = { ...process.env, RUOJING_HOME: data, RUOJING_AUTH_TOKEN: token, RUOJING_CREATOR_ORIGINS: base,
  RUOJING_WEB_DIST: path.join(root, 'web/dist'), RUOJING_DEVELOPMENT_FIXTURE: 'isolated-synthetic', PYTHONUTF8: '1' }
delete env.RUOJING_CREATOR_HOSTS
const child = spawn(process.env.RUOJING_PYTHON || path.join(root, '.venv/Scripts/python.exe'),
  ['-B', 'scripts/serve_development_acceptance.py', '--port', String(port)],
  { cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
let log = '', browser, passed = false
child.stdout.on('data', chunk => { log += chunk.toString() })
child.stderr.on('data', chunk => { log += chunk.toString() })
const checks = []
const mark = label => { checks.push(label); console.log('PASS: ' + label) }
const api = async (route, method = 'GET', body) => {
  const response = await fetch(base + route, { method, headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body) })
  assert.ok(response.ok, await response.clone().text())
  return response.json()
}
try {
  let ready = false
  for (let i = 0; i < 120; i++) {
    try { if ((await fetch(base + '/api/health')).ok) { ready = true; break } } catch { /* starting */ }
    if (child.exitCode !== null) throw Error(log)
    await sleep(100)
  }
  assert.ok(ready, log)
  const project = await api('/api/projects', 'POST', { name: 'DSL 交付验收', engine: 'dsl', dimension: '3d' })
  const game = path.join(data, 'projects', project.id, 'game')
  const fixture = path.resolve(process.env.RUOJING_DSL_DELIVERY_FIXTURE || path.join(root, '.validation/dsl-delivery-p0-portable/game'))
  await cp(path.join(fixture, 'assets'), path.join(game, 'assets'), { recursive: true })
  const source = await readFile(path.join(fixture, 'main.rj'), 'utf8')
  const current = await api('/api/projects/' + project.id + '/file?path=main.rj')
  await api('/api/projects/' + project.id + '/file?path=main.rj', 'PUT', { content: source, expected_revision: current.revision })
  browser = await openBrowser({ executable: process.argv[2] || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    profile: path.join(output, 'edge'), width: 1440, height: 1100 })
  const { evaluate, waitFor, click, send } = browser
  await send('Page.addScriptToEvaluateOnNewDocument', { source: "sessionStorage.setItem('ruojing.session:'+location.origin," + JSON.stringify(token)
    + ");localStorage.setItem('ruojing.lastProject'," + JSON.stringify(project.id)
    + ");localStorage.setItem('ruojing.view','project');localStorage.setItem('ruojing.tab','workspace')" })
  await send('Page.navigate', { url: base })
  await waitFor("!!document.querySelector('.workspace-panel select[aria-label=\"导出平台\"]')", 'export targets')
  const targets = await evaluate("[...document.querySelector('.workspace-panel select[aria-label=\"导出平台\"]').options].map(o=>o.value)")
  assert.deepEqual(targets, ['web', 'godot', 'cocos', 'unreal'])
  mark('四个导出目标可见')
  const exportNow = async () => {
    await evaluate("(()=>{const s=document.querySelector('.workspace-panel select[aria-label=\"导出平台\"]');s.value='unreal';s.dispatchEvent(new Event('change',{bubbles:true}));})()")
    await evaluate("[...document.querySelectorAll('.workspace-panel .panel-toolbar button')].find(b=>b.textContent.trim()==='导出').dataset.exportClick='1'")
    await click('[data-export-click]')
  }
  await exportNow()
  await waitFor("document.querySelector('.build-result.ok')?.innerText.includes('已生成，未验证')", 'portable export', 30000)
  await waitFor("document.querySelector('.build-diagnostics')?.innerText.includes('RJD4004')", 'compiler warning')
  assert.ok(await evaluate("document.querySelector('.build-diagnostics').innerText.includes('资产待导入')"))
  mark('成功导出保留降级警告和资产待导入状态')
  await click('.build-diagnostics .text-button')
  await waitFor("document.querySelector('.file-editor-head .ellipsis')?.textContent==='main.rj'", 'diagnostic source')
  await waitFor("!!document.querySelector('.monaco-editor, textarea.file-editor-input')", 'source editor')
  mark('诊断位置可打开对应源码文件')
  const download = await fetch(base + '/api/projects/' + project.id + '/artifact?path=build%2Funreal.zip', { headers: { Authorization: 'Bearer ' + token } })
  assert.equal(download.status, 200)
  const zip = Buffer.from(await download.arrayBuffer())
  assert.equal(zip.toString('ascii', 0, 2), 'PK')
  await writeFile(path.join(output, 'unreal.zip'), zip)
  mark('导出包可从界面对应链接下载')
  await browser.screenshot(path.join(output, 'desktop.png'))
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await waitFor("window.innerWidth===390", 'mobile size')
  await evaluate("document.querySelector('.build-diagnostics').scrollIntoView({block:'center'})")
  assert.ok(await evaluate("(()=>{const r=document.querySelector('.build-diagnostics').getBoundingClientRect();return r.left>=0&&r.right<=390})()"))
  await browser.screenshot(path.join(output, 'mobile.png'))
  mark('390px 下诊断与资产状态可见')
  const latest = await api('/api/projects/' + project.id + '/file?path=main.rj')
  await api('/api/projects/' + project.id + '/file?path=main.rj', 'PUT', { content: source.replace('assets/models/hero-v2.gltf', 'assets/missing.gltf'), expected_revision: latest.revision })
  await exportNow()
  await waitFor("document.querySelector('.build-result.bad .build-diagnostics')?.innerText.includes('RJD4005')", 'missing asset', 30000)
  mark('缺失资产明确显示失败与 RJD4005')
  passed = true
} finally {
  await writeFile(path.join(output, 'report.json'), JSON.stringify({ passed, checks, log: log.slice(-2000) }, null, 2))
  try { browser?.close() } catch { /* closed */ }
  child.kill()
  console.log('report: ' + path.join(output, 'report.json'))
}
