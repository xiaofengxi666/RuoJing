// Production UI, isolated services, controlled model, no user settings or external API calls.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', 'auto-routing-browser-' + Date.now())
await mkdir(output, { recursive: true })
const port = await new Promise(resolve => {
  const server = createServer()
  server.listen(0, '127.0.0.1', () => { const number = server.address().port; server.close(() => resolve(number)) })
})
const base = `http://127.0.0.1:${port}`
const token = 'automatic-routing-isolated-fixture-0123456789'
const env = { ...process.env, RUOJING_AUTH_TOKEN: token, RUOJING_CREATOR_ORIGINS: base,
  RUOJING_WEB_DIST: path.join(root, 'web/dist'), PYTHONIOENCODING: 'utf-8' }
delete env.RUOJING_CREATOR_HOSTS
const server = spawn(process.env.RUOJING_PYTHON || 'python', ['-B', 'scripts/serve_routing_acceptance.py',
  '--output', path.join(output, 'data'), '--port', String(port)], { cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
let log = '', browser
server.stdout.on('data', chunk => { log += chunk.toString() })
server.stderr.on('data', chunk => { log += chunk.toString() })
const checks = []
const mark = text => { checks.push(text); console.log('PASS: ' + text) }
const json = async url => {
  const response = await fetch(base + url, { headers: { Authorization: `Bearer ${token}` } })
  assert.ok(response.ok, await response.clone().text())
  return response.json()
}
try {
  for (let i = 0; i < 100; i++) {
    try { if ((await fetch(base + '/api/health')).ok) break } catch {}
    if (server.exitCode !== null) throw Error(log)
    await sleep(100)
  }
  const { project_id: pid } = JSON.parse(await readFile(path.join(output, 'data/manifest.json'), 'utf8'))
  browser = await openBrowser({ executable: process.argv[2], profile: path.join(output, 'chrome') })
  const { send, evaluate, waitFor, click } = browser
  await send('Page.addScriptToEvaluateOnNewDocument', { source: `sessionStorage.setItem('ruojing.session:'+location.origin,${JSON.stringify(token)})` })
  await send('Page.navigate', { url: base })
  await waitFor(`!!document.querySelector('.app-shell')`)
  const reload = async () => {
    await evaluate(`document.documentElement.dataset.routingReload='old'`)
    await send('Page.reload')
    await waitFor(`document.readyState==='complete' && !document.documentElement.dataset.routingReload && !!document.querySelector('.app-shell')`)
  }
  const fill = async (selector, text) => {
    await evaluate(`document.querySelector(${JSON.stringify(selector)}).focus(); document.querySelector(${JSON.stringify(selector)}).select()`)
    await send('Input.insertText', { text })
  }
  const textButton = async text => {
    const button = `[...document.querySelectorAll('button:enabled')].find(el => el.textContent.trim() === ${JSON.stringify(text)})`
    await waitFor(`!!${button}`)
    await evaluate(`${button}.click()`)
  }
  await evaluate(`localStorage.setItem('ruojing.view','settings');localStorage.setItem('ruojing.settingsTab','llm')`)
  await reload()
  await waitFor(`document.body.innerText.includes('自动安排的模型')`)
  const tiers = { '初始规划模型': 'routing-fixture', '局部制作模型': 'focused-fixture', '复杂制作模型': 'complex-fixture' }
  for (const [label, name] of Object.entries(tiers)) {
    await evaluate(`(() => { document.querySelector('[data-tier]')?.removeAttribute('data-tier'); const el=[...document.querySelectorAll('.pref-field')].find(f=>f.querySelector('span')?.textContent===${JSON.stringify(label)});el.querySelector('input').dataset.tier='current' })()`)
    await fill('[data-tier="current"]', name)
  }
  await evaluate(`document.querySelector('.preferences-save button.primary').click()`)
  await waitFor(`document.body.innerText.includes('设置已保存并生效')`)
  assert.deepEqual((await json('/api/settings')).llm.task_models, { routing: 'routing-fixture', focused: 'focused-fixture', complex: 'complex-fixture' })
  await reload()
  await waitFor(`document.body.innerText.includes('自动安排的模型')`)
  assert.equal(await evaluate(`[...document.querySelectorAll('.pref-field')].find(f=>f.querySelector('span')?.textContent==='局部制作模型').querySelector('input').value`), 'focused-fixture')
  mark('automatic model tiers save and survive reload')
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await evaluate(`[...document.querySelectorAll('h3')].find(el=>el.textContent==='自动安排的模型').scrollIntoView({block:'start'})`)
  assert.equal(await evaluate(`document.documentElement.scrollWidth <= window.innerWidth`), true)
  await browser.screenshot(path.join(output, 'settings-mobile.png'))
  mark('390px model settings have no horizontal overflow')

  await evaluate(`localStorage.setItem('ruojing.reviewPlan','1')`)
  await click('.rail button[aria-label="我的项目"]', true)
  await waitFor('!!document.querySelector(".project-card")')
  await click('.project-card', true)
  await waitFor(`!!document.querySelector('.revise-composer textarea')`)
  await click('.revise-composer button[title="创作模式"]', true)
  await evaluate(`[...document.querySelectorAll('[role="menuitemradio"]')].find(el => el.querySelector('strong')?.textContent === '自动安排').click()`)
  await click('.revise-composer .plus-trigger', true)
  const planOption = `[...document.querySelectorAll('[role="menuitemcheckbox"]')].find(el => el.querySelector('strong')?.textContent === '计划模式')`
  assert.equal(await evaluate(`${planOption}.getAttribute('aria-checked')`), 'false')
  await evaluate(`${planOption}.click()`)
  await click('.revise-composer .plus-trigger', true)
  await fill('.revise-composer textarea', '把配色说明改成蓝色')
  await click('[aria-label="发送给专家团"]', true)
  await waitFor(`!!document.querySelector('.plan-review')`)
  let runs = await json(`/api/projects/${pid}/runs`)
  let run = await json(`/api/runs/${runs[0].id}`)
  assert.equal(run.review_plan, true)
  assert.equal(run.knowledge_enabled, false)
  assert.equal(run.requested_mode, 'auto')
  assert.equal(run.routing.strategy, 'focused')
  assert.equal(run.tasks.length, 0)
  assert.equal((await json(`/api/projects/${pid}/file?path=palette.json`)).content, '{"theme":"red"}')
  mark('mobile auto submission pauses before writing and exposes focused route')
  await textButton('批准并开始制作')
  await waitFor(`document.querySelector('.run-card .status-chip')?.textContent.includes('已完成')`, 'focused task completes', 20000)
  run = await json(`/api/runs/${run.id}`)
  assert.deepEqual(run.tasks.map(task => task.role), ['designer', 'qa'])
  assert.equal(run.tasks.at(-1).qa.acceptance_results[0].status, 'passed')
  assert.equal((await json(`/api/projects/${pid}/file?path=palette.json`)).content, '{"theme":"blue"}')
  assert.equal(run.session_model_calls['task:palette'][0].model, 'focused-fixture')
  assert.equal(await evaluate(`document.documentElement.scrollWidth <= window.innerWidth`), true)
  await evaluate(`document.querySelector('.run-card').scrollIntoView({block:'start'})`)
  await browser.screenshot(path.join(output, 'focused-mobile.png'))
  mark('focused run writes actual file, passes independent source review and records model')

  const count = runs.length
  await fill('.revise-composer textarea', '打开预览')
  await click('[aria-label="发送给专家团"]', true)
  await waitFor(`localStorage.getItem('ruojing.tab')==='play'`)
  assert.equal((await json(`/api/projects/${pid}/runs`)).length, count)
  mark('explicit preview command navigates locally without starting a model run')

  await click('#project-tab-history', true)
  await waitFor(`!!document.querySelector('.project-memory button')`)
  await click('.project-memories summary', true)
  await textButton('标记为已解决')
  await waitFor(`[...document.querySelectorAll('.project-memory strong')].some(el=>el.textContent.includes(' · 已解决'))`)
  await textButton('标记为已被取代')
  await waitFor(`[...document.querySelectorAll('.project-memory strong')].some(el=>el.textContent.includes(' · 已被取代'))`)
  const memories = (await json(`/api/projects/${pid}/memories`)).items
  assert.equal(memories.find(item => item.kind === 'failure').state, 'resolved')
  assert.equal(memories.find(item => item.kind === 'decision').state, 'superseded')
  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false })
  await browser.screenshot(path.join(output, 'memory-desktop.png'))
  mark('memory lifecycle controls persist resolved and superseded states')
  assert.deepEqual(browser.errors, [])
  assert.deepEqual(browser.consoleErrors, [])
  await writeFile(path.join(output, 'result.json'), JSON.stringify({ checks, errors: browser.errors, consoleErrors: browser.consoleErrors, run }, null, 2))
  console.log(output)
} finally {
  await browser?.close()
  server.kill()
  await writeFile(path.join(output, 'server.log'), log)
}
