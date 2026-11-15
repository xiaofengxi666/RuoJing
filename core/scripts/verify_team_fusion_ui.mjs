// Isolated settings and expert-team journey: scripted model, real file tools, no paid requests.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', 'team-fusion-browser-' + Date.now())
await mkdir(output, { recursive: true })
const port = await new Promise(resolve => {
  const listener = createServer()
  listener.listen(0, '127.0.0.1', () => { const number = listener.address().port; listener.close(() => resolve(number)) })
})
const base = `http://127.0.0.1:${port}`
const token = 'team-fusion-isolated-fixture-0123456789'
const env = { ...process.env, RUOJING_AUTH_TOKEN: token, RUOJING_CREATOR_ORIGINS: base,
  RUOJING_WEB_DIST: path.join(root, 'web/dist'), PYTHONIOENCODING: 'utf-8' }
delete env.RUOJING_CREATOR_HOSTS
const server = spawn(process.env.RUOJING_PYTHON || path.join(root, '.venv/Scripts/python.exe'),
  ['-B', 'scripts/serve_routing_acceptance.py', '--output', path.join(output, 'data'), '--port', String(port), '--team-fusion'],
  { cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
let log = '', browser
server.stdout.on('data', chunk => { log += chunk.toString() })
server.stderr.on('data', chunk => { log += chunk.toString() })
const checks = []
const mark = message => { checks.push(message); console.log('PASS: ' + message) }
const json = async url => {
  const response = await fetch(base + url, { headers: { Authorization: `Bearer ${token}` } })
  assert.ok(response.ok, await response.clone().text())
  return response.json()
}
try {
  for (let index = 0; index < 100; index++) {
    try { if ((await fetch(base + '/api/health')).ok) break } catch { /* server startup */ }
    if (server.exitCode !== null) throw Error(log)
    await sleep(100)
  }
  const { project_id: pid } = JSON.parse(await readFile(path.join(output, 'data/manifest.json'), 'utf8'))
  browser = await openBrowser({ executable: process.argv[2], profile: path.join(output, 'browser') })
  const { send, evaluate, waitFor, click } = browser
  await send('Page.addScriptToEvaluateOnNewDocument', { source: `sessionStorage.setItem('ruojing.session:'+location.origin,${JSON.stringify(token)})` })
  await send('Page.navigate', { url: base })
  await waitFor(`!!document.querySelector('.app-shell')`)
  const reload = async () => {
    await evaluate(`document.documentElement.dataset.fusionReload='old'`)
    await send('Page.reload')
    await waitFor(`document.readyState==='complete' && !document.documentElement.dataset.fusionReload && !!document.querySelector('.app-shell')`)
  }
  const fill = async (selector, value) => {
    await evaluate(`document.querySelector(${JSON.stringify(selector)}).focus();document.querySelector(${JSON.stringify(selector)}).select()`)
    await send('Input.insertText', { text: value })
  }
  await evaluate(`localStorage.setItem('ruojing.view','settings');localStorage.setItem('ruojing.settingsTab','llm')`)
  await reload()
  await waitFor(`!!document.querySelector('input[aria-label="领导模型"]')`)
  if (await evaluate(`!!document.querySelector('[aria-label="收起星灵"]')`)) {
    await click('[aria-label="收起星灵"]')
    await waitFor(`!document.querySelector('[aria-label="收起星灵"]')`)
  }
  await fill('input[aria-label="领导模型"]', 'leader-fixture')
  await fill('input[aria-label="执行模型"]', 'economy-fixture')
  await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Escape', code: 'Escape' })
  await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Escape', code: 'Escape' })
  await evaluate(`[...document.querySelectorAll('.pref-toggle')].find(el=>el.textContent.includes('启用专家团混合模式')).dataset.fusionToggle='yes'`)
  await click('[data-fusion-toggle="yes"]')
  await waitFor(`document.querySelector('[data-fusion-toggle="yes"] input').checked`)
  await click('.preferences-save button.primary')
  await waitFor(`document.body.innerText.includes('设置已保存并生效')`)
  const policy = { enabled: true, lead_model: 'leader-fixture', executor_model: 'economy-fixture' }
  assert.deepEqual((await json('/api/settings')).llm.team_fusion, policy)
  await reload()
  await waitFor(`document.querySelector('input[aria-label="领导模型"]')?.value==='leader-fixture'`)
  assert.equal(await evaluate(`document.querySelector('input[aria-label="执行模型"]').value`), 'economy-fixture')
  await evaluate(`[...document.querySelectorAll('h3')].find(el=>el.textContent==='专家团混合模型').scrollIntoView({block:'start'})`)
  await browser.screenshot(path.join(output, 'settings-desktop.png'))
  mark('fusion settings save and survive reload')
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await evaluate(`[...document.querySelectorAll('h3')].find(el=>el.textContent==='专家团混合模型').scrollIntoView({block:'start'})`)
  assert.equal(await evaluate(`document.documentElement.scrollWidth<=innerWidth`), true)
  await browser.screenshot(path.join(output, 'settings-mobile.png'))
  mark('390px settings fit the viewport')
  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false })
  await evaluate(`localStorage.setItem('ruojing.view','project');localStorage.setItem('ruojing.tab','team');localStorage.setItem('ruojing.lastProject',${JSON.stringify(pid)});localStorage.setItem('ruojing.reviewPlan','0');localStorage.setItem('ruojing.goalMode','0')`)
  await reload()
  await waitFor(`!!document.querySelector('.revise-composer textarea') && !document.querySelector('.revise-composer textarea').disabled && document.body.innerText.includes('混合模型 · 领导：leader-fixture')`)
  await fill('.revise-composer textarea', '把配色说明改成蓝色')
  await waitFor(`!document.querySelector('[aria-label="发送给专家团"]').disabled`)
  await click('[aria-label="发送给专家团"]')
  await waitFor(`document.querySelector('.run-card')?.innerText.includes('已完成')`, 'expert team completes', 20000)
  const list = await json(`/api/projects/${pid}/runs`)
  const rid = list.items?.[0]?.id ?? list[0]?.id
  assert.ok(rid)
  const run = await json(`/api/runs/${rid}`)
  assert.equal(run.status, 'completed', run.error)
  assert.equal(run.mode, 'team')
  assert.deepEqual(run.team_fusion, policy)
  assert.deepEqual([...new Set(run.session_model_calls.plan.map(row => row.model))], ['leader-fixture'])
  assert.deepEqual([...new Set(run.session_model_calls['task:palette'].map(row => row.model))], ['economy-fixture'])
  assert.deepEqual([...new Set(run.session_model_calls['task:final_qa'].map(row => row.model))], ['leader-fixture'])
  assert.ok(await evaluate(`document.querySelector('.run-card').textContent.includes('领导：leader-fixture · 执行：economy-fixture')`))
  const disk = JSON.parse(await readFile(path.join(output, 'data', 'projects', pid, 'game', 'palette.json'), 'utf8'))
  assert.equal(disk.theme, 'blue')
  mark('team submission uses leader planning, economy edits and independent leader QA')
  await evaluate(`document.querySelector('.run-card').scrollIntoView({block:'start'})`)
  await browser.screenshot(path.join(output, 'team-desktop.png'))
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await evaluate(`document.querySelector('.run-card').scrollIntoView({block:'start'})`)
  assert.equal(await evaluate(`document.documentElement.scrollWidth<=innerWidth`), true)
  await browser.screenshot(path.join(output, 'team-mobile.png'))
  mark('390px team card shows the frozen models without overflow')
  assert.deepEqual(browser.errors, [])
  assert.deepEqual(browser.consoleErrors, [])
  await writeFile(path.join(output, 'result.json'), JSON.stringify({ checks, errors: browser.errors, consoleErrors: browser.consoleErrors, run }, null, 2))
  console.log(output)
} catch (error) {
  if (browser) {
    await browser.screenshot(path.join(output, 'failure.png')).catch(() => {})
    await writeFile(path.join(output, 'failure-state.json'), JSON.stringify(await browser.evaluate(`({
      text:document.body.innerText, inputs:[...document.querySelectorAll('input')].map(el=>({label:el.getAttribute('aria-label'),value:el.type==='password'?'':el.value,checked:el.checked})),
      textareas:[...document.querySelectorAll('textarea')].map(el=>({value:el.value,disabled:el.disabled})),
      save:[...document.querySelectorAll('.preferences-save button')].map(el=>({text:el.textContent,disabled:el.disabled}))})`).catch(() => null), null, 2))
  }
  throw error
} finally {
  await browser?.close()
  server.kill()
  await writeFile(path.join(output, 'server.log'), log)
}
