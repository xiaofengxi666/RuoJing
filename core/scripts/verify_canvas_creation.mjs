// Real browser + production APIs, isolated storage and explicitly scripted provider fixtures.
// Run after `npm --prefix web run build`: node core/scripts/verify_canvas_creation.mjs [Chromium path]
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { cp, mkdir, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', 'canvas-creation-' + Date.now())
await mkdir(output, { recursive: true })
// Keep lazy-loaded chunks stable even if another workspace task rebuilds web/dist.
const webDist = path.join(output, 'web')
await cp(path.join(root, 'web/dist'), webDist, { recursive: true })
const port = await new Promise(resolve => { const server = createServer(); server.listen(0, '127.0.0.1', () => { const value = server.address().port; server.close(() => resolve(value)) }) })
const base = `http://127.0.0.1:${port}`
const token = 'canvas-creation-fixture-credential-0123456789abcdef'
const env = { ...process.env, RUOJING_HOME: path.join(output, 'data'), RUOJING_AUTH_TOKEN: token, RUOJING_CREATOR_ORIGINS: base, RUOJING_WEB_DIST: webDist, PYTHONIOENCODING: 'utf-8' }
delete env.RUOJING_CREATOR_HOSTS
const child = spawn(process.env.RUOJING_PYTHON || 'python', ['-B', 'scripts/serve_canvas_creation_acceptance.py', '--port', String(port)], { cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
let log = '', browser
child.stdout.on('data', chunk => { log += chunk.toString() }); child.stderr.on('data', chunk => { log += chunk.toString() })
const checks = []
const mark = text => { checks.push(text); console.log('PASS: ' + text) }
const call = async (method, endpoint, body) => {
  const response = await fetch(base + endpoint, { method, headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' }, body: body && JSON.stringify(body) })
  assert.ok(response.ok, `${method} ${endpoint}: ${await response.clone().text()}`)
  return response.json()
}
const waitDocument = async (pid, predicate, label) => {
  for (let attempt = 0; attempt < 100; attempt++) {
    const doc = (await call('GET', `/api/projects/${pid}/canvas`)).doc
    if (predicate(doc)) return doc
    await sleep(100)
  }
  throw Error('Saved canvas assertion timed out: ' + label)
}

try {
  for (let i = 0; i < 100; i++) { try { if ((await fetch(base + '/api/health')).ok) break } catch {} if (child.exitCode !== null) throw Error(log); await sleep(100) }
  const projectDirectory = path.join(output, 'projects')
  await call('PUT', '/api/settings', { creation: { engine: 'web', dimension: '2d', project_directory: projectDirectory } })
  browser = await openBrowser({ executable: process.argv[2] || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe', profile: path.join(output, 'browser'), width: 1600, height: 1050 })
  const { evaluate, waitFor, send, screenshot, click } = browser
  await send('Page.addScriptToEvaluateOnNewDocument', { source: `sessionStorage.setItem('ruojing.session:'+location.origin,${JSON.stringify(token)});localStorage.setItem('ruojing.view','canvas')` })
  await send('Page.navigate', { url: base })
  await waitFor(`!!document.querySelector('.cv-page-empty')`, 'canvas without projects')
  await click('.cv-page-empty button')
  await waitFor(`document.querySelector('.modal-title')?.textContent === '新建项目'`, 'create directly from canvas')
  await click('button[aria-label="关闭弹窗"]')
  assert.equal((await call('GET', '/api/projects')).length, 0)
  assert.ok(await evaluate(`!!document.querySelector('.cv-page-empty') && !document.querySelector('.modal-backdrop')`))
  const fill = async (selector, text) => {
    await waitFor(`!!document.querySelector(${JSON.stringify(selector)}) && !document.querySelector(${JSON.stringify(selector)}).disabled`, 'field ready')
    await evaluate(`document.querySelector(${JSON.stringify(selector)}).focus();document.querySelector(${JSON.stringify(selector)}).select()`)
    await send('Input.insertText', { text })
  }
  await click('.cv-page-empty button')
  await fill('.modal input[maxlength="80"]', '画布起点 · 保留设计')
  await waitFor(`!document.querySelector('.modal-footer .primary')?.disabled`, 'first project ready')
  await click('.modal-footer .primary')
  await waitFor(`!!document.querySelector('.cv-creation-empty') && !document.querySelector('.modal-backdrop')`, 'first project canvas')
  const firstProject = (await call('GET', '/api/projects'))[0]
  assert.equal(firstProject.directory, path.join(projectDirectory, firstProject.name))
  assert.equal(await evaluate(`document.querySelector('.cv-project select').value`), firstProject.id)
  const assistantToggle = '.cv-assistant-toggle'
  const openAssistant = async () => {
    if (!(await evaluate("document.querySelector('.cv-assistant-toggle').getAttribute('aria-expanded') === 'true'"))) await click(assistantToggle)
  }
  const collapseAssistant = async () => {
    if (await evaluate("document.querySelector('.cv-assistant-toggle').getAttribute('aria-expanded') === 'true'")) await click(assistantToggle)
  }
  const assistantSubmit = '.cv-assistant-composer > button.primary'
  const focusAndLibrary = () => evaluate(`[
    document.querySelector('.cv-focus-toggle').getAttribute('aria-pressed'),
    document.querySelector('.cv-palette').getBoundingClientRect().width
  ]`)
  const beforeAssistant = await focusAndLibrary()
  const emptyCanvas = (await call('GET', `/api/projects/${firstProject.id}/canvas`)).doc
  await openAssistant()
  await fill('.cv-instruction', '如何开始设计玩法？')
  const stageWithAssistant = await evaluate("document.querySelector('.cv-stage').clientWidth")
  await collapseAssistant()
  await waitFor("document.querySelector('.cv-palette').getBoundingClientRect().width === 0", 'AI conversation collapsed')
  assert.ok(await evaluate("document.querySelector('.cv-stage').clientWidth") > stageWithAssistant)
  assert.deepEqual(await focusAndLibrary(), beforeAssistant)
  await openAssistant()
  assert.equal(await evaluate("document.querySelector('.cv-instruction').value"), '如何开始设计玩法？')
  await click(assistantSubmit)
  await waitFor(`document.querySelector('.cv-assistant-messages')?.innerText.includes('先确定玩家的目标') && !!document.querySelector('.cv-instruction')`, 'empty canvas question answered')
  assert.deepEqual((await call('GET', `/api/projects/${firstProject.id}/canvas`)).doc, emptyCanvas)
  await click('.cv-focus-toggle')
  const visibleLibrary = await focusAndLibrary()
  assert.equal(visibleLibrary[0], 'true')
  assert.equal(visibleLibrary[1], 0)
  await click('.cv-focus-toggle')
  assert.deepEqual(await focusAndLibrary(), beforeAssistant)
  mark('Empty canvas accepts questions; collapsing and reopening the conversation preserves the draft, and focus mode temporarily gives the canvas full width')

  await evaluate(`[...document.querySelectorAll('.cv-start-actions button')].find(button => button.textContent === '规则模板').click()`)
  const starterCanvas = await waitDocument(firstProject.id, doc => doc?.nodes.length === 3, 'first design saved')
  mark('Canvas creates its first project in the configured directory; cancelling creates nothing and keeps the canvas open')

  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await openAssistant()
  await fill('.cv-instruction', '请新增计分规则')
  await evaluate("document.querySelector('.cv-assistant-composer > button.primary').scrollIntoView({block:'center'})")
  await waitFor(`(() => {
    const submit = document.querySelector('.cv-assistant-composer > button.primary')
    const r = submit.getBoundingClientRect()
    return !submit.disabled && submit.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2))
  })()`, 'mobile submit reachable')
  await click(assistantSubmit)
  await waitFor(`document.querySelector('.cv-proposal')?.innerText.includes('验收计分规则')`, 'canvas-wide proposed node')
  assert.deepEqual((await call('GET', `/api/projects/${firstProject.id}/canvas`)).doc.nodes, starterCanvas.nodes)
  await collapseAssistant()
  await openAssistant()
  assert.ok(await evaluate(`document.querySelector('.cv-proposal')?.innerText.includes('验收计分规则')`))
  await click('.cv-proposal-actions button.primary')
  const firstCanvas = await waitDocument(firstProject.id, doc => doc.nodes.some(node => node.name === '验收计分规则'), 'accepted new rule')
  await click(collapseAssistant)
  mark('Mobile assistant can suggest a node without selection, preserve the proposal across collapse, and add it only after confirmation')

  assert.ok(await evaluate(`(() => { const button=document.querySelector('.cv-new-project'), r=button.getBoundingClientRect();return getComputedStyle(button).display !== 'none' && r.width > 0 && r.left >= 0 && r.right <= innerWidth && document.documentElement.scrollWidth <= innerWidth + 1 })()`))
  await click('.cv-new-project')
  await fill('.modal input[maxlength="80"]', '创作画布 · 界面验收')
  await evaluate(`[...document.querySelectorAll('.modal .segmented button')].find(button => button.textContent === '3D').click()`)
  const blockedDirectory = path.join(output, 'not-a-directory.txt')
  await writeFile(blockedDirectory, 'Isolated invalid project directory fixture')
  await fill('.modal .directory-picker input', blockedDirectory)
  await click('.modal-footer .primary')
  await waitFor(`!!document.querySelector('.modal .error-box') && !document.querySelector('.modal-footer .primary').disabled`, 'creation error stays in dialog')
  assert.equal((await call('GET', '/api/projects')).length, 1)
  assert.equal(await evaluate(`document.querySelector('.cv-project select').value`), firstProject.id)
  await fill('.modal .directory-picker input', projectDirectory)
  await screenshot(path.join(output, '00-create-project-mobile.png'))
  await click('.modal-footer .primary')
  await waitFor(`!!document.querySelector('.cv-creation-empty') && !document.querySelector('.modal-backdrop')`, 'new canvas replaces previous selection')
  const project = (await call('GET', '/api/projects')).find(p => p.name === '创作画布 · 界面验收')
  assert.ok(project)
  assert.equal(project.dimension, '3d')
  assert.equal(await evaluate(`document.querySelector('.cv-project select').value`), project.id)
  assert.equal(await evaluate(`localStorage.getItem('ruojing.lastProject')`), project.id)
  assert.deepEqual((await call('GET', `/api/projects/${firstProject.id}/canvas`)).doc, firstCanvas)
  assert.deepEqual((await call('GET', '/api/acceptance/canvas-creation')).calls, { text: 0, image: 0, model3d: 0 })
  await screenshot(path.join(output, '00-new-canvas-mobile.png'))
  await send('Page.reload')
  await waitFor(`document.querySelector('.cv-project select')?.value === ${JSON.stringify(project.id)} && !!document.querySelector('.cv-creation-empty')`, 'refresh remembers newly created canvas')
  await send('Emulation.setDeviceMetricsOverride', { width: 1600, height: 1050, deviceScaleFactor: 1, mobile: false })
  const saved = async () => (await call('GET', `/api/projects/${project.id}/canvas`)).doc
  mark('Mobile canvas keeps the new-project entry visible; failed creation is retryable, success selects and remembers the new canvas, and the previous design is preserved')
  await waitFor(`!!document.querySelector('.cv-creation-empty')`, 'creation canvas welcome')
  await screenshot(path.join(output, '01-empty-canvas.png'))
  await click('.cv-start-actions button')
  await waitFor(`document.querySelectorAll('.cv-generation-node').length === 4`, 'four generation types')
  // The empty-canvas overlay covers the toolbar until the first nodes have opened.
  const minimapToggle = 'button[aria-label="小地图"]'
  if (await evaluate(`document.querySelector('${minimapToggle}').getAttribute('aria-pressed') === 'true'`)) {
    await click(minimapToggle)
    await waitFor(`document.querySelector('${minimapToggle}').getAttribute('aria-pressed') === 'false'`, 'minimap hidden before interacting with media nodes')
  }
  const input = async (selector, value) => evaluate(`(() => { const el = document.querySelector(${JSON.stringify(selector)}); Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,'value').set.call(el,${JSON.stringify(value)}); el.dispatchEvent(new Event('input',{bubbles:true})); })()`)
  await input('.cv-text .cv-generation-prompt textarea', '写一段用于界面验收的模型提示词')
  await click('.cv-text .cv-generate-button')
  await waitFor(`document.querySelector('.cv-text-output textarea')?.value.includes('界面验收测试文本')`, 'text result', 15000)
  await click('.cv-image .cv-generate-button')
  await waitFor(`document.querySelector('.cv-image-preview img')?.naturalWidth > 0`, 'image result', 15000)
  await click('.cv-model3d .cv-generate-button')
  await waitFor(`document.querySelector('.cv-model3d .cv-status')?.textContent === '已有结果'`, '3D result', 15000)
  await click('.cv-video .cv-generate-button')
  await waitFor(`document.querySelector('.cv-video .cv-generation-error')?.textContent.includes('设置 → 视频生成')`, 'video configuration message')
  mark('Text → image → 3D generation fills real canvas fields; unconfigured video shows an actionable error')
  await click('button[aria-label="适配视图"]')
  await sleep(400)
  await screenshot(path.join(output, '02-generation-canvas.png'))
  await click('.cv-image .cv-image-preview')
  await waitFor(`document.querySelector('.cv-image-lightbox')?.naturalWidth > 0`, 'full-size image preview')
  await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 })
  await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 })
  await waitFor(`!document.querySelector('.modal-backdrop')`, 'close image with Escape')
  await click('.cv-model3d .cv-open-workbench')
  await waitFor(`!!document.querySelector('.model-workbench-modal') && document.querySelector('.mw-model-info dd')?.textContent === '120'`, 'GLB geometry and metadata', 20000)
  await screenshot(path.join(output, '03-model-workbench.png'))
  await evaluate(`[...document.querySelectorAll('.mw-view-buttons button')].find(b => b.textContent === '正面').click()`)
  await evaluate(`[...document.querySelectorAll('.mw-stage-tools button')].find(b => b.textContent === '线框').click()`)
  await click('button[aria-label="播放模型动画"]')
  await waitFor(`!!document.querySelector('button[aria-label="暂停模型动画"]')`, 'embedded animation playback')
  await click('button[aria-label="暂停模型动画"]')
  await evaluate(`[...document.querySelectorAll('.mw-stage-tools button')].find(b => b.textContent === '网格').click()`)
  await click('.mw-properties .cv-generate-button')
  await waitFor(`document.querySelector('.mw-statusbar')?.textContent.includes('合成验收模型 2')`, 'second model candidate', 15000)
  await evaluate(`[...document.querySelectorAll('.mw-tabs button')].find(b => b.textContent.includes('模型候选')).click()`)
  await waitFor(`document.querySelectorAll('.mw-candidates > button').length === 2`, 'candidate history')
  await click('.mw-candidates > button.selected')
  await waitFor(`document.querySelector('.mw-model-info dd')?.textContent === '120'`, 'selected model metadata')
  await click('.mw-candidates > button:last-child')
  await waitFor(`document.querySelector('.mw-statusbar')?.textContent.includes('合成验收模型 1')`, 'select older candidate')
  await waitFor(`!!document.querySelector('.mw-export-button[href]')`, 'download link')
  const url = await evaluate(`document.querySelector('.mw-export-button').href`)
  const download = await fetch(url)
  assert.equal(Buffer.from(await download.arrayBuffer()).subarray(0, 4).toString(), 'glTF')
  mark('Dedicated workbench renders GLB, switches views, toggles wireframe/grid, plays animation, selects candidates and downloads')
  await click('button[aria-label="关闭弹窗"]')
  await waitFor(`document.querySelector('.cv-save')?.textContent === '已保存'`, 'canvas save')
  await sleep(800)
  let document = await saved()
  const model = document.nodes.find(n => n.type === 'model3d')
  assert.equal(model.data.workbench.view, 'front'); assert.equal(model.data.workbench.wireframe, true); assert.equal(model.data.workbench.grid, false)
  const selectedCandidate = model.data.asset_id
  await send('Page.reload', {})
  await waitFor(`document.querySelectorAll('.cv-generation-node').length === 4`, 'reload restores nodes')
  await sleep(2500)
  assert.equal((await saved()).nodes.find(n => n.type === 'model3d').data.asset_id, selectedCandidate)
  await click('.cv-model3d .cv-open-workbench')
  await waitFor(`document.querySelector('.mw-model-info dd')?.textContent === '120'`, 'reload GLB', 15000)
  assert.equal(await evaluate(`[...document.querySelectorAll('.mw-view-buttons button')].find(b => b.textContent === '正面').getAttribute('aria-pressed')`), 'true')
  await send('Emulation.setDeviceMetricsOverride', { width: 600, height: 900, deviceScaleFactor: 1, mobile: false })
  await sleep(500)
  assert.ok(await evaluate(`document.querySelector('.model-workbench-modal').getBoundingClientRect().width <= innerWidth`))
  await screenshot(path.join(output, '04-workbench-narrow.png'))
  await click('button[aria-label="关闭弹窗"]')
  await send('Emulation.setDeviceMetricsOverride', { width: 1600, height: 1050, deviceScaleFactor: 1, mobile: false })
  mark('Refresh preserves nodes, selected historical candidate and workbench settings; narrow layout stays in viewport')

  // Both committed samples contain two seconds of moving test bars.
  const player = "document.querySelector('.cv-video video')"
  async function playSample(name) {
    await waitFor(`${player}?.getAttribute('aria-label') === ${JSON.stringify(name)} && ${player}.readyState >= 1`, 'video metadata')
    const duration = await evaluate(`${player}.duration`)
    assert.ok(Math.abs(duration - 2) < 0.12, name + ' sample duration')
    await evaluate(`(async () => { const v=${player}; v.muted=true; v.currentTime=0; await v.play() })()`)
    await waitFor(`${player}.currentTime > 0.2 && !${player}.paused`, 'video playback advances')
    await evaluate(`${player}.pause()`)
    assert.ok(await evaluate(`${player}.controls && ${player}.paused`))
  }
  for (const ext of ['mp4', 'webm']) {
    const name = 'canvas-motion.' + ext
    const { root: dom } = await send('DOM.getDocument')
    const picker = await send('DOM.querySelector', { nodeId: dom.nodeId, selector: '.cv-video input[type=file]' })
    await send('DOM.setFileInputFiles', { nodeId: picker.nodeId, files: [path.join(root, 'core/scripts/fixtures', name)] })
    await playSample(name)
    await waitDocument(project.id, doc => !!doc.nodes.find(n => n.type === 'video')?.data.asset_id && doc.nodes.find(n => n.type === 'video').data.candidates.length >= (ext === 'mp4' ? 1 : 2), 'video attachment saved')
    const documentTime = await evaluate('performance.timeOrigin')
    await send('Page.reload')
    await waitFor(`performance.timeOrigin !== ${documentTime}`, 'video page reloaded')
    await playSample(name)
  }
  mark('MP4 and WebM upload, advance, pause and replay after refresh')
  await click('button[title="框选工具 (V)"]')
  await evaluate(`(() => { const video=document.querySelector('.cv-video video');video.pause();video.focus() })()`)
  await send('Input.dispatchKeyEvent', { type: 'keyDown', key: ' ', code: 'Space', windowsVirtualKeyCode: 32 })
  assert.equal(await evaluate(`document.querySelector('.cv-stage').classList.contains('tool-pan')`), false)
  await send('Input.dispatchKeyEvent', { type: 'keyUp', key: ' ', code: 'Space', windowsVirtualKeyCode: 32 })
  await waitFor(`!document.querySelector('.cv-video video').paused`, 'native Space key controls video')
  await click('button[aria-label="适配视图"]')
  await sleep(400)
  await screenshot(path.join(output, '05-all-media.png'))
  await waitFor(`document.querySelector('.cv-save')?.textContent === '已保存'`, 'save before drag')
  const beforeDrag = (await saved()).nodes.find(n => n.type === 'text')
  const handle = await evaluate(`(() => { const r=document.querySelector('.cv-text .cv-node-head').getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2} })()`)
  await send('Input.dispatchMouseEvent', { type: 'mousePressed', ...handle, button: 'left', clickCount: 1 })
  await send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: handle.x + 80, y: handle.y + 45, button: 'left', buttons: 1 })
  await send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: handle.x + 80, y: handle.y + 45, button: 'left', clickCount: 1 })
  await waitFor(`document.querySelector('.cv-save')?.textContent === '已保存'`, 'save dragged node')
  const afterDrag = (await saved()).nodes.find(n => n.type === 'text')
  assert.ok(afterDrag.x !== beforeDrag.x || afterDrag.y !== beforeDrag.y)
  await click('button[aria-label="撤销"]')
  await waitFor(`document.querySelector('.cv-save')?.textContent === '已保存'`, 'save undo')
  const undone = (await saved()).nodes.find(n => n.type === 'text')
  assert.equal(undone.x, beforeDrag.x); assert.equal(undone.y, beforeDrag.y)
  mark('Image lightbox and native video keyboard controls work; generation nodes drag and undo correctly')

  // Input freshness is tested through actual edits, including the state of
  // downstream nodes whose old outputs have not yet changed.
  const textPrompt = undone.data.prompt
  await input('.cv-text .cv-generation-prompt textarea', textPrompt + '（新的输入）')
  await waitFor(`['text','image','model3d'].every(type => document.querySelector('.cv-'+type+' .cv-status')?.textContent === '结果待更新')`, 'upstream staleness propagates')
  assert.match(await evaluate(`document.querySelector('.cv-image .cv-generation-stale')?.textContent`), /上游/)
  await evaluate(`document.querySelector('.cv-text .cv-generation-provenance').open = true`)
  assert.equal(await evaluate(`document.querySelector('.cv-text textarea[aria-label="生成时的完整提示词"]').value`), textPrompt)
  await screenshot(path.join(output, '06-stale-inputs.png'))
  await input('.cv-text .cv-generation-prompt textarea', textPrompt)
  await waitFor(`['text','image','model3d'].every(type => document.querySelector('.cv-'+type+' .cv-status')?.textContent === '已有结果')`, 'reverting input restores freshness')
  mark('Input edits mark the source and dependent results stale, preserve submitted inputs, and clear when reverted')

  // The request reaches the real fixture backend, but its response and subsequent
  // polls are deliberately unavailable until reload. No paid providers are called.
  const originalImage = (await saved()).nodes.find(n => n.type === 'image')
  await input('.cv-image .cv-generation-prompt textarea', '第二次生成的隔离测试提示词')
  await waitDocument(project.id, doc => doc.nodes.find(n => n.type === 'image').data.prompt === '第二次生成的隔离测试提示词', 'regeneration prompt')
  await evaluate(`(() => {
    const originalFetch = window.fetch.bind(window)
    window.fetch = async (resource, options) => {
      const url = typeof resource === 'string' ? resource : resource.url || String(resource)
      const method = options?.method || resource.method || 'GET'
      if (url.includes('/canvas/generations') && method === 'GET' && window.__isolatedLostJob) throw Error('Isolated fixture: polling unavailable until reload')
      const response = await originalFetch(resource, options)
      if (url.endsWith('/canvas/generations') && method === 'POST' && response.ok) {
        window.__isolatedLostJob = await response.clone().json()
        throw Error('Isolated fixture: accepted submission response unavailable')
      }
      return response
    }
  })()`)
  await click('.cv-image .cv-generate-button')
  await waitFor(`!!window.__isolatedLostJob`, 'fixture submission accepted')
  const lostJob = await evaluate('window.__isolatedLostJob')
  assert.equal(lostJob.previous_job_id, originalImage.data.job_id)
  await input('.cv-image .cv-generation-prompt textarea', '生成期间继续编辑，必须保留')
  const interruptedDoc = await waitDocument(project.id, doc => doc.nodes.find(n => n.type === 'image').data.prompt === '生成期间继续编辑，必须保留', 'later prompt edit')
  assert.equal(interruptedDoc.nodes.find(n => n.type === 'image').data.job_id, originalImage.data.job_id)
  await send('Page.reload', {})
  await waitFor(`document.querySelectorAll('.cv-generation-node').length === 4`, 'creation nodes reload')
  const recovered = await waitDocument(project.id, doc => doc.nodes.find(n => n.type === 'image').data.applied_job_id === lostJob.id, 'regeneration result recovery')
  const recoveredImage = recovered.nodes.find(n => n.type === 'image')
  assert.notEqual(recoveredImage.data.asset_id, originalImage.data.asset_id)
  assert.equal(recoveredImage.data.prompt, '生成期间继续编辑，必须保留')
  assert.ok(recoveredImage.data.candidates.includes(originalImage.data.asset_id))
  await waitFor(`document.querySelector('.cv-image .cv-status')?.textContent === '结果待更新'`, 'recovered result retains input mismatch')
  await screenshot(path.join(output, '07-recovered-regeneration.png'))
  await send('Page.reload', {})
  await waitFor(`document.querySelectorAll('.cv-generation-node').length === 4`, 'second reload')
  await sleep(2200)
  assert.equal((await saved()).nodes.find(n => n.type === 'image').data.asset_id, recoveredImage.data.asset_id)
  mark('A lost regeneration response recovers the new result after reload, preserves later edits and prior candidates, and never resubmits')

  const aiEditButton = '.cv-selection-toolbar [aria-label="AI 编辑所选节点"]'
  const checkSelectionAI = async nodes => {
    await click(aiEditButton)
    await waitFor(`document.querySelector('.cv-assistant-toggle')?.getAttribute('aria-expanded') === 'true' && document.querySelectorAll('.cv-chosen > span').length === ${nodes.length}`, 'AI editor opens for the selection')
    const names = await evaluate(`[...document.querySelectorAll('.cv-chosen > span')].map(el => el.textContent).sort()`)
    assert.deepEqual(names, nodes.map(n => n.name).sort())
    await click(collapseAssistant)
  }
  const beforeGrouping = await saved()
  await click('.cv-text .cv-node-head strong')
  const imageHead = await evaluate(`(() => { const r = document.querySelector('.cv-image .cv-node-head strong').getBoundingClientRect(); return { x: r.x + r.width / 2, y: r.y + r.height / 2 } })()`)
  await send('Input.dispatchMouseEvent', { type: 'mousePressed', ...imageHead, button: 'left', clickCount: 1, modifiers: 8 })
  await send('Input.dispatchMouseEvent', { type: 'mouseReleased', ...imageHead, button: 'left', clickCount: 1, modifiers: 8 })
  await checkSelectionAI(beforeGrouping.nodes.filter(n => n.type === 'text' || n.type === 'image'))
  await evaluate('document.activeElement?.blur()')
  await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'a', code: 'KeyA', modifiers: 2, windowsVirtualKeyCode: 65 })
  await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'a', code: 'KeyA', windowsVirtualKeyCode: 65 })
  await click('.cv-selection-toolbar [aria-label="创建分组"]')
  await waitFor(`!!document.querySelector('.cv-expanded-group.active') && !document.querySelector('.cv-selection-frame')`, 'temporary selection becomes a group')
  const grouped = await waitDocument(project.id, doc => doc.nodes.every(n => n.layout_group === '分组1'), 'persist only group membership')
  assert.deepEqual(grouped.nodes.map(n => [n.id, n.x, n.y]), beforeGrouping.nodes.map(n => [n.id, n.x, n.y]))
  assert.deepEqual(grouped.edges, beforeGrouping.edges)
  await send('Page.reload')
  await waitFor(`document.querySelector('.cv-group-label b')?.textContent === '4' && !document.querySelector('.cv-selection-toolbar')`, 'group remains visible without a selection')
  await click('.cv-group-label')
  await waitFor(`!!document.querySelector('.cv-selection-toolbar [aria-label="取消分组"]')`, 'select the saved group')
  await checkSelectionAI(grouped.nodes)
  await click('.cv-selection-toolbar [aria-label="取消分组"]')
  await waitFor(`!document.querySelector('.cv-expanded-group') && !!document.querySelector('.cv-selection-frame')`, 'ungroup returns to the temporary selection')
  const ungrouped = await waitDocument(project.id, doc => doc.nodes.every(n => !n.layout_group), 'ungroup saved')
  assert.deepEqual(ungrouped.nodes, beforeGrouping.nodes)
  assert.deepEqual(ungrouped.edges, beforeGrouping.edges)
  mark('A group keeps its name, count, nodes and links across reload; ungrouping returns the nodes to the dashed selection')
  mark('AI edit opens for the two selected media nodes and for all four members of a saved group')

  const scopedProject = await call('POST', '/api/projects', { name: '子图操作 · 隔离回归', engine: 'web', dimension: '2d' })
  const scopedNode = (id, name, x, y, group) => ({ id, name, type: 'note', x, y, layout_group: group, group_collapsed: true, data: { text: 'Isolated interaction fixture' } })
  await call('PUT', `/api/projects/${scopedProject.id}/canvas`, { doc: { version: 1, removed: [], edges: [], viewport: { x: 100, y: 160, zoom: 1 }, nodes: [
    scopedNode('visible_one', '当前节点一', 200, 100, '当前组'), scopedNode('visible_two', '当前节点二', 600, 100, '当前组'),
    scopedNode('hidden_one', '隐藏节点一', 1000, 100, '其他组'), scopedNode('hidden_two', '隐藏节点二', 200, 100, '其他组'),
  ] } })
  // Reload lets the normal project list discover the newly created fixture.
  await evaluate(`localStorage.setItem('ruojing.canvasProject', ${JSON.stringify(scopedProject.id)});localStorage.setItem('ruojing.lastProject', ${JSON.stringify(scopedProject.id)})`)
  await send('Page.reload', {})
  await waitFor(`!!document.querySelector('.cv-group-card[data-group="当前组"]')`, 'scoped fixture loaded')
  await click('.cv-group-card[data-group="当前组"] button:last-child')
  await waitFor(`document.querySelector('.cv-breadcrumb')?.textContent.includes('当前组') && document.querySelectorAll('.cv-node').length === 2`, 'enter isolated subgraph')
  const scopeDoc = await waitDocument(scopedProject.id, doc => doc.nodes.filter(n => n.layout_group === '当前组').every(n => !n.group_collapsed), 'expanded active group')
  const hiddenNodes = scopeDoc.nodes.filter(n => n.layout_group === '其他组')
  const hiddenUnchanged = doc => assert.deepEqual(doc.nodes.filter(n => n.layout_group === '其他组'), hiddenNodes)
  const press = async (key, code, windowsVirtualKeyCode, modifiers = 0) => {
    await evaluate(`document.activeElement?.blur()`)
    await send('Input.dispatchKeyEvent', { type: 'keyDown', key, code, windowsVirtualKeyCode, modifiers })
    await send('Input.dispatchKeyEvent', { type: 'keyUp', key, code, windowsVirtualKeyCode, modifiers: 0 })
  }
  await press('a', 'KeyA', 65, 2)
  await waitFor(`document.querySelectorAll('.cv-node.selected').length === 2`, 'select only subgraph nodes')
  await press('ArrowRight', 'ArrowRight', 39)
  hiddenUnchanged(await waitDocument(scopedProject.id, doc => doc.nodes.find(n => n.id === 'visible_one').x === 204, 'scoped keyboard move'))
  await press('Delete', 'Delete', 46)
  hiddenUnchanged(await waitDocument(scopedProject.id, doc => doc.nodes.length === 2, 'scoped deletion'))
  await click('button[aria-label="撤销"]')
  const beforeLayout = await waitDocument(scopedProject.id, doc => doc.nodes.length === 4, 'undo scoped deletion')
  const groupPositions = doc => doc.nodes.filter(n => n.layout_group === '当前组').map(n => [n.id, n.x, n.y])
  await click('button[aria-label="整理布局"]')
  hiddenUnchanged(await waitDocument(scopedProject.id, doc => JSON.stringify(groupPositions(doc)) !== JSON.stringify(groupPositions(beforeLayout)), 'scoped layout'))
  await screenshot(path.join(output, '08-subgraph-scope.png'))
  mark('Subgraph select-all, keyboard movement, deletion, undo and layout leave other groups unchanged')

  // Restore the overlap: the hidden group's member occupies the same world
  // rectangle as a visible card, which previously leaked into marquee selection.
  await click('button[aria-label="撤销"]')
  await waitDocument(scopedProject.id, doc => JSON.stringify(groupPositions(doc)) === JSON.stringify(groupPositions(beforeLayout)), 'restore overlapping fixture')
  await press('Escape', 'Escape', 27)
  await click('button[aria-label="适配视图"]')
  await sleep(200)
  const marquee = await evaluate(`(() => { const rects=[...document.querySelectorAll('.cv-node')].map(el=>el.getBoundingClientRect()); return {x1:Math.min(...rects.map(r=>r.left))-8,y1:Math.min(...rects.map(r=>r.top))-8,x2:Math.max(...rects.map(r=>r.right))+8,y2:Math.max(...rects.map(r=>r.bottom))+8} })()`)
  await send('Input.dispatchMouseEvent', { type: 'mousePressed', x: marquee.x1, y: marquee.y1, button: 'left', clickCount: 1, modifiers: 8 })
  await send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: marquee.x2, y: marquee.y2, button: 'left', buttons: 1, modifiers: 8 })
  await waitFor(`!!document.querySelector('.cv-marquee') && !document.querySelector('.cv-selection-toolbar')`, 'live marquee before release')
  await send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: marquee.x2, y: marquee.y2, button: 'left', clickCount: 1, modifiers: 8 })
  await waitFor(`document.querySelectorAll('.cv-node.selected').length === 2 && !!document.querySelector('.cv-selection-toolbar') && !document.querySelector('.cv-marquee')`, 'marquee settles on the two visible cards')
  const selectionGeometry = () => evaluate(`(() => {
    const cards = [...document.querySelectorAll('.cv-node.selected')].map(el => el.getBoundingClientRect())
    const frame = document.querySelector('.cv-selection-frame').getBoundingClientRect()
    const bar = document.querySelector('.cv-selection-toolbar').getBoundingClientRect()
    return {
      padding: [Math.min(...cards.map(r => r.left)) - frame.left, frame.right - Math.max(...cards.map(r => r.right)),
        Math.min(...cards.map(r => r.top)) - frame.top, frame.bottom - Math.max(...cards.map(r => r.bottom))],
      centered: Math.abs(bar.left + bar.width / 2 - frame.left - frame.width / 2) < 1,
      above: bar.bottom < frame.top, width: bar.width, height: bar.height, x: frame.left + frame.width / 2, y: frame.top + 8,
    }
  })()`)
  const beforeZoom = await selectionGeometry()
  assert.ok(beforeZoom.centered && beforeZoom.above)
  assert.ok(beforeZoom.padding.every(value => value >= 16 && Math.abs(value - beforeZoom.padding[0]) < 1))
  await screenshot(path.join(output, '08-marquee-selection.png'))
  await click('button[aria-label="缩小"]')
  await waitFor(`document.querySelector('.cv-zoom').textContent === '80%'`, 'zoom the selection')
  const afterZoom = await selectionGeometry()
  assert.deepEqual([afterZoom.width, afterZoom.height], [beforeZoom.width, beforeZoom.height])
  assert.ok(afterZoom.padding.every((value, i) => Math.abs(value - beforeZoom.padding[i]) < 1))
  assert.deepEqual(await evaluate(`[...document.querySelectorAll('.cv-selection-toolbar button')].map(b => b.getAttribute('aria-label'))`),
    ['整理', 'AI 编辑所选节点', '批量下载', '创建分组', '存为组合资产'])
  assert.equal(await evaluate(`document.querySelector(${JSON.stringify(aiEditButton)}).disabled`), true)
  await send('Input.dispatchMouseEvent', { type: 'mousePressed', x: afterZoom.x, y: afterZoom.y, button: 'left', clickCount: 1 })
  await send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: afterZoom.x + 24, y: afterZoom.y + 16, button: 'left', buttons: 1 })
  await send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: afterZoom.x + 24, y: afterZoom.y + 16, button: 'left', clickCount: 1 })
  hiddenUnchanged(await waitDocument(scopedProject.id, doc => ['visible_one', 'visible_two'].every(id => {
    const start = beforeLayout.nodes.find(n => n.id === id), moved = doc.nodes.find(n => n.id === id)
    return moved.x === start.x + 30 && moved.y === start.y + 20
  }), 'drag both nodes from the selection padding'))
  mark('The released marquee wraps the cards, its toolbar and padding keep their size at 80% zoom, and dragging the frame moves only the selection')
  await press('Delete', 'Delete', 46)
  hiddenUnchanged(await waitDocument(scopedProject.id, doc => doc.nodes.length === 2, 'marquee deletion excludes hidden overlap'))
  assert.ok(await evaluate(`!document.querySelector('.cv-selection-frame, .cv-selection-toolbar')`))
  await click('button[aria-label="撤销"]')
  await waitDocument(scopedProject.id, doc => doc.nodes.length === 4, 'undo marquee deletion')
  await click('.cv-breadcrumb button')
  await evaluate(`[...document.querySelectorAll('.cv-workspace-actions > button')].find(button => button.textContent === '退出专注')?.click()`)
  await waitFor(`!!document.querySelector('input[aria-label="搜索画布节点"]')`, 'search available')
  await press('a', 'KeyA', 65, 2)
  await evaluate(`(() => { const el=document.querySelector('input[aria-label="搜索画布节点"]'); Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(el,'当前节点一'); el.dispatchEvent(new Event('input',{bubbles:true})); })()`)
  await waitFor(`document.querySelectorAll('.cv-node').length === 1`, 'filter narrows existing selection')
  await press('Delete', 'Delete', 46)
  const filteredDoc = await waitDocument(scopedProject.id, doc => !doc.nodes.some(n => n.id === 'visible_one'), 'filtered deletion')
  assert.equal(filteredDoc.nodes.length, 3)
  hiddenUnchanged(filteredDoc)
  mark('Marquee excludes hidden overlapping nodes, and filtering removes hidden nodes from an existing selection')

  const published = await call('POST', '/api/projects', { name: '药园试玩', description: '到药园找药草', engine: 'web', dimension: '2d' })
  await evaluate(`localStorage.setItem('ruojing.lastProject', ${JSON.stringify(published.id)})`)
  await send('Page.reload')
  await waitFor(`document.querySelector('.cv-project select')?.value === ${JSON.stringify(published.id)} && !!document.querySelector('.cv-node')`, 'new project brief')
  await click('.cv-open-project')
  await waitFor("!!document.querySelector('#project-tab-team')", 'project tabs ready')
  await click('#project-tab-team')
  await waitFor("!!document.querySelector('.project-page.is-team')", 'creator opening the game')
  const publish = heal => call('POST', '/api/acceptance/canvas-publication', { pid: published.id, heal })
  const initialVersion = await publish(20)
  const initialGame = await waitDocument(published.id, doc => doc?.game_source_revision === initialVersion.revision, 'creation filled the canvas')
  const potion = initialGame.nodes.find(n => n.name === '药水')
  const level = initialGame.nodes.find(n => n.name === '药园')
  assert.equal(potion.data.items[0].value, 20)
  assert.ok(initialGame.nodes.some(n => n.name === '药师') && initialGame.nodes.some(n => n.type === 'params'))
  assert.ok(initialGame.edges.some(e => e.from === potion.id && e.to === level.id))
  await evaluate("localStorage.setItem('ruojing.canvasCompact', 'off')")
  await send('Page.reload')
  const healSelector = `[data-node="${potion.id}"] input.cv-num`
  await waitFor(`!!document.querySelector('[data-node="${potion.id}"]')`, 'item on canvas')
  await press('!', 'Digit1', 49, 8)
  await waitFor(`!!document.querySelector(${JSON.stringify(healSelector)})`, 'produced game visible on opening canvas')
  await fill(healSelector, '30')
  await waitDocument(published.id, doc => doc?.nodes.find(n => n.id === potion.id)?.data.items[0].value === 30, 'local potion edit saved')
  const nextVersion = await publish(25)
  await waitFor("document.querySelector('.modal-title')?.textContent === '游戏已更新 · 核对画布改动'", 'live publication conflicts with local edit')
  const choices = await evaluate("[...document.querySelectorAll('.cv-merge-fields fieldset label code')].map(el => el.textContent)")
  assert.deepEqual(choices, ['30', '25'])
  await click('.cv-merge-fields input[type=radio]')
  await click('.modal-footer .primary')
  const kept = await waitDocument(published.id, doc => doc?.game_source_revision === nextVersion.revision, 'conflict resolution persisted')
  const keptPotion = kept.nodes.find(n => n.id === potion.id)
  assert.equal(keptPotion.data.items[0].value, 30)
  assert.equal(keptPotion.synced.items[0].value, 25)
  await send('Page.reload')
  await waitFor(`document.querySelector(${JSON.stringify(healSelector)})?.value === '30'`, 'reopen preserves resolution')
  assert.deepEqual(kept.nodes.map(n => n.id), initialGame.nodes.map(n => n.id))
  mark('Finished creation populates real item, character, level and value nodes; an open canvas offers both conflicting values and preserves the chosen value after reload')

  const snapshot = await call('GET', '/api/acceptance/canvas-creation')
  assert.deepEqual(snapshot.calls, { text: 1, image: 2, model3d: 2 })
  assert.deepEqual(browser.errors, [])
  const report = { checks, syntheticProviders: true, providerCalls: snapshot.calls, errors: browser.errors, consoleErrors: browser.consoleErrors, output }
  await writeFile(path.join(output, 'report.json'), JSON.stringify(report, null, 2))
  console.log(JSON.stringify(report, null, 2))
} catch (error) {
  if (browser) {
    await browser.screenshot(path.join(output, 'failure.png')).catch(() => {})
    await writeFile(path.join(output, 'failure-dom.txt'), await browser.evaluate('document.body.innerText').catch(() => ''))
    await writeFile(path.join(output, 'failure-errors.json'), JSON.stringify({ errors: browser.errors, consoleErrors: browser.consoleErrors }, null, 2))
  }
  await writeFile(path.join(output, 'server.log'), log)
  console.error('Acceptance artifacts:', output)
  throw error
} finally { if (browser) await browser.close(); child.kill(); await writeFile(path.join(output, 'server.log'), log) }
