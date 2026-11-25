// Real browser and production workflow APIs with isolated synthetic providers.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { cp, mkdir, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', `canvas-workflows-${Date.now()}`)
await mkdir(output, { recursive: true })
const dist = path.join(output, 'web')
await cp(path.join(root, 'web/dist'), dist, { recursive: true })
const port = await new Promise(resolve => { const server = createServer(); server.listen(0, '127.0.0.1', () => { const port = server.address().port; server.close(() => resolve(port)) }) })
const base = `http://127.0.0.1:${port}`, token = 'isolated-workflow-browser-0123456789abcdef'
const env = { ...process.env, RUOJING_HOME: path.join(output, 'data'), RUOJING_AUTH_TOKEN: token, RUOJING_CREATOR_ORIGINS: base, RUOJING_WEB_DIST: dist, PYTHONIOENCODING: 'utf-8' }
delete env.RUOJING_CREATOR_HOSTS
const server = spawn(process.env.RUOJING_PYTHON || 'python', ['-B', 'scripts/serve_canvas_creation_acceptance.py', '--port', String(port)], { cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
let browser, log = ''
server.stdout.on('data', chunk => { log += chunk }); server.stderr.on('data', chunk => { log += chunk })
const checks = []
const mark = label => { checks.push(label); console.log('PASS: ' + label) }
const call = async (method, endpoint, body) => {
  const response = await fetch(base + endpoint, { method, headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' }, body: body && JSON.stringify(body) })
  assert.ok(response.ok, `${endpoint}: ${await response.clone().text()}`); return response.json()
}
const counts = async () => (await call('GET', '/api/acceptance/canvas-creation')).calls
const difference = (after, before) => Object.fromEntries(Object.keys(after).map(key => [key, after[key] - before[key]]))
const waitBackend = async (endpoint, predicate) => {
  for (let index = 0; index < 150; index++) { const value = await call('GET', endpoint); if (predicate(value)) return value; await sleep(100) }
  throw Error('Backend assertion timed out: ' + endpoint)
}
const fixtureNode = (id, type, name, x, prompt = '') => ({ id, type, name, x, y: 80, data: { prompt } })
function graph(grouped = false) {
  const nodes = [fixtureNode('model', 'model3d', '模型结果', 850), fixtureNode('picture', 'image', '概念图片', 450), fixtureNode('story', 'text', '故事输入', 40, '明确标注的隔离工作流测试内容')]
  if (grouped) {
    for (const node of nodes) { node.layout_group = '创作组'; node.group_collapsed = true }
    nodes.push({ ...fixtureNode('outside', 'image', '不应执行的范围外节点', 1500), layout_group: '其他组', group_collapsed: true })
  }
  return { version: 1, nodes, edges: [{ id: 'story_picture', from: 'story', to: 'picture', kind: 'influence' }, { id: 'picture_model', from: 'picture', to: 'model', kind: 'influence' }], viewport: { x: 70, y: 110, zoom: .8 } }
}
async function project(name, doc, scenario = {}) {
  const project = await call('POST', '/api/projects', { name, engine: 'web', dimension: '3d' })
  await call('PUT', `/api/projects/${project.id}/canvas`, { doc })
  await call('POST', '/api/acceptance/canvas-workflow', { pid: project.id, ...scenario })
  return project
}

try {
  for (let i = 0; i < 100; i++) { try { if ((await fetch(base + '/api/health')).ok) break } catch {} if (server.exitCode !== null) throw Error(log); await sleep(100) }
  browser = await openBrowser({ executable: process.argv[2] || 'C:/Users/xfx/AppData/Local/Google/Chrome/Application/chrome.exe', profile: path.join(output, 'browser'), width: 1600, height: 1050 })
  const { send, evaluate, waitFor, click, screenshot } = browser
  const capture = async filename => {
    await waitFor(`Array.from(document.querySelectorAll('.modal, .modal-backdrop')).every(element => Number(getComputedStyle(element).opacity) > .99)`, 'dialog entrance animation settled')
    await screenshot(path.join(output, filename))
  }
  await send('Page.addScriptToEvaluateOnNewDocument', { source: `sessionStorage.setItem('ruojing.session:'+location.origin,${JSON.stringify(token)});localStorage.setItem('ruojing.view','canvas')` })
  await call('PUT', '/api/settings', { appearance: { theme: 'system' } })
  await send('Page.navigate', { url: base })
  await waitFor('document.readyState === "complete"')
  const load = async pid => {
    // Avoid the editor's intentional before-unload confirmation while an outcome
    // is still in the autosave debounce window.
    await waitFor(`!document.querySelector('.cv-save') || document.querySelector('.cv-save').textContent === '已保存'`, 'autosave before navigation', 15000)
    await evaluate(`localStorage.setItem('ruojing.lastProject',${JSON.stringify(pid)})`)
    const pageStarted = await evaluate('performance.timeOrigin')
    await send('Page.reload', {})
    await waitFor(`performance.timeOrigin !== ${pageStarted} && document.readyState === 'complete' && document.querySelector('.cv-project select')?.value === ${JSON.stringify(pid)} && !!document.querySelector('.cv-workflow-launch')`, 'fixture canvas ready')
  }
  const preview = async () => { await click('.cv-workflow-launch'); await waitFor(`!!document.querySelector('.cv-workflow-preview')`, 'workflow preflight') }
  const confirm = async () => { await click('.cv-workflow-preview .primary'); await waitFor(`!!document.querySelector('.cv-workflow-run')`, 'workflow progress') }
  const waitWorkflow = async (pid, predicate = workflow => !['queued', 'running', 'cancelling'].includes(workflow.status)) => {
    const records = await waitBackend(`/api/projects/${pid}/canvas/workflows`, items => items.length > 0 && predicate(items[0]))
    return records[0]
  }
  const setPrompt = async (id, text) => evaluate(`(() => { const field=document.querySelector('[data-node=${id}] .cv-generation-prompt textarea');Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,'value').set.call(field,${JSON.stringify(text)});field.dispatchEvent(new Event('input',{bubbles:true})) })()`)
  const saved = async pid => waitBackend(`/api/projects/${pid}/canvas`, value => value.doc.nodes.filter(node => ['story','picture','model'].includes(node.id)).every(node => node.data.applied_job_id))
  const phaseValues = id => evaluate(`[...document.querySelectorAll('[data-workflow-node="${id}"] > .cv-workflow-times dd')].map(el => el.textContent)`)

  const retryProject = await project('工作流依赖与重试 · 隔离验收', graph(true), { image_failures: 1 })
  const beforeRetry = await counts()
  await load(retryProject.id)
  await click('.cv-group-card[data-group="创作组"] button:last-child')
  await waitFor(`document.querySelectorAll('.cv-generation-node').length === 3`, 'enter selected group')
  await evaluate('document.activeElement?.blur()')
  await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'a', code: 'KeyA', windowsVirtualKeyCode: 65, modifiers: 2 })
  await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'a', code: 'KeyA', windowsVirtualKeyCode: 65 })
  await preview()
  const backgrounds = []
  for (const value of ['light', 'dark']) {
    await send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value }] })
    await waitFor(`document.documentElement.dataset.theme === '${value}'`)
    const [modal, header] = await evaluate(`['.cv-workflow-modal', '.cv-top'].map(selector => getComputedStyle(document.querySelector(selector)).backgroundColor)`)
    assert.equal(modal, header, value + ' workflow dialog follows the canvas header palette')
    backgrounds.push(modal)
  }
  assert.notEqual(backgrounds[0], backgrounds[1])
  await send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value: 'light' }] })
  assert.deepEqual(await evaluate(`[...document.querySelectorAll('.cv-workflow-plan li strong')].map(el=>el.textContent)`), ['故事输入', '概念图片', '模型结果'])
  assert.equal(await evaluate(`document.querySelector('.cv-workflow-preview .primary').disabled`), false)
  mark('Scoped selection preflight lists only selected media nodes in consumed-input dependency order')
  await confirm()
  const failed = await waitWorkflow(retryProject.id)
  assert.equal(failed.status, 'failed')
  assert.deepEqual(failed.nodes.map(node => node.status), ['completed', 'failed', 'blocked'])
  await waitFor(`document.querySelector('.cv-workflow-state')?.textContent === '部分未完成'`, 'failed progress')
  await click('button[aria-label="关闭弹窗"]')
  await setPrompt('model', '稍后编辑的提示词，重试不应覆盖')
  await waitBackend(`/api/projects/${retryProject.id}/canvas`, value => value.doc.nodes.find(node => node.id === 'model').data.prompt === '稍后编辑的提示词，重试不应覆盖')
  await load(retryProject.id)
  await click('.cv-workflow-progress')
  await waitFor(`document.querySelector('.cv-workflow-state')?.textContent === '部分未完成'`, 'reload restores progress')
  assert.deepEqual((await phaseValues('model')).slice(1), ['未开始', '未开始'])
  const firstImageTimes = await phaseValues('picture')
  assert.equal(firstImageTimes.length, 3)
  await click('.cv-workflow-run .primary')
  const finished = await waitWorkflow(retryProject.id)
  assert.equal(finished.status, 'completed'); assert.equal(finished.attempt, 2)
  const restored = await saved(retryProject.id)
  assert.equal(restored.doc.nodes.find(node => node.id === 'model').data.prompt, '稍后编辑的提示词，重试不应覆盖')
  assert.equal(restored.doc.nodes.find(node => node.id === 'outside').data.job_id, null)
  const modelJob = (await call('GET', `/api/projects/${retryProject.id}/canvas/generations`)).find(job => job.node_id === 'model')
  assert.equal(modelJob.input.prompt, '')
  assert.deepEqual(difference(await counts(), beforeRetry), { text: 1, image: 2, model3d: 1 })
  await waitFor(`document.querySelector('.cv-workflow-state')?.textContent === '已完成'`, 'retry progress completed')
  await evaluate(`document.querySelector('.cv-workflow-run details').open = true`)
  await waitFor(`document.querySelector('[data-workflow-node="story"] .cv-workflow-attempt')?.textContent.includes('沿用第 1 次结果')`, 'retained result names its original attempt')
  await click('[data-workflow-node="picture"] .cv-workflow-attempts summary')
  await waitFor(`document.querySelector('[data-workflow-node="picture"] .cv-workflow-attempts[open] small')?.textContent.includes('第 1 次执行 · 失败')`, 'prior image attempt expanded')
  assert.deepEqual(await evaluate(`[...document.querySelectorAll('[data-workflow-node="picture"] .cv-workflow-attempts dd')].map(el => el.textContent)`), firstImageTimes)
  assert.match(await evaluate(`document.querySelector('[data-workflow-node="picture"] .cv-workflow-attempt').textContent`), /第 2 次执行/)
  mark('Retry shows the original three phase durations separately from the new attempt and labels reused results')
  await capture('01-retry-recovery.png')
  mark('Failed workflow survives reload; retry preserves completed outputs and frozen inputs, recovers results and keeps later prompt edits')
  await click('button[aria-label="关闭弹窗"]')
  await waitFor(`document.querySelector('[data-node=model] .cv-status')?.textContent === '结果待更新'`, 'later input remains stale')
  await click('[data-node=model] .cv-open-workbench')
  await waitFor(`document.querySelector('.mw-model-info dd')?.textContent === '120'`, 'workflow model renders actual GLB', 20000)
  await capture('02-workflow-model.png')
  await click('button[aria-label="关闭弹窗"]')
  mark('Workflow outputs render in the existing GLB workbench with result provenance')

  const parallelGraph = graph()
  for (const [id, name, x] of [['sibling', '角色图片', 850], ['waiting', '场景图片', 1250]]) {
    parallelGraph.nodes.push(fixtureNode(id, 'image', name, x))
    parallelGraph.edges.push({ id: 'story_' + id, from: 'story', to: id, kind: 'influence' })
  }
  const stopProject = await project('停止与计费提示 · 隔离验收', parallelGraph, { delay_ms: 3000 })
  const beforeStop = await counts()
  await load(stopProject.id); await preview(); await confirm()
  await waitWorkflow(stopProject.id, workflow => workflow.nodes.filter(node => node.status === 'running' && node.type === 'image').length === 2)
  await evaluate("document.dispatchEvent(new Event('visibilitychange'))")
  await waitFor(`document.querySelectorAll('.cv-workflow-run li .running').length === 2 &&
    document.querySelector('[data-workflow-node="waiting"] .pending')?.textContent === '等待名额' &&
    document.querySelector('[data-workflow-node="model"] .pending')?.textContent === '等待上游'`, 'parallel progress and distinct wait reasons')
  assert.deepEqual((await phaseValues('model')).slice(1), ['未开始', '未开始'])
  const waitingPhases = await phaseValues('waiting')
  assert.equal(waitingPhases[2], '未开始')
  await waitFor(`document.querySelectorAll('[data-workflow-node="waiting"] .cv-workflow-times dd')[1].textContent !== ${JSON.stringify(waitingPhases[1])}`, 'elapsed capacity wait advances in the open panel')
  await click('.cv-workflow-run .cv-workflow-buttons button')
  const stopped = await waitWorkflow(stopProject.id)
  assert.equal(stopped.status, 'cancelled'); assert.equal(stopped.uncertain, true)
  assert.equal(stopped.nodes.find(node => node.node_id === 'model').status, 'cancelled')
  assert.equal(stopped.nodes.find(node => node.node_id === 'waiting').status, 'cancelled')
  assert.equal(stopped.nodes.filter(node => node.status === 'interrupted').length, 2)
  await waitFor(`!!document.querySelector('.cv-workflow-ack')`, 'uncertain job acknowledgement')
  const stoppedPhases = await phaseValues('waiting')
  assert.equal(stoppedPhases[2], '未开始')
  assert.equal(await evaluate(`document.querySelector('.cv-workflow-run .primary').disabled`), true)
  assert.match(await evaluate(`document.querySelector('.cv-workflow-cost').textContent`), /计费/)
  await click('.cv-workflow-ack input')
  assert.equal(await evaluate(`document.querySelector('.cv-workflow-run .primary').disabled`), false)
  await load(stopProject.id); await click('.cv-workflow-progress')
  await waitFor(`document.querySelector('.cv-workflow-state')?.textContent === '已停止'`, 'reload stopped workflow')
  assert.deepEqual(await phaseValues('waiting'), stoppedPhases)
  assert.deepEqual(difference(await counts(), beforeStop), { text: 1, image: 2, model3d: 0 })
  await capture('03-stop-and-acknowledgement.png')
  await send('Emulation.setDeviceMetricsOverride', { width: 600, height: 900, deviceScaleFactor: 1, mobile: false })
  await waitFor(`document.querySelector('.cv-workflow-modal').getBoundingClientRect().width <= innerWidth`, 'narrow progress dialog fits viewport')
  assert.ok(await evaluate(`document.querySelector('.cv-workflow-modal .modal-body').scrollWidth <= document.querySelector('.cv-workflow-modal .modal-body').clientWidth + 1`))
  await capture('03-stop-narrow.png')
  await send('Emulation.setDeviceMetricsOverride', { width: 1600, height: 1050, deviceScaleFactor: 1, mobile: false })
  mark('Parallel nodes show capacity and dependency waits. Stopping reconciles both submissions and preserves retry acknowledgement')

  const lostProject = await project('工作流响应恢复 · 隔离验收', graph())
  const beforeLost = await counts()
  await load(lostProject.id); await preview()
  await evaluate(`(() => { const original=window.fetch.bind(window);window.fetch=async(resource,options)=>{
    const url=typeof resource==='string'?resource:resource.url||String(resource),method=options?.method||resource.method||'GET';
    if(url.includes('/canvas/generations')&&method==='GET'&&window.__isolatedLostWorkflow)throw Error('Isolated workflow polling unavailable until reload');
    const response=await original(resource,options);
    if(url.endsWith('/canvas/workflows')&&method==='POST'&&response.ok){window.__isolatedLostWorkflow=await response.clone().json();throw Error('Isolated accepted workflow response unavailable')}
    return response;
  } })()`)
  await click('.cv-workflow-preview .primary')
  await waitFor('!!window.__isolatedLostWorkflow', 'accepted workflow with lost response')
  const accepted = await evaluate('window.__isolatedLostWorkflow')
  assert.equal((await waitWorkflow(lostProject.id)).status, 'completed')
  await load(lostProject.id); await saved(lostProject.id); await click('.cv-workflow-progress')
  await waitFor(`document.querySelector('[data-workflow="${accepted.id}"] .cv-workflow-state')?.textContent === '已完成'`, 'lost response recovery')
  assert.equal((await call('GET', `/api/projects/${lostProject.id}/canvas/workflows`)).length, 1)
  assert.deepEqual(difference(await counts(), beforeLost), { text: 1, image: 1, model3d: 1 })
  await capture('04-lost-workflow-response.png')
  mark('Lost workflow start response and unavailable polling recover after reload without duplicate provider calls')

  const beforeInvalid = await counts()
  const invalid = graph(); invalid.nodes.push(fixtureNode('video', 'video', '未配置的视频服务', 1250, 'Synthetic video fixture'))
  const invalidProject = await project('预检查失败 · 隔离验收', invalid)
  await load(invalidProject.id); await preview()
  await waitFor(`document.querySelector('.cv-workflow-issues')?.textContent.includes('视频生成')`, 'unconfigured provider preflight')
  assert.equal(await evaluate(`document.querySelector('.cv-workflow-preview .primary').disabled`), true)
  const cyclic = graph(); cyclic.nodes = cyclic.nodes.filter(node => node.id !== 'model'); cyclic.edges = [cyclic.edges[0], { id: 'cycle', from: 'picture', to: 'story', kind: 'influence' }]
  const cycleProject = await project('输入循环 · 隔离验收', cyclic)
  await load(cycleProject.id); await preview()
  await waitFor(`document.querySelector('.cv-workflow-issues')?.textContent.includes('循环')`, 'consumed influence cycle')
  assert.equal(await evaluate(`document.querySelector('.cv-workflow-preview .primary').disabled`), true)
  assert.deepEqual(await counts(), beforeInvalid)
  await capture('05-preflight-cycle.png')
  mark('Preflight exposes unconfigured providers and influence cycles before submitting any generation')

  await click('button[aria-label="关闭弹窗"]')
  await evaluate(`(() => { window.__isolatedHidden=true;window.__isolatedPolls=0;const original=window.fetch.bind(window);window.fetch=(resource,options)=>{const url=typeof resource==='string'?resource:resource.url||String(resource);if(url.includes('/canvas/generations/state'))window.__isolatedPolls++;return original(resource,options)};Object.defineProperty(document,'hidden',{configurable:true,get:()=>window.__isolatedHidden});document.dispatchEvent(new Event('visibilitychange')) })()`)
  await sleep(6500)
  assert.equal(await evaluate('window.__isolatedPolls'), 0)
  await evaluate(`window.__isolatedHidden=false;document.dispatchEvent(new Event('visibilitychange'))`)
  await waitFor('window.__isolatedPolls >= 1', 'visibility restores polling immediately')
  await evaluate('delete document.hidden')
  mark('Generation polling pauses while the page is hidden and refreshes immediately on return')

  assert.deepEqual(browser.errors, []); assert.deepEqual(browser.consoleErrors, [])
  await writeFile(path.join(output, 'report.json'), JSON.stringify({ isolation: 'explicit synthetic providers and isolated storage; no paid generation', checks, pageErrors: browser.errors, consoleErrors: browser.consoleErrors }, null, 2))
  console.log(output)
} catch (error) {
  if (browser) await writeFile(path.join(output, 'failure-errors.json'), JSON.stringify({ errors: browser.errors, consoleErrors: browser.consoleErrors }, null, 2))
  await browser?.screenshot(path.join(output, 'failure.png')).catch(() => {})
  if (browser) await writeFile(path.join(output, 'failure-dom.txt'), await browser.evaluate('document.body.innerText').catch(() => ''))
  throw error
} finally { await browser?.close(); server.kill(); await writeFile(path.join(output, 'server.log'), log) }
