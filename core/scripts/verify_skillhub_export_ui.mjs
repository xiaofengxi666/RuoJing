// Real browser + isolated Core; downloads a Skill ZIP without contacting a market or model.
// From core/ after building web/: node scripts/verify_skillhub_export_ui.mjs [Chromium path]
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', 'skillhub-browser-' + Date.now())
const downloads = path.join(output, 'downloads')
await mkdir(downloads, { recursive: true })
const port = await new Promise(resolve => {
  const server = createServer()
  server.listen(0, '127.0.0.1', () => { const value = server.address().port; server.close(() => resolve(value)) })
})
const base = `http://127.0.0.1:${port}`
const token = 'skillhub-acceptance-fixture-credential-0123456789'
const headers = { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' }
const env = { ...process.env, RUOJING_HOME: path.join(output, 'data'), RUOJING_AUTH_TOKEN: token,
  RUOJING_CREATOR_ORIGINS: base, RUOJING_CORE_URL: base, RUOJING_WEB_DIST: process.env.RUOJING_WEB_DIST || path.join(root, 'web/dist'), PYTHONIOENCODING: 'utf-8' }
delete env.RUOJING_CREATOR_HOSTS
const child = spawn(process.env.RUOJING_PYTHON || 'python', ['-B', '-m', 'uvicorn', 'ruojing.app:app', '--port', String(port)],
  { cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
let log = '', browser
child.stdout.on('data', data => { log += data.toString() })
child.stderr.on('data', data => { log += data.toString() })
const checks = []
const mark = message => { checks.push(message); console.log('PASS: ' + message) }
try {
  for (let i = 0; i < 100; i++) {
    try { if ((await fetch(base + '/api/health')).ok) break } catch {}
    if (child.exitCode !== null) throw Error(log)
    await sleep(100)
  }
  const fields = { name: '技能包导出验收', description: '检查开始和重开。', instructions: '验证开始、控制和重开。', roles: ['qa'], engines: ['web'], enabled: false, activation: 'on_demand' }
  const response = await fetch(base + '/api/skills', { method: 'POST', headers, body: JSON.stringify(fields) })
  assert.equal(response.status, 201, await response.clone().text())
  const original = await response.json()
  browser = await openBrowser({ executable: process.argv[2] || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe', profile: path.join(output, 'edge') })
  const { send, evaluate, waitFor, click } = browser
  const press = async text => {
    await waitFor(`[...document.querySelectorAll('button')].some(b => b.textContent.trim() === ${JSON.stringify(text)} && !b.disabled)`, text)
    await evaluate(`(() => { document.querySelector('[data-export-click]')?.removeAttribute('data-export-click'); [...document.querySelectorAll('button')].find(b => b.textContent.trim() === ${JSON.stringify(text)} && !b.disabled).dataset.exportClick='1' })()`)
    await click('[data-export-click]')
  }
  const fill = async (selector, value) => {
    await evaluate(`(() => { const input = document.querySelector(${JSON.stringify(selector)}); Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, ${JSON.stringify(value)}); input.dispatchEvent(new Event('input', { bubbles: true })) })()`)
  }
  await send('Browser.setDownloadBehavior', { behavior: 'allow', downloadPath: downloads })
  await send('Page.addScriptToEvaluateOnNewDocument', { source: `sessionStorage.setItem('ruojing.session:'+location.origin,${JSON.stringify(token)});localStorage.setItem('ruojing.view','skills')` })
  await send('Page.navigate', { url: base })
  await press('自定义')
  await waitFor(`document.querySelector('.skill-card h3')?.textContent === '技能包导出验收'`, '自定义 Skill 列表')
  await press('查看与编辑')
  await waitFor(`!!document.querySelector('.skillhub-export summary')`, '技能包导出入口')
  await evaluate("Promise.all(document.querySelector('.modal').getAnimations().map(animation => animation.finished))")
  await click('.skillhub-export summary')
  await waitFor("document.querySelector('.skillhub-export').open", '展开技能包导出表单')
  assert.ok(await evaluate(`document.querySelector('.skillhub-export button').disabled`))
  await fill('.skillhub-export input[placeholder="web-game-qa"]', 'web-game-qa')
  await fill('.skillhub-export input[placeholder="你的名字或团队名"]', '若境验收作者')
  await waitFor(`!document.querySelector('.skillhub-export button').disabled`, '发布信息校验')
  await fill('.skillhub-export input[placeholder="web-game-qa"]', '../invalid')
  await waitFor(`document.querySelector('.skillhub-export button').disabled`, '非法发布标识被拒绝')
  await fill('.skillhub-export input[placeholder="web-game-qa"]', 'web-game-qa')
  await press('下载 Skill ZIP')
  await waitFor(`document.querySelector('.skillhub-export [role="status"]')?.textContent.includes('web-game-qa-1.0.0.zip')`, '下载成功反馈')
  let zip
  for (let i = 0; i < 80; i++) {
    try { zip = await readFile(path.join(downloads, 'web-game-qa-1.0.0.zip')); break } catch { await sleep(100) }
  }
  assert.ok(zip && zip.length > 100)
  assert.equal(zip.subarray(0, 2).toString(), 'PK')
  mark('真实页面完成元数据校验与 Skill ZIP 下载')
  assert.deepEqual((await fetch(base + '/api/skills', { headers }).then(r => r.json())).find(s => s.id === original.id), original)
  mark('导出未修改已保存的 Skill、启用状态或版本')
  await browser.screenshot(path.join(output, 'skillhub-desktop.png'))
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await evaluate(`document.querySelector('.skillhub-export').scrollIntoView({block:'end'})`)
  await sleep(300)
  assert.ok(await evaluate(`document.documentElement.scrollWidth <= innerWidth + 1`))
  assert.ok(await evaluate(`[...document.querySelectorAll('.skillhub-export input, .skillhub-export button')].every(el => el.getBoundingClientRect().right <= innerWidth + 1)`))
  await browser.screenshot(path.join(output, 'skillhub-mobile.png'))
  mark('390px 手机视口下表单和下载按钮无横向溢出')
  await press('关闭')
  await press('若境内置')
  await press('查看指令')
  assert.equal(await evaluate(`!!document.querySelector('.skillhub-export')`), false)
  mark('内置/精选技能未出现不完整的包导出入口')
  assert.deepEqual(browser.errors, [])
  assert.deepEqual(browser.consoleErrors, [])
  await writeFile(path.join(output, 'result.json'), JSON.stringify({ checks, output }, null, 2))
  console.log('证据目录：' + output)
} finally {
  await browser?.close()
  child.kill()
}
