// Run against serve_steering_acceptance.py with the production web build.
import assert from 'node:assert/strict'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import path from 'node:path'
import { openBrowser } from './browser_probe.mjs'

const args = Object.fromEntries(process.argv.slice(2).reduce((pairs, value, i, all) => {
  if (value.startsWith('--')) pairs.push([value.slice(2), all[i + 1]])
  return pairs
}, []))
if (!args.fixture || !args.browser || !args.output) throw Error('Required: --fixture <server output> --browser <Chromium> --output <new directory>')
const base = args.url ?? 'http://127.0.0.1:18878'
const output = path.resolve(args.output)
await mkdir(output, { recursive: true })
const manifest = JSON.parse(await readFile(path.join(args.fixture, 'manifest.json'), 'utf8'))
const browser = await openBrowser({ executable: args.browser, profile: path.join(output, 'chrome'), height: 1080 })
const { send, evaluate, waitFor, click } = browser
const reload = async () => {
  await evaluate(`document.documentElement.dataset.acceptanceNavigation = 'old'`)
  await send('Page.reload')
  await waitFor(`document.readyState === 'complete' && !document.documentElement.dataset.acceptanceNavigation`, 'new document loaded')
}
const checks = []
const mark = text => { checks.push(text); console.log(`PASS: ${text}`) }
const fill = async (selector, text) => {
  await evaluate(`document.querySelector(${JSON.stringify(selector)}).focus();document.querySelector(${JSON.stringify(selector)}).select()`)
  await send('Input.insertText', { text })
}
try {
  await send('Page.navigate', { url: base })
  await waitFor(`document.readyState === 'complete' && !!document.querySelector('.app-shell')`)
  await evaluate(`localStorage.setItem('ruojing.view','settings');localStorage.setItem('ruojing.settingsTab','llm')`)
  await reload()
  await waitFor(`document.body.innerText.includes('按角色选择模型')`)
  const routes = { producer: 'plan-fixture', engineer: 'code-fixture', qa: 'qa-fixture', summary: 'summary-fixture' }
  for (const [role, label] of Object.entries({ producer: '制作人模型', engineer: '工程师模型', qa: 'QA 模型', summary: '摘要模型' })) {
    await evaluate(`(() => { const field=[...document.querySelectorAll('.pref-field')].find(el=>el.querySelector('span')?.textContent===${JSON.stringify(label)});field.querySelector('input').setAttribute('data-route',${JSON.stringify(role)}) })()`)
    assert.equal(await evaluate(`document.querySelector('[data-route="${role}"]').value`), '')
    await fill(`[data-route="${role}"]`, routes[role])
  }
  await click('.preferences-save button.primary')
  await waitFor(`document.body.innerText.includes('设置已保存并生效')`)
  assert.deepEqual((await fetch(base + '/api/settings').then(r => r.json())).llm.role_models, routes)
  mark('four independent role model fields persist through settings API')
  await evaluate(`document.querySelector('[data-route="producer"]').closest('section').scrollIntoView({block:'center'})`)
  await browser.screenshot(path.join(output, 'routing-desktop.png'))
  await reload()
  await waitFor(`document.body.innerText.includes('按角色选择模型')`)
  assert.equal(await evaluate(`[...document.querySelectorAll('.pref-field')].find(el=>el.querySelector('span')?.textContent==='工程师模型').querySelector('input').value`), 'code-fixture')
  mark('role models survive browser reload')
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await evaluate(`[...document.querySelectorAll('h3')].find(el=>el.textContent==='按角色选择模型').scrollIntoView({block:'start'})`)
  assert.equal(await evaluate(`document.documentElement.scrollWidth <= window.innerWidth`), true)
  await browser.screenshot(path.join(output, 'routing-mobile.png'))
  mark('390px model settings have no horizontal overflow')

  await evaluate(`localStorage.setItem('ruojing.view','project');localStorage.setItem('ruojing.tab','team');localStorage.setItem('ruojing.lastProject',${JSON.stringify(manifest.project_id)})`)
  await reload()
  await waitFor(`!!document.querySelector('.steering-composer textarea')`)
  await fill('.steering-composer textarea', '配色调整为深蓝，保留已有玩法。')
  await click('[aria-label="发送补充要求"]', true)
  await waitFor(`document.querySelector('.steering-history')?.textContent.includes('配色调整为深蓝')`)
  let run = await fetch(`${base}/api/runs/${manifest.run_id}`).then(r => r.json())
  assert.equal(run.steering.length, 1)
  assert.equal(run.steering[0].status, 'queued')
  assert.equal(await evaluate(`document.querySelector('.steering-composer textarea').value`), '')
  assert.equal(await evaluate(`document.documentElement.scrollWidth <= window.innerWidth`), true)
  await evaluate(`document.querySelector('.steering-composer').scrollIntoView({block:'end'})`)
  await browser.screenshot(path.join(output, 'steering-mobile.png'))
  mark('mobile touch sends a requirement into the existing run')
  await reload()
  await waitFor(`document.querySelector('.steering-history')?.textContent.includes('配色调整为深蓝')`)
  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1080, deviceScaleFactor: 1, mobile: false })
  await evaluate(`document.querySelector('.steering-history').scrollIntoView({block:'center'})`)
  await browser.screenshot(path.join(output, 'steering-desktop.png'))
  mark('accepted input survives page reload and appears in run history')
  await fetch(base + '/_acceptance/release', { method: 'POST' })
  await waitFor(`document.querySelector('.run-card .status-chip')?.textContent.includes('已完成')`, 'supplement completes', 20000)
  run = await fetch(`${base}/api/runs/${manifest.run_id}`).then(r => r.json())
  assert.equal(run.status, 'completed')
  assert.equal(run.steering[0].status, 'scheduled')
  assert.equal(run.tasks.length, 2)
  const requests = JSON.parse(await readFile(path.join(args.fixture, 'requests.json'), 'utf8'))
  assert.ok(requests.some(r => r.model === 'code-fixture' && r.steered))
  assert.equal((await fetch(`${base}/api/projects/${manifest.project_id}/runs`).then(r => r.json())).length, 1)
  assert.deepEqual(browser.errors, [])
  assert.deepEqual(browser.consoleErrors, [])
  mark('saved engineer route and queued input reach the agent; follow-up completes within the same run')
  await writeFile(path.join(output, 'result.json'), JSON.stringify({ passed: true, model: 'controlled fixture; no external model calls', checks, desktop: [1440,1080], mobile: [390,844], modelRequests: requests, runtimeErrors: browser.errors, consoleErrors: browser.consoleErrors }, null, 2))
} catch (error) {
  await browser.screenshot(path.join(output, 'failure.png')).catch(() => {})
  throw error
} finally {
  await browser.close()
}
