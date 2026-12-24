// Real browser + isolated Core; only model-backed execution/assist are deterministic fixtures.
// Run after web/npm run build: node scripts/verify_canvas_reliability.mjs [Chromium path]
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdir, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', 'canvas-reliability-' + Date.now())
await mkdir(output, { recursive: true })
const port = await new Promise(resolve => {
  const server = createServer(); server.listen(0, '127.0.0.1', () => {
    const port = server.address().port; server.close(() => resolve(port))
  })
})
const base = `http://127.0.0.1:${port}`, token = 'canvas-reliability-fixture-0123456789abcdef'
const env = { ...process.env, RUOJING_HOME: path.join(output, 'data'), RUOJING_AUTH_TOKEN: token,
  RUOJING_CREATOR_ORIGINS: base, RUOJING_CORE_URL: base, RUOJING_WEB_DIST: path.join(root, 'web/dist'), PYTHONIOENCODING: 'utf-8' }
delete env.RUOJING_CREATOR_HOSTS
const core = spawn(process.env.RUOJING_PYTHON || 'python', ['-B', '-m', 'uvicorn', 'ruojing.app:app', '--port', String(port)],
  { cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
let log = '', browser
core.stdout.on('data', v => { log += v }); core.stderr.on('data', v => { log += v })
const checks = []
const mark = label => { checks.push(label); console.log('PASS: ' + label) }
async function call(method, url, body) {
  const r = await fetch(base + url, { method, headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' }, body: body && JSON.stringify(body) })
  assert.ok(r.ok, `${method} ${url}: ${await r.clone().text()}`); return r.json()
}
try {
  for (let i = 0; i < 100; i++) {
    try { if ((await fetch(base + '/api/health')).ok) break } catch {}
    if (core.exitCode !== null) throw Error(log)
    await sleep(100)
  }
  const project = await call('POST', '/api/projects', { name: '画布可靠性验收', engine: 'web', dimension: '2d' })
  const url = `/api/projects/${project.id}/canvas`
  const rule = { id: 'rule', type: 'rule', name: '碰撞规则', x: 0, y: 0, data: { when: '碰撞', then: '结束游戏', enabled: true } }
  rule.synced = structuredClone(rule.data)
  await call('PUT', url, { doc: { version: 1, nodes: [rule], edges: [], removed: [], viewport: { x: 100, y: 80, zoom: 1 } }, expected_revision: null })
  browser = await openBrowser({ executable: process.argv[2] || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe', profile: path.join(output, 'edge') })
  const { evaluate, waitFor, send } = browser
  await send('Page.addScriptToEvaluateOnNewDocument', { source: `
    sessionStorage.setItem('ruojing.session:'+location.origin,${JSON.stringify(token)});
    localStorage.setItem('ruojing.view','canvas');localStorage.setItem('ruojing.canvasCompact','off');
    window.probe = {failSave:false, loseSaveResponse:false, delay:0, started:[], canvasStarted:[], canvasTasks:[], status:'running', assist:null, assistRequest:null};
    const nativeFetch = window.fetch.bind(window);
    window.fetch = async (url, options={}) => {
      const path = url instanceof Request ? url.url : String(url);
      const method = options.method || (url instanceof Request ? url.method : 'GET');
      if (path.endsWith('/canvas') && method === 'PUT') {
        if (probe.failSave) throw new TypeError('fixture offline');
        if (probe.delay) await new Promise(r=>setTimeout(r,probe.delay));
      }
      if (path.endsWith('/canvas/assist')) {
        const body = JSON.parse(options.body);
        probe.assistRequest=body;
        return await new Promise(resolve=>{ probe.assist=()=>{probe.assist=null;resolve(new Response(JSON.stringify({summary:'修改碰撞结果', changes:[{id:body.nodes[0].id,name:'AI碰撞规则',data:{...body.nodes[0].data,when:'AI触发条件',then:'AI结果'}}],new_nodes:[]}),{status:200,headers:{'Content-Type':'application/json'}}))}; });
      }
      if (path.endsWith('/canvas/run') && method === 'POST') {
        const body = JSON.parse(options.body);
        const response = await nativeFetch(path.replace(/run$/, 'compile'), {...options,body:JSON.stringify({node_ids:body.node_ids,expected_revision:body.expected_revision})});
        if (!response.ok) return response;
        const compiled = await response.json();
        if (compiled.doc_revision !== body.expected_revision) throw Error('canvas execution used stale revision');
        probe.canvasStarted.push({body,compiled});
        probe.canvasTasks = compiled.tasks.map(t=>({...t,status:'running'}));
        return new Response(JSON.stringify({run_id:'run_canvas_fixture_'+probe.canvasStarted.length,canvas:{tasks:compiled.tasks.map(t=>({id:t.id,node_ids:t.canvas_node_ids}))},warnings:[]}),{status:200,headers:{'Content-Type':'application/json'}});
      }
      if (/\\/projects\\/[^/]+\\/runs$/.test(path) && method === 'POST') {
        const saved = await nativeFetch(path.replace(/\\/runs$/, '/canvas'), {headers:options.headers}).then(r=>r.json());
        const body = JSON.parse(options.body);
        if (saved.revision !== body.expected_canvas_revision) throw Error('execution used stale revision');
        probe.started.push({body,saved});
        return new Response(JSON.stringify({id:'run_fixture_'+probe.started.length,status:'running',tasks:[]}),{status:200,headers:{'Content-Type':'application/json'}});
      }
      if (/\\/runs\\/run_canvas_fixture_/.test(path)) return new Response(JSON.stringify({id:path.split('/').pop(),status:probe.status,tasks:probe.canvasTasks}),{status:200,headers:{'Content-Type':'application/json'}});
      if (/\\/runs\\/run_fixture_/.test(path)) return new Response(JSON.stringify({id:path.split('/').pop(),status:probe.status,tasks:[]}),{status:200,headers:{'Content-Type':'application/json'}});
      if (path.endsWith('/canvas') && method === 'PUT' && probe.loseSaveResponse) {
        probe.loseSaveResponse=false;
        const response = await nativeFetch(url,options);
        if (!response.ok) return response;
        throw new TypeError('fixture response lost after commit');
      }
      return nativeFetch(url,options);
    };` })
  await send('Page.navigate', { url: base })
  await waitFor(`!!document.querySelector('[data-node=rule]')`, 'canvas loaded')
  const setText = async (selector, value) => evaluate(`(() => {
    const el=document.querySelector(${JSON.stringify(selector)}); if(!el) throw Error('Missing field: '+${JSON.stringify(selector)});
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,'value').set.call(el,${JSON.stringify(value)});
    el.dispatchEvent(new Event('input',{bubbles:true}));
  })()`)
  const setInput = async (selector, value) => evaluate(`(() => {
    const el=document.querySelector(${JSON.stringify(selector)}); if(!el) throw Error('Missing field: '+${JSON.stringify(selector)});
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(el,${JSON.stringify(value)});
    el.dispatchEvent(new Event('input',{bubbles:true}));
  })()`)
  const clickText = async (text, scope = 'button') => evaluate(`(() => {
    const el=[...document.querySelectorAll(${JSON.stringify(scope)})].find(b=>b.textContent.includes(${JSON.stringify(text)}));
    if(!el || el.disabled) throw Error('Missing/disabled button: '+${JSON.stringify(text)}); el.click();
  })()`)
  const thenField = '[data-node=rule] textarea[placeholder^="结果"]'
  const thenValue = () => evaluate(`document.querySelector(${JSON.stringify(thenField)}).value`)
  const settle = () => waitFor(`document.querySelector('.cv-save')?.textContent === '已保存'`, 'save completed')
  const openSync = async () => {
    await clickText('待同步', '.cv-side-tabs button'); await clickText('同步到游戏', '.cv-side-body button')
    await waitFor(`!!document.querySelector('.cv-sync')`, 'sync dialog')
  }

  // Immediate edit -> execution, while a save response is delayed.
  await evaluate('probe.delay=250')
  await setText(thenField, '快速修改后立即运行')
  await openSync(); await clickText('开始同步', '.modal-footer button')
  await waitFor('probe.started.length === 1', 'expert submitted after save')
  const submitted = await evaluate('probe.started[0]')
  assert.equal(submitted.saved.doc.nodes[0].data.then, '快速修改后立即运行')
  assert.match(submitted.body.prompt, /快速修改后立即运行/)
  assert.equal(submitted.saved.doc.nodes[0].synced.then, '结束游戏')
  await waitFor(`document.querySelector('[data-node=rule] .cv-status').textContent.includes('执行中')`, 'submitted is not applied')
  mark('快速编辑立即执行：等待保存并传递版本；提交后仍未标为已生效')

  await evaluate('probe.status="failed";probe.delay=0')
  await waitFor(`document.querySelector('[data-node=rule] .cv-status').textContent.startsWith('失败')`, 'run failure')
  await settle()
  assert.equal((await call('GET', url)).doc.nodes[0].synced.then, '结束游戏')
  mark('执行失败：保留待同步内容和原来的生效版本')

  await evaluate('probe.status="running"')
  await openSync(); await clickText('开始同步', '.modal-footer button')
  await waitFor('probe.started.length === 2', 'second run')
  await setText(thenField, '执行期间继续编辑')
  await evaluate('probe.status="completed"')
  await waitFor(`document.querySelector('.cv-notice')?.textContent.includes('修改已生效')`, 'run complete')
  await settle()
  const afterRun = (await call('GET', url)).doc.nodes[0]
  assert.equal(afterRun.synced.then, '快速修改后立即运行')
  assert.equal(afterRun.data.then, '执行期间继续编辑')
  mark('完成回填只确认提交快照，运行期间的新编辑仍待同步')

  // A message keeps its selected node target when the user changes the canvas selection.
  await clickText('结构与复用', '.cv-left-tabs button')
  await evaluate("document.querySelector('.cv-node-library > summary').click()")
  await clickText('规则', '.cv-structure-pane .cv-palette-group button')
  await waitFor(`document.querySelectorAll('.cv-node').length === 2`, 'second rule node added')
  await setInput('.cv-inspector [aria-label="节点名称"]', 'Boss阶段')
  await settle()
  const bossId = await evaluate(`document.querySelectorAll('.cv-node')[1].dataset.node`)
  await browser.click('[data-node=rule] .cv-node-head')
  await clickText('AI 对话', '.cv-left-tabs button')
  await waitFor(`!!document.querySelector('.cv-instruction')`, 'selected rule')
  await setText('.cv-instruction', '修改碰撞结果')
  await waitFor(`document.querySelector('.cv-chosen')?.textContent.includes('碰撞规则')`, 'selected node attached to the message')
  await browser.screenshot(path.join(output, 'p0-context-capsule.png'))
  await browser.click(`[data-node="${bossId}"] .cv-node-head`)
  await waitFor(`document.querySelector('.cv-inspector h3')?.textContent.includes('Boss阶段')`, 'different node selected during message')
  assert.ok(await evaluate(`document.querySelector('.cv-chosen')?.textContent.includes('碰撞规则') && !document.querySelector('.cv-chosen')?.textContent.includes('Boss阶段')`))
  await clickText('生成修改建议', '.cv-assistant-pane button')
  await waitFor('!!probe.assist', 'assist held')
  const assistRequest = await evaluate('probe.assistRequest')
  assert.equal(assistRequest.instruction, '修改碰撞结果')
  assert.deepEqual(assistRequest.nodes.map(node => node.id), ['rule'])
  await evaluate('probe.assist()')
  await waitFor(`!!document.querySelector('.cv-proposal-result') && !!document.querySelector('.cv-proposal-review')`, 'collapsed result card shown')
  await waitFor(`!document.querySelector('.cv-proposal-actions button:nth-child(2)')?.disabled`, 'AI suggestion ready')
  assert.equal(await evaluate(`document.querySelector('.cv-process-collapse').open`), false)
  await browser.screenshot(path.join(output, 'p0-result-card.png'))
  assert.ok(await evaluate(`document.querySelector('.cv-change-summary')?.textContent.includes('你 ') && document.querySelector('[data-node=rule] .cv-field[data-edit-source="user"] .cv-edit-badge')?.textContent === '你'`))
  await setText(thenField, '等待 AI 时手工编辑')
  await waitFor(`!!document.querySelector('.cv-proposal-review')`, 'AI proposal review available')
  await evaluate(`document.querySelector('.cv-proposal-review').open=true`)
  await waitFor(`!!document.querySelector('.cv-proposal .cv-merge-fields fieldset')`, 'AI conflict surfaced')
  assert.ok(await evaluate(`document.querySelector('.cv-proposal-review .cv-proposal-actions button.primary').disabled`))
  await evaluate("document.querySelector('.cv-proposal .cv-merge-fields input').click()")
  assert.ok(await evaluate(`document.querySelector('.cv-proposal .cv-merge-fields input')?.checked`))
  await waitFor(`!document.querySelector('.cv-proposal-review .cv-proposal-actions button.primary')?.disabled`, 'conflict choice selected')
  await browser.click('.cv-proposal-review .cv-proposal-actions button.primary')
  assert.equal(await thenValue(), '等待 AI 时手工编辑')
  assert.equal(await evaluate(`document.querySelector('[data-node=rule] .cv-node-head strong').textContent`), 'AI碰撞规则')
  await browser.click('[data-node=rule] .cv-node-head')
  assert.ok(await evaluate(`document.querySelector('.cv-inspector-fields .cv-field[data-edit-source="user"] .cv-edit-badge')?.textContent === '你'`))
  assert.ok(await evaluate(`document.querySelector('.cv-inspector-fields .cv-field[data-edit-source="ai"] .cv-edit-badge')?.textContent === 'AI'`))
  assert.ok(await evaluate(`document.querySelector('.cv-change-summary')?.textContent.includes('AI 1')`))
  await browser.screenshot(path.join(output, 'p0-edit-attribution.png'))
  await browser.click('[aria-label="撤销"]')
  await waitFor(`document.querySelector('[data-node=rule] .cv-node-head strong')?.textContent === '碰撞规则'`, 'proposal undone')
  assert.ok(await evaluate(`!document.querySelector('.cv-inspector-fields .cv-field[data-edit-source="ai"] .cv-edit-badge')`))
  await browser.click('[aria-label="重做"]')
  await waitFor(`document.querySelector('[data-node=rule] .cv-node-head strong')?.textContent === 'AI碰撞规则'`, 'proposal redone')
  await browser.click('[data-node=rule] .cv-node-head')
  assert.equal(await evaluate(`document.querySelector('[data-node=rule] .cv-node-head strong').textContent`), 'AI碰撞规则')
  assert.ok(await evaluate(`document.querySelector('.cv-inspector-fields .cv-field[data-edit-source="ai"] .cv-edit-badge')?.textContent === 'AI'`))
  assert.ok(await evaluate(`document.querySelector('.cv-change-summary')?.textContent.includes('AI 1')`))
  assert.equal(await evaluate(`document.querySelectorAll('.cv-project-reply .cv-followups button').length`), 3)
  assert.equal(await evaluate(`document.querySelector('[data-node="${bossId}"] .cv-node-head strong').textContent`), 'Boss阶段')
  const followup = await evaluate(`document.querySelector('.cv-project-reply .cv-followups button').textContent`)
  await browser.click('.cv-project-reply .cv-followups button')
  await waitFor(`probe.assistRequest?.instruction === ${JSON.stringify(followup)}`, 'follow-up sent from a suggestion chip')
  assert.deepEqual(await evaluate('probe.assistRequest.nodes.map(node=>node.id)'), ['rule'])
  await waitFor('!!probe.assist', 'follow-up assist held')
  await evaluate('probe.assist()')
  await waitFor(`!!document.querySelector('.cv-proposal-result')`, 'follow-up result card')
  await clickText('放弃建议', '.cv-proposal-result-actions button')
  await browser.click(`[data-node="${bossId}"] .cv-node-head`)
  await browser.click('[aria-label="删除所选"]')
  await waitFor(`!document.querySelector('[data-node="${bossId}"]')`, 'temporary Boss node removed')
  await settle()
  mark('消息节点引用：输入后切换到 Boss，建议仍只针对原规则；成果卡折叠过程，快捷追问直发，撤销/重做保留节点和汇总的 AI/你归属')
  await settle()

  // Network failure, reload, merge the local draft, save the restored edit.
  await evaluate('probe.failSave=true')
  await setText(thenField, '断网草稿')
  await waitFor(`!!document.querySelector('.cv-save-error')`, 'offline save failed')
  await send('Page.reload')
  await waitFor(`document.querySelector('.modal-title')?.textContent === '发现本地草稿'`, 'draft found after reload')
  await clickText('比较并恢复', '.modal-body button')
  await clickText('合并并保存', '.modal-footer button')
  await settle()
  assert.equal(await thenValue(), '断网草稿')
  assert.equal((await call('GET', url)).doc.nodes[0].data.then, '断网草稿')
  mark('断网保存失败后刷新：草稿恢复并重新保存成功')

  // A second writer modifies the same field on the server.
  const remote = await call('GET', url)
  remote.doc.nodes[0].data.then = '另一窗口规则'
  remote.doc.nodes[0].name = '另一窗口名称'
  await call('PUT', url, { doc: remote.doc, expected_revision: remote.revision })
  await setText(thenField, '本地冲突规则')
  await waitFor(`!!document.querySelector('.cv-save-conflict')`, 'revision conflict')
  await clickText('比较并合并', '.cv-conflict button')
  await waitFor(`!!document.querySelector('.modal .cv-merge-fields fieldset')`, 'compare UI')
  await browser.screenshot(path.join(output, 'conflict.png'))
  await browser.click('.modal .cv-merge-fields input')
  await clickText('合并并保存', '.modal-footer button')
  await settle()
  const combined = (await call('GET', url)).doc.nodes[0]
  assert.equal(combined.data.then, '本地冲突规则')
  assert.equal(combined.name, '另一窗口名称')
  mark('多窗口版本冲突：保留本地规则、合并远端名称，不丢失草稿')

  // Explicit retry after network recovery; a blocked save must never launch an expert.
  await evaluate('probe.failSave=true')
  await setText(thenField, '失败重试规则')
  await openSync(); await clickText('开始同步', '.modal-footer button')
  await waitFor(`document.querySelector('.cv-notice')?.textContent.includes('同步失败')`, 'save stops execution')
  assert.equal(await evaluate('probe.started.length'), 0)
  await evaluate('probe.failSave=false')
  await clickText('重试保存', '.cv-conflict button')
  await settle()
  assert.equal((await call('GET', url)).doc.nodes[0].data.then, '失败重试规则')
  mark('保存失败阻止执行，恢复网络后可手动重试保存')

  // Lost events and page reload: the stored run snapshot reconciles via HTTP polling.
  await evaluate('probe.status="running"')
  await openSync(); await clickText('开始同步', '.modal-footer button')
  await waitFor('probe.started.length === 1', 'run before reload')
  await setText(thenField, '运行期间刷新页面')
  await settle()
  await send('Page.reload')
  await waitFor(`!!document.querySelector('[data-node=rule]')`, 'reloaded while running')
  await evaluate('probe.status="completed"')
  await waitFor(`document.querySelector('.cv-notice')?.textContent.includes('修改已生效')`, 'run recovered without websocket event')
  await settle()
  const recovered = (await call('GET', url)).doc.nodes[0]
  assert.equal(recovered.synced.then, '失败重试规则')
  assert.equal(recovered.data.then, '运行期间刷新页面')
  mark('运行期间刷新并丢失完成事件：从运行记录恢复，仍保留后续编辑')

  // The run can already be completed when the submission returns.
  await openSync(); await clickText('开始同步', '.modal-footer button')
  await waitFor('probe.started.length === 1', 'instant run submitted')
  await waitFor(`document.querySelector('[data-node=rule] .cv-status').textContent === '已生效'`, 'instant completion reconciled')
  await settle()
  assert.equal((await call('GET', url)).doc.nodes[0].synced.then, '运行期间刷新页面')
  assert.ok(await evaluate(`document.querySelector('.cv-notice')?.textContent.includes('修改已生效')`))
  mark('任务立即完成：不丢失完成状态，提交提示不会覆盖完成提示')

  await evaluate('probe.loseSaveResponse=true')
  await setText(thenField, '保存响应丢失')
  await waitFor(`!!document.querySelector('.cv-save-error')`, 'response lost after save')
  assert.equal((await call('GET', url)).doc.nodes[0].data.then, '保存响应丢失')
  await clickText('重试保存', '.cv-conflict button')
  await settle()
  assert.equal(await evaluate(`!!document.querySelector('.cv-save-conflict')`), false)
  mark('保存已落盘但响应丢失：幂等重试成功，不误报版本冲突')

  await evaluate('probe.failSave=true')
  await setText(thenField, '网络恢复自动保存')
  await waitFor(`!!document.querySelector('.cv-save-error')`, 'offline before online event')
  await evaluate('probe.failSave=false;window.dispatchEvent(new Event("online"))')
  await settle()
  assert.equal((await call('GET', url)).doc.nodes[0].data.then, '网络恢复自动保存')
  mark('网络恢复事件触发重试，最新编辑自动保存')

  const draftBase = await call('GET', url)
  await evaluate(`(() => {
    const saved=${JSON.stringify(draftBase)}, pid=${JSON.stringify(project.id)};
    for (const [writer,field,value,updatedAt] of [['draft-one','then','第一份草稿规则',1],['draft-two','when','第二份草稿条件',2]]) {
      const doc=structuredClone(saved.doc); doc.nodes[0].data[field]=value;
      localStorage.setItem('ruojing.canvasDraft:'+encodeURIComponent(pid)+':'+writer,JSON.stringify({version:1,pid,writer,updatedAt,revision:saved.revision,base:saved.doc,doc}));
    }
  })()`)
  await send('Page.reload')
  await waitFor(`document.querySelectorAll('.modal .cv-pending > li').length === 2`, 'two drafts discovered')
  await clickText('比较并恢复', '.modal .cv-pending button')
  await clickText('合并并保存', '.modal-footer button')
  await waitFor(`document.querySelectorAll('.modal .cv-pending > li').length === 1`, 'remaining draft stays available')
  await clickText('比较并恢复', '.modal .cv-pending button')
  await clickText('合并并保存', '.modal-footer button')
  await waitFor(`!document.querySelector('.modal')`, 'both drafts recovered')
  await settle()
  const draftsMerged = (await call('GET', url)).doc.nodes[0]
  assert.equal(draftsMerged.data.when, '第二份草稿条件')
  assert.equal(draftsMerged.data.then, '第一份草稿规则')
  mark('连续恢复两份草稿：逐次使用最新保存版本，保留双方修改')

  const workflowDoc = await call('GET', url)
  workflowDoc.doc.nodes[0].data.then = '第一条工作流规则'
  workflowDoc.doc.nodes[0].exec = { group: 'first' }
  workflowDoc.doc.nodes.push({ ...structuredClone(rule), id:'rule2', name:'第二条规则', x:360, exec:{group:'second'}, data:{...rule.data,then:'第二条工作流规则'} })
  await call('PUT', url, { doc:workflowDoc.doc, expected_revision:workflowDoc.revision })
  await send('Page.reload')
  await waitFor(`!!document.querySelector('[data-node=rule2]')`, 'workflow nodes loaded')
  await openSync()
  await browser.click('.cv-sync-mode label:last-child input')
  await clickText('开始同步', '.modal-footer button')
  await waitFor('probe.canvasStarted.length === 1', 'canvas workflow submitted')
  assert.deepEqual((await evaluate('probe.canvasStarted[0].body.node_ids')).sort(), ['rule','rule2'])
  await setText(thenField, '工作流执行中继续编辑')
  await evaluate(`probe.canvasTasks=probe.canvasTasks.map(t=>({...t,status:t.canvas_node_ids.includes('rule')?'completed':'failed'}));probe.status='incomplete'`)
  await waitFor(`document.querySelector('[data-node=rule2] .cv-status')?.textContent.startsWith('失败')`, 'partial workflow failure')
  await settle()
  const partial = (await call('GET', url)).doc
  assert.equal(partial.nodes[0].synced.then, '第一条工作流规则')
  assert.equal(partial.nodes[0].data.then, '工作流执行中继续编辑')
  assert.equal(partial.nodes[1].synced.then, '结束游戏')
  mark('画布工作流部分失败：仅确认成功节点快照，保留失败节点及后续编辑')

  await evaluate('probe.status="running"')
  await clickText('重跑失败节点', '.cv-notice button')
  await waitFor('probe.canvasStarted.length === 2', 'failed nodes retried')
  assert.deepEqual(await evaluate('probe.canvasStarted[1].body.node_ids'), ['rule2'])
  await evaluate(`probe.canvasTasks=probe.canvasTasks.map(t=>({...t,status:'completed'}));probe.status='completed'`)
  await waitFor(`document.querySelector('[data-node=rule2] .cv-status')?.textContent === '已生效'`, 'retry completed')
  await settle()
  const retried = (await call('GET', url)).doc
  assert.equal(retried.nodes[1].synced.then, '第二条工作流规则')
  assert.equal(retried.nodes[0].synced.then, '第一条工作流规则')
  assert.equal(retried.nodes[0].data.then, '工作流执行中继续编辑')
  mark('重跑仅包含失败节点，成功节点的新编辑继续待同步')
  assert.deepEqual(browser.errors, [])
  await browser.screenshot(path.join(output, 'complete.png'))
  await writeFile(path.join(output, 'result.json'), JSON.stringify({ checks, pageErrors: browser.errors }, null, 2))
  console.log(`${checks.length} checks passed: ${output}`)
} finally { await browser?.close(); core.kill() }
