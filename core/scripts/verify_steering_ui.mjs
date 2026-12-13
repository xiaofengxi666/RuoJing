// Run against serve_steering_acceptance.py with the production web build.
import assert from 'node:assert/strict'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import path from 'node:path'
import { openBrowser, sleep } from './browser_probe.mjs'

const args = Object.fromEntries(process.argv.slice(2).reduce((pairs, value, i, all) => {
  if (value.startsWith('--')) pairs.push([value.slice(2), all[i + 1]])
  return pairs
}, []))
if (!args.fixture || !args.browser || !args.output) throw Error('Required: --fixture <server output> --browser <Chromium> --output <new directory>')
const base = args.url ?? 'http://127.0.0.1:18878'
const output = path.resolve(args.output)
await mkdir(output, { recursive: true })
const manifest = JSON.parse(await readFile(path.join(args.fixture, 'manifest.json'), 'utf8'))
const pair = await fetch(base + '/api/access/pair', { method: 'POST', headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({ code: (await readFile(path.join(args.fixture, 'pair-code.txt'), 'utf8')).trim() }) })
assert.ok(pair.ok, await pair.clone().text())
const { token } = await pair.json()
const api = async (endpoint, method = 'GET', body) => {
  const response = await fetch(base + endpoint, { method, headers: { Authorization: 'Bearer ' + token, ...(body ? { 'Content-Type': 'application/json' } : {}) }, body: JSON.stringify(body) })
  assert.ok(response.ok, await response.clone().text())
  return response.json()
}
const browser = await openBrowser({ executable: args.browser, profile: path.join(output, 'chrome'), height: 1080 })
const { send, evaluate, waitFor, click } = browser
const openRoute = async href => {
  await evaluate(`history.replaceState(null, '', ${JSON.stringify(href)})`)
  await browser.reload()
}
const checks = []
const mark = text => { checks.push(text); console.log(`PASS: ${text}`) }
const fill = async (selector, text) => {
  await evaluate(`document.querySelector(${JSON.stringify(selector)}).focus();document.querySelector(${JSON.stringify(selector)}).select()`)
  await send('Input.insertText', { text })
}
const routes = { producer: 'plan-fixture', engineer: 'code-fixture', qa: 'qa-fixture', summary: 'summary-fixture' }
async function checkSettings() {
  await openRoute('#/settings/llm')
  await waitFor(`document.body.innerText.includes('按角色选择模型')`)
  for (const [role, label] of Object.entries({ producer: '制作人模型', engineer: '工程师模型', qa: 'QA 模型', summary: '摘要模型' })) {
    await evaluate(`(() => { const field=[...document.querySelectorAll('.pref-field')].find(el=>el.querySelector('span')?.textContent===${JSON.stringify(label)});field.querySelector('input').setAttribute('data-route',${JSON.stringify(role)}) })()`)
    assert.equal(await evaluate(`document.querySelector('[data-route="${role}"]').value`), '')
    await fill(`[data-route="${role}"]`, routes[role])
  }
  const expertRoleSelector = '[aria-label="选择连接的专家"]'
  await waitFor(`[...document.querySelector(${JSON.stringify(expertRoleSelector)}).options].some(item => item.value === 'designer')`)
  await evaluate(`(() => {
    const select = document.querySelector(${JSON.stringify(expertRoleSelector)})
    select.value = 'designer'
    select.dispatchEvent(new Event('change', {bubbles:true}))
    select.closest('section').querySelector('button').setAttribute('data-add-expert-connection','')
  })()`)
  await click('[data-add-expert-connection]')
  const expertFields = { '专家服务地址':'http://127.0.0.1:18421/v1', '专家模型名':'design-fixture', '专家 API Key':'fixture-expert-secret' }
  for (const [label, value] of Object.entries(expertFields)) {
    await evaluate(`(() => {
      const field = [...document.querySelectorAll('.pref-field')].find(el => el.querySelector('span')?.textContent === ${JSON.stringify(label)})
      field.querySelector('input').setAttribute('data-expert-field', ${JSON.stringify(label)})
    })()`)
    await fill(`[data-expert-field="${label}"]`, value)
  }
  await click('.preferences-save button.primary')
  await waitFor(`document.body.innerText.includes('设置已保存并生效')`)
  const savedRoutes = (await api('/api/settings')).llm.role_models
  for (const [role, name] of Object.entries(routes)) assert.equal(savedRoutes[role], name)
  const savedExperts = (await api('/api/settings')).llm.expert_connections
  assert.deepEqual(savedExperts, [{role:'designer', model:'design-fixture', base_url:expertFields['专家服务地址'], api_key:'***'}])
  assert.equal(Object.hasOwn((await api('/api/settings/export')).llm.expert_connections[0], 'api_key'), false)
  mark('expert connection created through settings, with masked credentials and a key-free backup')
  mark('four independent role model fields persist through settings API')
  await evaluate(`document.querySelector('[data-route="producer"]').closest('section').scrollIntoView({block:'center'})`)
  await browser.screenshot(path.join(output, 'routing-desktop.png'))
  await browser.reload()
  await waitFor(`document.body.innerText.includes('按角色选择模型')`)
  assert.equal(await evaluate(`[...document.querySelectorAll('.pref-field')].find(el=>el.querySelector('span')?.textContent==='工程师模型').querySelector('input').value`), 'code-fixture')
  mark('role models survive browser reload')
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await evaluate(`[...document.querySelectorAll('h3')].find(el=>el.textContent==='按角色选择模型').scrollIntoView({block:'start'})`)
  assert.equal(await evaluate(`document.documentElement.scrollWidth <= window.innerWidth`), true)
  await browser.screenshot(path.join(output, 'routing-mobile.png'))
  mark('390px model settings have no horizontal overflow')
}
try {
  await send('Page.addScriptToEvaluateOnNewDocument', { source: `
    window.projectSocket = null;
    window.socketFrames = [];
    const NativeSocket = window.WebSocket;
    window.WebSocket = class extends NativeSocket {
      constructor(...args) {
        super(...args);
        if (new URL(this.url).pathname !== '/api/ws') return;
        window.projectSocket = this;
        this.addEventListener('message', event => {
          const frame = JSON.parse(event.data);
          window.socketFrames.push({ type: frame.type, seq: frame.seq, refresh: frame.refresh });
        });
      }
    };
    const nativeFetch = window.fetch;
    window.fetch = async (input, init) => {
      const url = input instanceof Request ? input.url : String(input);
      if (window.holdTicket && url.endsWith('/api/access/url')) {
        const body = input instanceof Request ? await input.clone().text() : String(init?.body);
        if (body.includes('/api/ws')) await window.holdTicket;
      }
      return nativeFetch(input, init);
    };` })
  await send('Page.navigate', { url: base })
  await waitFor(`document.readyState === 'complete'`)
  await evaluate(`sessionStorage.setItem(${JSON.stringify('ruojing.session:' + base)},${JSON.stringify(token)});localStorage.setItem('ruojing.pet', JSON.stringify({collapsed:true, right:12, bottom:240}))`)
  if (process.argv.includes('--steering-only')) await api('/api/settings', 'PUT', { llm: { role_models: routes } })
  else await checkSettings()
  await send('Emulation.setDeviceMetricsOverride', { width:390, height:844, deviceScaleFactor:1, mobile:true })
  await openRoute(`#/projects/${manifest.project_id}/team`)
  const steeringBody = '.steering-composer textarea'
  await waitFor(`document.querySelector(${JSON.stringify(steeringBody)})?.disabled === false`)
  const pngPath = path.join(output, 'steering-reference.png')
  await browser.screenshot(pngPath)
  const png = (await readFile(pngPath)).toString('base64')
  const pasted = await evaluate(`(() => {
    const transfer = new DataTransfer()
    transfer.items.add(new File([Uint8Array.from(atob(${JSON.stringify(png)}), ch => ch.charCodeAt(0))], 'steering-reference.png', {type:'image/png'}))
    return !document.querySelector('.steering-composer textarea').dispatchEvent(
      new ClipboardEvent('paste', { bubbles:true, cancelable:true, clipboardData:transfer }))
  })()`)
  assert.ok(pasted, 'the screenshot paste event was handled by the composer')
  await waitFor(`document.querySelector('.steering-composer')?.textContent.includes('steering-reference.png')`, 'reference file attached')
  const activeTask = await evaluate(`(() => {
    const target = document.querySelector('.steering-target select')
    const task = [...target.options].find(option => option.value)
    target.value = task.value
    target.dispatchEvent(new Event('change', {bubbles:true}))
    return task.value
  })()`)
  await fill('.steering-composer textarea', '配色调整为深蓝，保留已有玩法。')
  await evaluate(`(() => {
    const scope = document.querySelector('.steering-composer .steering-scope select')
    scope.value = 'run'
    scope.dispatchEvent(new Event('change', {bubbles:true}))
  })()`)
  await click('[aria-label="发送补充要求"]', true)
  await waitFor(`document.querySelector('.steering-history')?.textContent.includes('配色调整为深蓝')`)
  let run = await api(`/api/runs/${manifest.run_id}`)
  assert.equal(run.steering.length, 1)
  assert.equal(run.steering[0].status, 'queued')
  assert.equal(run.steering[0].target_task_id, activeTask)
  assert.equal(run.steering[0].memory_scope, 'run')
  assert.equal(run.steering[0].attachments.length, 1)
  assert.equal(run.steering[0].attachments[0].name, 'steering-reference.png')
  assert.equal(await evaluate(`document.querySelector('.steering-composer textarea').value`), '')
  assert.equal(await evaluate(`document.documentElement.scrollWidth <= window.innerWidth`), true)
  await evaluate(`document.querySelector('.steering-composer').scrollIntoView({block:'end'})`)
  await browser.screenshot(path.join(output, 'steering-mobile.png'))
  mark('mobile touch sends the screenshot and requirement together into the existing run')
  await browser.reload()
  await waitFor(`document.querySelector('.steering-history')?.textContent.includes('配色调整为深蓝')`)
  await waitFor(`document.querySelector('.steering-history img')?.naturalWidth > 0`, 'saved screenshot loads from the project')
  assert.ok(await evaluate(`document.querySelector('.steering-history').textContent.includes('仅本轮')`))
  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1080, deviceScaleFactor: 1, mobile: false })
  await evaluate(`document.querySelector('.steering-history').scrollIntoView({block:'center'})`)
  await browser.screenshot(path.join(output, 'steering-desktop.png'))
  mark('accepted input and its screenshot survive page reload and appear in run history')

  const nextPrompt = '下一轮新增暂停菜单，保留这一轮的配色修改。'
  const queueToggle = '.round-input-mode button:last-child'
  assert.equal(await evaluate(`document.querySelector(${JSON.stringify(queueToggle)}).textContent`), '排到下一轮')
  await click(queueToggle)
  await waitFor(`document.querySelector('textarea[aria-label="下一轮需求"]')?.disabled === false`)
  await fill('textarea[aria-label="下一轮需求"]', nextPrompt)
  await click('[aria-label="提交下一轮需求"]')
  await waitFor(`document.querySelector('.steering-composer textarea')?.disabled === false && document.querySelector('.run-card')?.innerText.includes('核对项目并等待补充要求')`, 'queue submission keeps the active run selected')
  await waitFor(`document.querySelector('.queued-followups button')?.textContent.includes(${JSON.stringify(nextPrompt)})`, 'queued requirement is available to open')
  const historyPath = `/api/projects/${manifest.project_id}/runs`
  const history = await api(historyPath)
  assert.equal(history.length, 2)
  const queued = history.find(item => item.prompt === nextPrompt)
  assert.ok(queued)
  assert.equal(queued.status, 'queued')
  assert.equal(queued.queue_after_run_id, manifest.run_id)
  assert.notEqual(queued.id, manifest.run_id)
  run = await api(`/api/runs/${manifest.run_id}`)
  assert.equal(run.status, 'running')
  assert.equal(run.steering.length, 1)
  await browser.screenshot(path.join(output, 'next-round-desktop.png'))
  mark('next-round submission makes one separate queued run while the current run stays selected')
  await evaluate(`window.holdTicket = new Promise(done => { window.reconnectNow = done });
    window.socketFrames = []; window.projectSocket.close()`)
  await api('/_acceptance/release', 'POST')
  for (let attempt = 0; attempt < 100; attempt++) {
    if ((await api(`/api/runs/${manifest.run_id}`)).status === 'completed') break
    await sleep(100)
  }
  assert.equal((await api(`/api/runs/${manifest.run_id}`)).status, 'completed')
  await evaluate('window.reconnectNow(); window.holdTicket = null')
  await waitFor(`document.querySelector('.run-card .status-chip')?.textContent.includes('已完成')`, 'supplement completes', 20000)
  run = await api(`/api/runs/${manifest.run_id}`)
  assert.equal(run.status, 'completed')
  assert.equal(run.steering[0].status, 'scheduled')
  assert.equal(run.tasks.length, 2)
  let next
  for (let attempt = 0; attempt < 100; attempt++) {
    next = await api(`/api/runs/${queued.id}`)
    if (next.events.some(event => event.type === 'run.status' && ['planning', 'running'].includes(event.data.status))) break
    await sleep(100)
  }
  const completed = run.events.find(event => event.type === 'run.status' && event.data.status === 'completed')
  assert.ok(next.context?.conversation)
  assert.ok(!next.context.conversation.text.includes('配色调整为深蓝'))
  assert.ok(!next.context.project_memories.some(item => item.text.includes('配色调整为深蓝')))
  mark('the queued follow-up omits the run-only correction from conversation context and project memory')
  const started = next.events.find(event => event.type === 'run.status' && ['planning', 'running'].includes(event.data.status))
  assert.ok(completed && started && started.seq > completed.seq, 'the project dispatched the queued run only after its predecessor finished')
  const replay = await evaluate('window.socketFrames')
  assert.deepEqual(replay.filter(frame => frame.type === 'connection.ready').map(frame => frame.refresh), [null])
  assert.equal(replay.filter(frame => frame.seq === completed.seq).length, 1)
  mark('reconnect delivers the missed completion exactly once through event replay')
  mark('the next run starts automatically after completion, in recorded event order')
  const requests = JSON.parse(await readFile(path.join(args.fixture, 'requests.json'), 'utf8'))
  assert.ok(requests.some(r => r.model === 'code-fixture' && r.steered && r.screenshot_reference))
  assert.equal((await api(historyPath)).length, 2)
  assert.deepEqual(browser.errors, [])
  assert.deepEqual(browser.consoleErrors, [])
  mark('saved engineer route, correction and screenshot reference reach the agent in the original run')
  await writeFile(path.join(output, 'result.json'), JSON.stringify({ passed: true, model: 'controlled fixture; no external model calls', checks, desktop: [1440,1080], mobile: [390,844], modelRequests: requests, runtimeErrors: browser.errors, consoleErrors: browser.consoleErrors }, null, 2))
} catch (error) {
  await browser.screenshot(path.join(output, 'failure.png')).catch(() => {})
  throw error
} finally {
  await browser.close()
}
