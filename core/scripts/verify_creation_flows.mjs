// Production APIs + a real browser; execution is held before any model or paid service call.
// Run after `npm --prefix web run build`: node core/scripts/verify_creation_flows.mjs [Chromium path]
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { cp, mkdir, readFile, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { createNode, emptyDoc } from '../../web/src/canvas.ts'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', 'creation-flows-' + Date.now())
await mkdir(output, { recursive: true })
const webDist = path.join(output, 'web')
await cp(process.env.RUOJING_WEB_DIST || path.join(root, 'web/dist'), webDist, { recursive: true })
const port = await new Promise(resolve => { const server = createServer(); server.listen(0, '127.0.0.1', () => {
  const value = server.address().port; server.close(() => resolve(value))
}) })
const base = `http://127.0.0.1:${port}`, token = 'creation-flows-fixture-credential-0123456789abcdef'
const env = { ...process.env, RUOJING_HOME: path.join(output, 'data'), RUOJING_AUTH_TOKEN: token,
  RUOJING_CREATOR_ORIGINS: base, RUOJING_WEB_DIST: webDist, PYTHONIOENCODING: 'utf-8' }
delete env.RUOJING_CREATOR_HOSTS
const child = spawn(process.env.RUOJING_PYTHON || 'python', ['-B', 'scripts/serve_iteration_acceptance.py', '--output', env.RUOJING_HOME, '--port', String(port)], {
  cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'],
})
let log = '', browser
child.stdout.on('data', chunk => { log += chunk.toString() }); child.stderr.on('data', chunk => { log += chunk.toString() })
const checks = [], mark = text => { checks.push(text); console.log('PASS: ' + text) }
const call = async (method, endpoint, body) => {
  const response = await fetch(base + endpoint, { method, headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' }, body: body && JSON.stringify(body) })
  assert.ok(response.ok, `${method} ${endpoint}: ${await response.clone().text()}`)
  return response.json()
}

try {
  for (let i = 0; i < 100; i++) {
    try { if ((await fetch(base + '/api/health')).ok) break } catch {}
    if (child.exitCode !== null) throw Error(log)
    await sleep(100)
  }
  await call('PUT', '/api/settings', { creation: { engine: 'web', dimension: '2d', mode: 'agent', project_directory: path.join(output, 'projects') }, appearance: { theme: 'dark' } })
  // The seeded example contains a game. Opening it would request model-based canvas extraction.
  const projectA = await call('POST', '/api/projects', { name: '空白项目切换验收', engine: 'web', dimension: '2d' })
  const projectB = await call('POST', '/api/projects', { name: '素材交接验收', engine: 'web', dimension: '2d' })
  const briefProject = await call('POST', '/api/projects', {
    name: '空白画布简介验收', engine: 'web', dimension: '2d', description: '飞船躲避行星并收集能量',
  })
  await call('PUT', `/api/projects/${briefProject.id}/canvas`, { doc: emptyDoc() })
  const image = await call('POST', `/api/projects/${projectB.id}/uploads`, {
    name: 'selected-character.webp', data: (await readFile(path.join(root, 'web/public/mascot.webp'))).toString('base64'),
  })
  const doc = emptyDoc(), text = createNode('text', -450, -220, '收集规则'), portrait = createNode('image', 0, -220, '玩家角色贴图')
  const game = createNode('game', 450, -220, '宝石收集游戏'), missing = createNode('text', -450, -500, '待生成引用'), unrelated = createNode('text', 0, -500, '未连入的参考')
  text.data.output_text = '收集五颗宝石后显示胜利；触碰障碍扣除一条生命。'
  portrait.data.asset_id = image.id; portrait.data.candidates = [image.id]
  missing.collapsed = true; unrelated.collapsed = true; unrelated.data.output_text = 'DISCONNECTED_MUST_NOT_APPEAR'
  doc.nodes = [text, portrait, game, missing, unrelated]
  await call('PUT', `/api/projects/${projectB.id}/canvas`, { doc })

  browser = await openBrowser({ executable: process.argv[2] || process.env.RUOJING_BROWSER || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe', profile: path.join(output, 'browser'), width: 1600, height: 1050 })
  const { send, evaluate, waitFor, click, screenshot } = browser
  await send('Page.addScriptToEvaluateOnNewDocument', { source: `
    sessionStorage.setItem('ruojing.session:'+location.origin,${JSON.stringify(token)});
    if(!sessionStorage.getItem('creation-fixture-initialized')) {
      sessionStorage.setItem('creation-fixture-initialized','1');
      localStorage.setItem('ruojing.view','project'); localStorage.setItem('ruojing.tab','team');
      localStorage.setItem('ruojing.canvasProject',${JSON.stringify(projectA.id)});
      localStorage.setItem('ruojing.lastProject',${JSON.stringify(projectB.id)});
    }` })
  await send('Page.navigate', { url: base })
  const fill = async (selector, value) => {
    await waitFor(`!!document.querySelector(${JSON.stringify(selector)}) && !document.querySelector(${JSON.stringify(selector)}).disabled`, 'editable field')
    await evaluate(`document.querySelector(${JSON.stringify(selector)}).focus();document.querySelector(${JSON.stringify(selector)}).select()`)
    await send('Input.insertText', { text: value })
  }
  const clickReady = async selector => {
    await evaluate(`document.querySelector(${JSON.stringify(selector)})?.scrollIntoView({block:'center'})`)
    // Home composer height animates when attachments arrive. Click after its control stops moving.
    await waitFor(`(() => {const el=document.querySelector(${JSON.stringify(selector)});if(!el||el.disabled)return false;const r=el.getBoundingClientRect(),box=[r.x,r.y,r.width,r.height].join(',');const ready=window.flowClickBox===box;window.flowClickBox=box;return ready})()`, 'stable enabled control')
    await click(selector)
  }
  const settledCanvas = async () => {
    // Initial fit updates the viewport on the next frame; finish its autosave before leaving.
    await evaluate(`new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))`)
    await waitFor(`document.querySelector('.cv-save')?.textContent === '已保存' && !document.querySelector('.modal-backdrop')`, 'canvas autosave settled')
  }
  const reloadCanvas = async () => {
    const before = await evaluate('performance.timeOrigin')
    await browser.reload()
    await waitFor(`performance.timeOrigin !== ${before} && !!document.querySelector('.cv-stage')`, 'reloaded canvas mounted')
  }
  const selectProject = async pid => {
    await settledCanvas()
    await evaluate(`(() => {window.previousCanvasStage=document.querySelector('.cv-stage');const el=document.querySelector('.cv-project select');Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype,'value').set.call(el,${JSON.stringify(pid)});el.dispatchEvent(new Event('change',{bubbles:true}))})()`)
    await waitFor(`document.querySelector('.cv-project select')?.value === ${JSON.stringify(pid)} && !!document.querySelector('.cv-stage') && document.querySelector('.cv-stage') !== window.previousCanvasStage`, 'selected canvas')
    await settledCanvas()
  }
  const retry = async () => {
    await waitFor(`!!document.querySelector('.creation-recovery .primary') && !document.querySelector('.creation-recovery .primary').disabled`, 'retry ready')
    await clickReady('.creation-recovery .primary')
  }
  await waitFor(`!!document.querySelector('#project-tab-team')`, 'project view')
  if (await evaluate('!!document.querySelector(".chat-workspace")')) await click('[aria-label="工作台导航"]')
  await click('.rail button[aria-label="创作画布"]')
  await waitFor(`document.querySelector('.cv-project select')?.value === ${JSON.stringify(projectB.id)} && document.querySelectorAll('.cv-generation-node').length === 4`, 'global project wins over old canvas preference')
  await selectProject(projectA.id)
  await waitFor(`localStorage.getItem('ruojing.lastProject') === ${JSON.stringify(projectA.id)}`, 'canvas selection updates global project')
  await reloadCanvas()
  await waitFor(`document.querySelector('.cv-project select')?.value === ${JSON.stringify(projectA.id)} && !!document.querySelector('.cv-stage')`, 'selection survives reload')
  await selectProject(projectB.id)
  mark('Canvas follows the current project, updates the global selection and preserves it after refresh')

  await selectProject(briefProject.id)
  const loadBrief = '.cv-start-actions [aria-label="载入项目简介"]'
  assert.ok(await evaluate(`document.querySelector('.cv-project-brief')?.textContent.includes(${JSON.stringify(briefProject.description)})`))
  assert.equal((await call('GET', `/api/projects/${briefProject.id}/canvas`)).doc.nodes.length, 0)
  await clickReady(loadBrief)
  await waitFor(`document.querySelector('.cv-game [aria-label="游戏玩法"]')?.value === ${JSON.stringify(briefProject.description)}`, 'load brief from saved empty canvas')
  await settledCanvas()
  const savedBrief = (await call('GET', `/api/projects/${briefProject.id}/canvas`)).doc
  assert.equal(savedBrief.nodes.length, 1)
  assert.equal(savedBrief.nodes[0].data.summary, briefProject.description)
  const editedBrief = '收集三个蓝色星环'
  const savedBadgeWidth = await evaluate(`document.querySelector('.cv-command-row > .cv-save').offsetWidth`)
  await fill('.cv-game [aria-label="游戏玩法"]', editedBrief)
  await waitFor(`document.querySelector('.cv-command-row > .cv-save-pending')?.offsetWidth === ${savedBadgeWidth}`, 'pending and saved indicators occupy the same toolbar space')
  await selectProject(projectA.id)
  await selectProject(briefProject.id)
  assert.equal(await evaluate(`document.querySelector('.cv-game [aria-label="游戏玩法"]').value`), editedBrief)
  await clickReady('.cv-game .cv-node-close')
  await waitFor(`!!document.querySelector(${JSON.stringify(loadBrief)})`, 'cleared saved canvas')
  await settledCanvas()
  await reloadCanvas()
  await waitFor(`document.querySelector('.cv-project select')?.value === ${JSON.stringify(briefProject.id)} && !!document.querySelector(${JSON.stringify(loadBrief)})`, 'empty canvas remains empty after refresh')
  assert.equal((await call('GET', `/api/projects/${briefProject.id}/canvas`)).doc.nodes.length, 0)
  await clickReady(loadBrief)
  await waitFor(`document.querySelector('.cv-game [aria-label="游戏玩法"]')?.value === ${JSON.stringify(briefProject.description)}`, 'restore the project brief')
  await settledCanvas()
  await selectProject(projectB.id)
  mark('Saved empty canvases show the project brief, restore it on request, and preserve edits after switching projects')

  await fill('.cv-game [aria-label="游戏玩法"]', 'WASD 移动，收集宝石，完成后显示胜利并可重新开始。')
  await fill('.cv-game [aria-label="胜负条件"]', '收集五颗宝石获胜，生命归零失败。')
  const wire = async source => {
    const point = async selector => evaluate(`(() => {const r=document.querySelector(${JSON.stringify(selector)}).getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2}})()`)
    const from = await point(`[data-node="${source}"] [data-port-out] .cv-dot`)
    const to = await point(`[data-node="${game.id}"] [data-port-in] .cv-dot`)
    await send('Input.dispatchMouseEvent', { type: 'mousePressed', ...from, button: 'left', clickCount: 1 })
    for (let step = 1; step <= 5; step++) await send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: from.x + (to.x - from.x) * step / 5, y: from.y + (to.y - from.y) * step / 5, button: 'left', buttons: 1 })
    await send('Input.dispatchMouseEvent', { type: 'mouseReleased', ...to, button: 'left', clickCount: 1 })
    await waitFor(`!!document.querySelector('[data-node="${source}"] [data-port-out] .filled')`, 'wire connected to game')
  }
  // At this zoom the minimap can cover the game node's submit button.
  if (await evaluate(`!!document.querySelector('button[aria-label="小地图"][aria-pressed=true]')`)) {
    await clickReady('button[aria-label="小地图"]')
    await waitFor(`!!document.querySelector('button[aria-label="小地图"][aria-pressed=false]')`, 'minimap closed')
  }
  await wire(text.id); await wire(portrait.id); await wire(missing.id)
  await clickReady('.cv-game-start')
  await waitFor(`document.querySelector('.cv-game .cv-generation-error')?.textContent.includes('待生成引用') && !document.querySelector('.cv-game-start').disabled`, 'missing connected result is actionable')
  assert.equal((await call('GET', `/api/projects/${projectB.id}/runs`)).length, 0)
  await clickReady(`[data-node="${missing.id}"] button[aria-label="删除待生成引用"]`)
  await waitFor(`!document.querySelector('[data-node="${missing.id}"]')`, 'remove unfinished reference')
  await clickReady('.cv-game .cv-node-head')
  mark('Real pointer drags connect material outputs to the game; an unfinished connected output blocks submission without losing gameplay')
  await screenshot(path.join(output, '01-connected-game-desktop.png'))
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await clickReady('button[aria-label="适配视图"]')
  await settledCanvas()
  assert.ok(await evaluate(`(() => {const r=document.querySelector('.cv-game-start').getBoundingClientRect();return document.documentElement.scrollWidth <= innerWidth + 1 && r.left>=0 && r.right<=innerWidth})()`))
  assert.equal(await evaluate(`getComputedStyle(document.querySelector('.cv-game textarea')).backgroundColor`), 'rgb(36, 32, 47)')
  await screenshot(path.join(output, '02-connected-game-mobile.png'))
  await clickReady('.cv-game-start')
  await waitFor(`!document.querySelector('.modal-backdrop') && !!document.querySelector('.cv-stage') &&
    document.querySelector('#cv-project-tools button')?.textContent.includes('制作中')`, 'game request stays on canvas')
  await clickReady('.cv-actions-toggle')
  await waitFor(`document.querySelector('#cv-project-tools button')?.getClientRects().length > 0`, 'mobile progress action visible')
  const materialRuns = await call('GET', `/api/projects/${projectB.id}/runs`)
  assert.equal(materialRuns.length, 1)
  assert.equal(materialRuns[0].mode, 'agent')
  assert.match(materialRuns[0].prompt, /收集五颗宝石后显示胜利/)
  assert.match(materialRuns[0].prompt, /玩家角色贴图/)
  assert.match(materialRuns[0].prompt, /收集五颗宝石获胜/)
  assert.ok(!materialRuns[0].prompt.includes('DISCONNECTED_MUST_NOT_APPEAR'))
  assert.deepEqual(materialRuns[0].attachments.map(item => ({ kind: item.kind, ref: item.ref })), [{ kind: 'asset', ref: image.id }])
  const connected = (await call('GET', `/api/projects/${projectB.id}/canvas`)).doc
  assert.equal(connected.edges.filter(edge => edge.to === game.id).length, 2)
  assert.equal(connected.nodes.find(node => node.id === game.id).data.goal, '收集五颗宝石获胜，生命归零失败。')
  await clickReady('#cv-project-tools button')
  await waitFor(`!!document.querySelector('.steering-composer')`, 'open the material task progress')
  await send('Emulation.setDeviceMetricsOverride', { width: 1600, height: 1050, deviceScaleFactor: 1, mobile: false })
  mark('The game node directly submits its connected full text, selected assets, gameplay and victory rules; disconnected outputs stay out and mobile controls remain usable')

  await click('.rail button[aria-label="创作首页"]')
  await click('.hero-composer button[aria-label^="创作模式："]')
  await click('[role=menuitemradio]:nth-child(2)')
  await waitFor('!!document.querySelector(".hero-composer button[aria-label=创作模式：专家团]")', 'team mode')
  await click('.hero-composer button[aria-label^="智能体运行时："]')
  assert.deepEqual(await evaluate(`Array.from(document.querySelectorAll('[role=menuitemradio] strong'), e => e.textContent)`),
    ['若境 Agent', 'Codex CLI', 'Claude Code CLI'])
  await click('[role=menuitemradio]:nth-child(2)')
  assert.match(await evaluate('document.querySelector(".hero-composer button[aria-label^=智能体运行时]").getAttribute("aria-label")'), /Codex CLI/)
  const failedIdea = '失败后保留的宝石收集游戏请求'
  await fill('[aria-label="游戏创意"]', failedIdea)
  await clickReady('.home-intent button:first-child')
  await waitFor(`document.querySelector('[aria-label="对话内容"]')?.value === ${JSON.stringify(failedIdea)}`, 'idea available for discussion')
  await fill('[aria-label="对话内容"]', '仅保留在对话框里的问题')
  await clickReady('.home-intent button:last-child')
  await waitFor(`document.querySelector('[aria-label="游戏创意"]')?.value === ${JSON.stringify(failedIdea)}`, 'production draft restored')
  await evaluate(`(() => { const real=fetch.bind(window); let once=true; window.fetch=async(input,init)=>{
    if(once && (init?.method ?? input.method)==='POST' && new URL(input instanceof Request?input.url:input,location.href).pathname==='/api/projects') {
      once=false;return new Response(JSON.stringify({detail:'Isolated project creation failure'}),{status:503,headers:{'Content-Type':'application/json'}})
    } return real(input,init)
  } })()`)
  const beforeFailure = (await call('GET', '/api/projects')).length
  await clickReady('[aria-label="开始制作"]')
  await waitFor(`document.querySelector('.creation-recovery')?.textContent.includes('Isolated project creation failure') && !document.querySelector('.creation-recovery .primary').disabled`, 'failed request preserved')
  assert.equal((await call('GET', '/api/projects')).length, beforeFailure)
  await browser.reload()
  await waitFor(`document.querySelector('[aria-label="游戏创意"]')?.value === ${JSON.stringify(failedIdea)} && !!document.querySelector('.creation-recovery')`, 'draft and request survive reload')
  await retry()
  await waitFor(`!!document.querySelector('.steering-composer') && !document.querySelector('.creation-recovery')`, 'creation recovered')
  const afterRetry = await call('GET', '/api/projects')
  assert.equal(afterRetry.length, beforeFailure + 1)
  const recovered = afterRetry.find(project => project.description === failedIdea)
  const recoveredRuns = await call('GET', `/api/projects/${recovered.id}/runs`)
  assert.equal(recoveredRuns.length, 1)
  const [firstRound] = recoveredRuns
  assert.equal(firstRound.mode, 'team')
  assert.equal(firstRound.runtime, 'codex')
  assert.equal(await evaluate(`localStorage.getItem('ruojing.homeDraft')`), null)
  mark('Project creation failure retains the draft and recoverable request across reload; retry creates one project and one task')

  await clickReady('.round-input-mode button:nth-child(2)')
  await waitFor('!!document.querySelector(".revise-composer [aria-label=创作模式：专家团]")', 'project inherits team mode')
  await clickReady('.revise-composer button[aria-label="智能体运行时：Codex CLI"]')
  await click('[role=menuitemradio]:nth-child(3)')
  await fill('[aria-label="下一轮需求"]', '用下一轮专家团核对收集规则')
  await clickReady('[aria-label="提交下一轮需求"]')
  await waitFor(`document.querySelector('.queued-followups')?.textContent.includes('用下一轮专家团核对收集规则')`, 'queued follow-up')
  const followUp = (await call('GET', `/api/projects/${recovered.id}/runs`)).find(run => run.queue_after_run_id === firstRound.id)
  assert.equal(followUp.mode, 'team')
  assert.equal(followUp.runtime, 'claude_code')
  assert.equal(followUp.conversation_id, firstRound.conversation_id)
  mark('Home saves the Codex team and project chat queues a Claude Code team in the same conversation')

  await click('.rail button[aria-label="创作首页"]')
  const uploadIdea = '保留两份本地资料并继续原任务的游戏'
  await fill('[aria-label="游戏创意"]', uploadIdea)
  const files = [path.join(output, 'first-design.txt'), path.join(output, 'second-rules.txt')]
  await writeFile(files[0], 'Original gameplay constraints; keep after reload.')
  await writeFile(files[1], 'Original victory rules; upload this after recovery.')
  await send('DOM.enable')
  const { root: dom } = await send('DOM.getDocument')
  const picker = await send('DOM.querySelector', { nodeId: dom.nodeId, selector: '.hero-composer input[type=file]' })
  await send('DOM.setFileInputFiles', { nodeId: picker.nodeId, files })
  await waitFor(`document.querySelector('.hero-composer')?.textContent.includes('second-rules.txt')`, 'two local attachments')
  await evaluate(`(() => { const real=fetch.bind(window); let uploads=0; window.fetch=async(input,init)=>{
    if(init?.method==='POST' && new URL(input instanceof Request?input.url:input,location.href).pathname.endsWith('/uploads') && ++uploads===2) throw new TypeError('Isolated second upload interrupted');
    return real(input,init)
  } })()`)
  const beforeUpload = (await call('GET', '/api/projects')).length
  await clickReady('[aria-label="开始制作"]')
  await waitFor(`!!document.querySelector('#project-tab-team') && document.querySelector('.creation-recovery')?.textContent.includes('Isolated second upload interrupted') && !document.querySelector('.creation-recovery .primary').disabled`, 'partial upload saved')
  const partial = (await call('GET', '/api/projects')).find(project => project.description === uploadIdea)
  assert.equal((await call('GET', `/api/projects/${partial.id}/assets`)).length, 1)
  assert.equal((await call('GET', `/api/projects/${partial.id}/runs`)).length, 0)
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  assert.ok(await evaluate(`document.documentElement.scrollWidth <= innerWidth + 1`))
  await screenshot(path.join(output, '03-recovery-mobile.png'))
  await send('Emulation.setDeviceMetricsOverride', { width: 1600, height: 1050, deviceScaleFactor: 1, mobile: false })
  await browser.reload()
  await waitFor(`!!document.querySelector('.creation-recovery') && !!document.querySelector('#project-tab-team')`, 'durable attachment recovery')
  await evaluate(`(() => { const real=fetch.bind(window); window.fetch=async(input,init)=>{
    const response=await real(input,init);
    if(init?.method==='POST' && new URL(input instanceof Request?input.url:input,location.href).pathname.endsWith('/runs') && response.ok) {
      window.acceptedCreation={body:JSON.parse(init.body),run:await response.clone().json()};throw new TypeError('Isolated accepted run response lost');
    } return response
  } })()`)
  await retry()
  await waitFor(`document.querySelector('.creation-recovery')?.textContent.includes('Isolated accepted run response lost') && !document.querySelector('.creation-recovery .primary').disabled`, 'accepted run response lost')
  assert.equal((await call('GET', '/api/projects')).length, beforeUpload + 1)
  assert.equal((await call('GET', `/api/projects/${partial.id}/assets`)).length, 2)
  const accepted = await evaluate('window.acceptedCreation')
  assert.equal(accepted.body.attachments.length, 2)
  assert.equal((await call('GET', `/api/projects/${partial.id}/runs`)).length, 1)
  await screenshot(path.join(output, '04-recovery-desktop.png'))
  mark('Partial upload recovery keeps the original project and local File bytes across reload, uploading only the unfinished attachment')

  await evaluate(`Object.keys(sessionStorage).filter(key=>key.startsWith('ruojing.pendingRun.v1:')).forEach(key=>sessionStorage.removeItem(key));localStorage.setItem('ruojing.homeDraft','另一份正在编辑的新想法')`)
  await browser.reload()
  await waitFor(`!!document.querySelector('.creation-recovery') && !!document.querySelector('#project-tab-team')`, 'request restored after session identity loss')
  await retry()
  // Retrying hides the recovery banner before the server has acknowledged the original run.
  await waitFor(`document.querySelector('.toast')?.textContent.includes('制作任务已启动') && !!document.querySelector('.steering-composer')`, 'same run acknowledged')
  const finalRuns = await call('GET', `/api/projects/${partial.id}/runs`)
  assert.equal(finalRuns.length, 1)
  assert.equal(finalRuns[0].id, accepted.run.id)
  assert.equal((await call('GET', '/api/projects')).length, beforeUpload + 1)
  assert.equal((await call('GET', `/api/projects/${partial.id}/assets`)).length, 2)
  assert.equal(await evaluate(`localStorage.getItem('ruojing.homeDraft')`), '另一份正在编辑的新想法')
  mark('A lost accepted response and cleared session IDs still recover the original run without duplicating projects, assets or tasks; another draft is preserved')

  if (await evaluate('!!document.querySelector(".chat-workspace")')) await click('[aria-label="工作台导航"]')
  await click('.rail button[aria-label="创作画布"]')
  await waitFor(`document.querySelector('.cv-project select')?.value === ${JSON.stringify(partial.id)} && document.querySelector('[aria-label="游戏玩法"]')?.value === ${JSON.stringify(uploadIdea)}`, 'creation brief appears in the initial game node')
  await settledCanvas()
  const briefCanvas = (await call('GET', `/api/projects/${partial.id}/canvas`)).doc
  assert.equal(briefCanvas.nodes.length, 1)
  assert.equal(briefCanvas.nodes[0].type, 'game')
  assert.equal(briefCanvas.nodes[0].data.summary, uploadIdea)
  await reloadCanvas()
  const briefField = `[data-node="${briefCanvas.nodes[0].id}"] [aria-label="游戏玩法"]`
  assert.equal(await evaluate(`document.querySelector(${JSON.stringify(briefField)})?.value`), uploadIdea)
  mark('Home-created projects carry their creation request into a saved game node on first canvas open')

  assert.deepEqual(browser.errors, [])
  assert.deepEqual(browser.consoleErrors, [])
  await writeFile(path.join(output, 'report.json'), JSON.stringify({ checks, browserErrors: browser.errors, consoleErrors: browser.consoleErrors, projectIds: [projectA.id, projectB.id, briefProject.id, recovered.id, partial.id] }, null, 2))
  console.log('REPORT: ' + output)
} catch (error) {
  if (browser) {
    await browser.screenshot(path.join(output, 'failure.png')).catch(() => {})
    const state = await browser.evaluate(`({buttons:[...document.querySelectorAll('button')].filter(el=>el.textContent.includes('用素材')).map(el=>({text:el.textContent,disabled:el.disabled})),modals:document.querySelectorAll('.modal').length})`).catch(() => null)
    await writeFile(path.join(output, 'failure.json'), JSON.stringify({ error: String(error), browserErrors: browser.errors, consoleErrors: browser.consoleErrors, state, log }, null, 2))
    console.error(JSON.stringify({ browserErrors: browser.errors, consoleErrors: browser.consoleErrors, state }))
  }
  console.error(log.slice(-4000))
  throw error
} finally {
  await browser?.close()
  child.kill()
}
