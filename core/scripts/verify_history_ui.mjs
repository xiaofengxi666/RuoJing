// Production UI + authenticated API, seeded acceptance metadata, no model/network payments.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', 'history-browser-' + Date.now())
await mkdir(output, { recursive: true })
const port = await new Promise(resolve => { const server = createServer(); server.listen(0, '127.0.0.1', () => {
  const value = server.address().port; server.close(() => resolve(value))
}) })
const base = `http://127.0.0.1:${port}`
const token = 'history-local-ui-fixture-only-0123456789abcdef'
const env = { ...process.env, RUOJING_AUTH_TOKEN: token, RUOJING_CREATOR_ORIGINS: base,
  RUOJING_WEB_DIST: process.env.RUOJING_WEB_DIST || path.join(root, 'web/dist'), PYTHONIOENCODING: 'utf-8', PYTHONDONTWRITEBYTECODE: '1' }
delete env.RUOJING_CREATOR_HOSTS
const server = spawn(process.env.RUOJING_PYTHON || 'python', ['-B', 'scripts/serve_history_acceptance.py',
  '--output', path.join(output, 'data'), '--port', String(port)], { cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
let serverLog = '', browser
server.stdout.on('data', chunk => { serverLog += chunk.toString() })
server.stderr.on('data', chunk => { serverLog += chunk.toString() })
const checks = []
const mark = label => { checks.push(label); console.log('PASS: ' + label) }
const json = async (url, method = 'GET', body) => {
  const response = await fetch(base + url, { method, headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' }, body: body ? JSON.stringify(body) : undefined })
  assert.ok(response.ok, await response.clone().text())
  return response.json()
}
try {
  let ready = false
  for (let i = 0; i < 300; i++) {
    try { ready = (await fetch(base + '/api/health')).ok } catch {}
    if (ready) break
    if (server.exitCode !== null) throw Error(serverLog)
    await sleep(150)
  }
  assert.ok(ready, serverLog)
  const manifest = JSON.parse(await readFile(path.join(output, 'data/manifest.json'), 'utf8'))
  browser = await openBrowser({ executable: process.env.RUOJING_BROWSER, profile: path.join(output, 'chrome'), width: 1440, height: 1080 })
  const { send, evaluate, waitFor, click } = browser
  await send('Page.navigate', { url: base })
  await waitFor('document.readyState === "complete"')
  await evaluate(`sessionStorage.setItem(${JSON.stringify('ruojing.session:' + base)},${JSON.stringify(token)});localStorage.setItem('ruojing.view','project');localStorage.setItem('ruojing.tab','history');localStorage.setItem('ruojing.lastProject',${JSON.stringify(manifest.project_id)})`)
  await send('Page.reload')
  await waitFor('document.querySelectorAll(".version-card").length === 3')
  const url = `/api/projects/${manifest.project_id}`
  assert.equal((await fetch(base + url + '/versions')).status, 401)
  await evaluate(`[...document.querySelectorAll('.version-card')].find(el=>el.innerText.includes('中文棋盘')).click()`)
  await waitFor(`document.querySelector('.version-detail')?.innerText.includes('恢复到已验收版本')`)
  await click('.version-changes summary')
  assert.match(await evaluate(`document.querySelector('.version-changes pre').textContent`), /中文界面/)
  assert.match(await evaluate(`document.querySelector('.version-detail').textContent`), /对应版本校验通过/)
  await browser.screenshot(path.join(output, 'history-desktop.png'))
  mark('authenticated history, per-round diff and version-bound acceptance details render')
  await click('.baseline-editor summary')
  const choose = (field, index) => evaluate(`(() => { const select = document.querySelectorAll('.baseline-editor select')[${field}]; select.selectedIndex = ${index}; select.dispatchEvent(new Event('change', {bubbles:true})); })()`)
  await choose(0, 1)
  await waitFor(`document.querySelector('.baseline-editor ol')?.textContent.includes('重开归零')`)
  await click('.baseline-editor button[type=submit]')
  await waitFor(`document.querySelector('.project-baselines summary').textContent.includes('1 条')`)
  const original = (await json(url + '/playtest-baselines')).items[0]
  assert.equal(original.scenario.device, 'desktop')
  await choose(0, 2)
  await choose(1, 1)
  await waitFor(`document.querySelector('.baseline-editor button[type=submit]')?.textContent.includes('确认替换')`)
  await click('.baseline-editor button[type=submit]')
  await waitFor(`document.querySelector('.project-baselines').textContent.includes('修订 2')`)
  const replaced = (await json(url + '/playtest-baselines')).items
  assert.equal(replaced.length, 1)
  assert.equal(replaced[0].id, original.id)
  assert.equal(replaced[0].scenario.device, 'mobile')
  assert.equal(await evaluate(`document.querySelector('[aria-label="本版本基线重放"]') === null`), true)
  mark('creator pins desktop inputs and explicitly replaces them with mobile inputs; the source snapshot is unchanged')
  await waitFor('!!document.querySelector(".version-detail > button:not(:disabled)")')
  await click('.baseline-editor summary')
  await click('.version-detail > button')
  await waitFor('!!document.querySelector(".restore-confirm")')
  await click('.restore-confirm .primary')
  await waitFor(`document.querySelector('[role="status"]')?.textContent.includes('已恢复工程')`)
  const restored = await json(url + '/versions')
  assert.equal(restored.current_revision, manifest.accepted_revision)
  assert.ok(restored.versions.some(v => v.kind === 'before_restore'))
  assert.ok(!(await json(url + '/files')).some(file => file.name === 'temporary.md'))
  mark('restore replaces edited source, removes added files and preserves an undo snapshot')
  await click('.project-memories > summary')
  await waitFor('document.querySelectorAll(".project-memory").length === 3')
  await waitFor('document.querySelectorAll(".rule-proposal").length === 3')
  const ruleButton = async (label, target = '.project-memories') => {
    const search = `[...document.querySelectorAll(${JSON.stringify(target + ' button')})].find(button => button.textContent.trim() === ${JSON.stringify(label)} && !button.disabled)`
    await waitFor(`!!(${search})`, label)
    await evaluate(`document.querySelector('[data-rule-click]')?.removeAttribute('data-rule-click'); (${search}).dataset.ruleClick = '1'`)
    await click('[data-rule-click]')
  }
  await ruleButton('追踪为规则')
  await click('.rule-track input')
  await send('Input.insertText', { text: '重开' })
  await ruleButton('开始追踪')
  await waitFor(`document.querySelector('.project-memory').textContent.includes('追踪主题：重开')`)
  await ruleButton('停止追踪', '.project-memory:first-of-type')
  await ruleButton('确认停止追踪')
  await waitFor(`!document.querySelector('.project-memory').textContent.includes('追踪主题：重开')`)
  mark('tracking a literal topic and stopping tracking preserve the original correction')
  await evaluate(`document.querySelector('.rule-queue').scrollIntoView({block:'start'})`)
  await browser.screenshot(path.join(output, 'memory-rules-desktop.png'))
  await ruleButton('忽略提案', '.rule-proposal:nth-of-type(2)')
  await waitFor('document.querySelectorAll(".rule-proposal").length === 2')
  await ruleButton('替换规则', '.rule-proposal:first-of-type')
  await waitFor('document.querySelectorAll(".rule-proposal").length === 1')
  const accepted = (await json(url + '/memories')).items.find(item => item.rule_key === '棋盘')
  assert.equal(accepted.text, '棋盘改为青色。')
  assert.equal(accepted.history.at(-1).text, '保留蓝色棋盘与中文界面')
  assert.equal(accepted.rule_origin.run_id, 'run_rule_fixture')
  mark('ignore and replace keep the source, previous revision and remaining proposal')
  await waitFor('!!document.querySelector(".project-memory button:not(:disabled)")')
  await evaluate(`[...document.querySelectorAll('.project-memory button')].find(el=>el.textContent==='停用这条记忆').click()`)
  await waitFor(`document.querySelector('.project-memories').textContent.includes('已停用')`)
  const memory = await json(url + '/memories')
  assert.equal(memory.items.filter(item => !item.enabled).length, 1)
  mark('project memory displays source and persists disabled entries')
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await evaluate(`document.querySelector('.rule-queue').scrollIntoView({block:'start'})`)
  await waitFor(`document.querySelector('.rule-proposal').scrollWidth <= document.querySelector('.rule-proposal').clientWidth`)
  await browser.screenshot(path.join(output, 'memory-rules-mobile.png'))
  await ruleButton('仅撤回旧规则')
  await ruleButton('确认撤回规则')
  await waitFor(`!document.querySelector('.rule-queue')`)
  const retired = (await json(url + '/memories')).items.find(item => item.id === accepted.id)
  assert.equal(retired.state, 'superseded')
  assert.equal(retired.text, accepted.text)
  mark('390px rule cards fit; withdrawing without a successor keeps the last approved text')
  await evaluate(`document.querySelector('.history-panel').scrollIntoView({block:'start'})`)
  assert.equal(await evaluate('document.documentElement.scrollWidth <= window.innerWidth'), true)
  await browser.screenshot(path.join(output, 'history-mobile.png'))
  await send('Page.reload')
  await waitFor('!!document.querySelector(".history-panel") && document.querySelectorAll(".version-card").length === 5')
  assert.equal((await json(url + '/memories')).pending_rule_changes.length, 0)
  assert.equal((await json(url + '/versions')).current_revision, manifest.accepted_revision)
  mark('390px layout has no page overflow; restored history survives reload')
  assert.deepEqual(browser.errors, [])
  await writeFile(path.join(output, 'result.json'), JSON.stringify({ checks, errors: browser.errors, accepted_metadata: 'seeded UI fixture; not live model/game acceptance' }, null, 2))
  console.log('OUTPUT: ' + output)
} finally {
  if (browser) await browser.close()
  server.kill()
  await writeFile(path.join(output, 'server.log'), serverLog)
}
