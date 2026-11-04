// Real UI against an isolated synthetic market. Does not log in or publish remotely.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdir, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', 'skill-market-ui-' + Date.now())
await mkdir(output, { recursive: true })
const port = await new Promise(resolve => {
  const server = createServer()
  server.listen(0, '127.0.0.1', () => { const port = server.address().port; server.close(() => resolve(port)) })
})
const base = 'http://127.0.0.1:' + port
const token = 'isolated-skill-market-ui-creator-token-0123456789'
const env = { ...process.env, RUOJING_HOME: path.join(output, 'data'), RUOJING_AUTH_TOKEN: token,
  RUOJING_CREATOR_ORIGINS: base, RUOJING_WEB_DIST: path.join(root, 'web/dist'), PYTHONUTF8: '1' }
delete env.RUOJING_CREATOR_HOSTS
const child = spawn(process.env.RUOJING_PYTHON || 'python', ['-B', 'scripts/serve_skill_market_acceptance.py', '--port', String(port)],
  { cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
let log = '', browser
child.stdout.on('data', chunk => { log += chunk.toString() })
child.stderr.on('data', chunk => { log += chunk.toString() })
const checks = []
const mark = label => { checks.push(label); console.log('PASS: ' + label) }
const api = async (route, method = 'GET', body) => {
  const response = await fetch(base + route, { method, headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' }, body: body === undefined ? undefined : JSON.stringify(body) })
  assert.ok(response.ok, await response.clone().text())
  return response.json()
}
try {
  for (let i = 0; i < 100; i++) {
    try { if ((await fetch(base + '/api/health')).ok) break } catch {}
    if (child.exitCode !== null) throw Error(log)
    await sleep(100)
  }
  await api('/api/skill-market/config', 'PUT', { base_url: 'https://isolated-market.example', api_key: '', oauth_provider: 'gitcode' })
  browser = await openBrowser({ executable: process.argv[2] || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe', profile: path.join(output, 'edge') })
  const { evaluate, waitFor, click, send } = browser
  const press = async text => {
    const expression = "[...document.querySelectorAll('button')].find(b=>b.textContent.trim()===" + JSON.stringify(text) + "&&!b.disabled)"
    await waitFor('!!(' + expression + ')', text)
    await evaluate("document.querySelector('[data-market-click]')?.removeAttribute('data-market-click');(" + expression + ").dataset.marketClick='1'")
    await click('[data-market-click]')
  }
  const fill = async (label, value) => {
    await evaluate("(() => { const field=[...document.querySelectorAll('.pref-field')].find(f=>f.querySelector('span')?.textContent===" + JSON.stringify(label) + "); const input=field?.querySelector('input,textarea,select'); if(!input)throw Error('Missing field'); const proto=input.tagName==='TEXTAREA'?HTMLTextAreaElement.prototype:input.tagName==='SELECT'?HTMLSelectElement.prototype:HTMLInputElement.prototype; Object.getOwnPropertyDescriptor(proto,'value').set.call(input," + JSON.stringify(value) + ");input.dispatchEvent(new Event(input.tagName==='SELECT'?'change':'input',{bubbles:true}));})()")
  }
  await send('Page.addScriptToEvaluateOnNewDocument', { source: "sessionStorage.setItem('ruojing.session:'+location.origin," + JSON.stringify(token) + ");localStorage.setItem('ruojing.view','skills')" })
  await send('Page.navigate', { url: base })
  await press('在线市场')
  await waitFor("document.querySelectorAll('.market-card').length===1", 'market list')
  assert.ok(await evaluate("document.body.innerText.includes('isolated-market.example')"))
  await browser.screenshot(path.join(output, 'market-desktop.png'))
  mark('在线市场显示隔离测试资产、来源与版本')
  await press('查看详情')
  await press('预览安装内容')
  await waitFor("!!document.querySelector('.market-preview pre')", 'package preview')
  assert.ok(await evaluate("document.querySelector('.market-preview').innerText.includes('references/checklist.md')"))
  await browser.screenshot(path.join(output, 'market-preview.png'))
  await press('确认安装')
  await waitFor("!document.querySelector('[role=dialog]')", 'installed')
  let installed = (await api('/api/skills')).find(item => item.marketplace)
  assert.equal(installed.enabled, false)
  assert.equal(installed.marketplace.version, '1.0.0')
  mark('预览指令和资料后安装，来源被记录且默认未启用')
  await api('/api/fixture/market-next-version', 'POST')
  await press('已安装')
  await press('检查更新')
  await waitFor("document.body.innerText.includes('市场当前版本：2.0.0')", 'update detected')
  await press('预览更新')
  await press('预览安装内容')
  await waitFor("document.querySelector('.market-preview pre')?.innerText.includes('2.0.0')", 'updated preview')
  await press('确认更新并停用')
  await waitFor("!document.querySelector('[role=dialog]')", 'updated')
  installed = (await api('/api/skills')).find(item => item.marketplace)
  assert.equal(installed.marketplace.version, '2.0.0')
  assert.equal(installed.enabled, false)
  mark('检查更新、预览与确认替换完整通过')
  await press('市场连接')
  await click('.market-connection details summary')
  await fill('用户访问令牌', 'isolated-synthetic-user-token')
  await press('保存并测试连接')
  await waitFor("document.body.innerText.includes('已连接账户：隔离测试用户')", 'account connected')
  await press('市场连接')
  await press('发现技能')
  await waitFor("document.querySelectorAll('.market-card').length===1", 'browse again')
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await sleep(250)
  assert.ok(await evaluate('document.documentElement.scrollWidth <= innerWidth + 1'), 'mobile layout')
  await browser.screenshot(path.join(output, 'market-mobile.png'))
  mark('用户令牌连接及 390px 手机布局通过')
  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false })
  await press('我的 Skill')
  await press('新建 Skill')
  await fill('技能名称', '隔离市场发布验收')
  await fill('简短描述', '仅用于隔离测试，不会发布到真实市场')
  await fill('执行指令', '检查游戏开始和重开。')
  await click('.skillhub-export summary')
  await fill('发布标识', 'synthetic-publication')
  await fill('作者署名', '隔离测试作者')
  // Accept only this isolated fixture's explicit publication confirmation.
  await evaluate('window.confirm = message => { window.__marketConfirmation = message; return true }')
  await press('发布到在线市场')
  await waitFor("document.querySelector('.skillhub-export')?.innerText.includes('市场已接收版本')", 'publication accepted')
  assert.ok((await evaluate('window.__marketConfirmation')).includes('isolated-market.example'))
  assert.equal((await api('/api/fixture/market-requests')).publications, 1)
  await browser.screenshot(path.join(output, 'market-publish.png'))
  mark('经目标与可见性确认后提交一次，显示接收结果而非宣称审核通过')
  assert.deepEqual(browser.errors, [])
  assert.deepEqual(browser.consoleErrors, [])
  mark('页面没有脚本异常或控制台错误')
  await writeFile(path.join(output, 'result.json'), JSON.stringify({ fixture: 'isolated synthetic market, no external publication', checks, output }, null, 2))
  console.log('Evidence: ' + output)
} finally {
  await browser?.close()
  child.kill()
  await writeFile(path.join(output, 'server.log'), log)
}
