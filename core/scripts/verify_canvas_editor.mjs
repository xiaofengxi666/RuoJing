// Canvas editor acceptance: real UI/save/compile APIs in isolated storage.
// All execution responses below are explicitly synthetic UI fixtures, not model or game results.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdir, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', 'canvas-editor-' + Date.now())
await mkdir(output, { recursive: true })
const port = await new Promise(resolve => { const s = createServer(); s.listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => resolve(p)) }) })
const base = `http://127.0.0.1:${port}`, token = 'canvas-editor-synthetic-ui-fixture-0123456789abcdef'
const env = { ...process.env, RUOJING_HOME: path.join(output, 'data'), RUOJING_AUTH_TOKEN: token, RUOJING_CREATOR_ORIGINS: base,
  RUOJING_CORE_URL: base, RUOJING_WEB_DIST: process.env.CANVAS_WEB_DIST || path.join(root, 'web/dist'), PYTHONIOENCODING: 'utf-8' }
delete env.RUOJING_CREATOR_HOSTS
const core = spawn(process.env.RUOJING_PYTHON || 'python', ['-B', '-m', 'uvicorn', 'ruojing.app:app', '--port', String(port)],
  { cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
let browser, log = ''
core.stdout.on('data', v => { log += v }); core.stderr.on('data', v => { log += v })
const checks = [], mark = text => { checks.push(text); console.log('PASS: ' + text) }
async function call(method, url, body) {
  const r = await fetch(base + url, { method, headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' }, body: body && JSON.stringify(body) })
  assert.ok(r.ok, await r.clone().text()); return r.json()
}
try {
  for (let i = 0; i < 100; i++) { try { if ((await fetch(base + '/api/health')).ok) break } catch {} if (core.exitCode !== null) throw Error(log); await sleep(100) }
  const project = await call('POST', '/api/projects', { name: '画布编辑验收 · 合成测试项目', engine: 'web', dimension: '2d' })
  const pid = project.id, url = `/api/projects/${pid}/canvas`
  const rule = (id, name, x, y, when = '玩家收集金币', then = '分数增加 10') => ({ id, type: 'rule', name, x, y, data: { when, then, enabled: true }, synced: null })
  const doc = { version: 1, removed: [], viewport: { x: 30, y: 100, zoom: .8 }, nodes: [
    { id: 'params', type: 'params', name: '基础数值', x: 0, y: 0, data: { items: [{ id: 'speed', key: 'SPEED', label: '移动速度', kind: 'number', value: 10, unit: 'm/s', binding: null }] }, synced: null },
    rule('a', '收集奖励', 360, 0), rule('b', '奖励反馈', 720, 0, '获得奖励', '播放音效与特效'),
    rule('empty', '待补全规则', 360, 300, '', ''),
    { id: 'game', type: 'game', name: '金币冒险', x: 720, y: 300, data: { summary: '躲避障碍并收集金币', goal: '获得 100 分' }, synced: null },
    { id: 'note', type: 'note', name: '设计备注', x: 0, y: 300, data: { text: '合成 UI 测试数据。用于核对画布交互，不代表真实游戏运行。' } },
  ], edges: [{ id: 'dep', from: 'a', to: 'b', kind: 'dependency' }, { id: 'influence', from: 'params', to: 'a', kind: 'influence' }] }
  await call('PUT', url, { doc, expected_revision: null })
  browser = await openBrowser({ executable: process.argv[2] || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe', profile: path.join(output, 'edge') })
  const { send, evaluate, waitFor } = browser
  await send('Page.addScriptToEvaluateOnNewDocument', { source: `
    sessionStorage.setItem('ruojing.session:'+location.origin,${JSON.stringify(token)});
    localStorage.setItem('ruojing.view','canvas');localStorage.setItem('ruojing.canvasProject',${JSON.stringify(pid)});
    window.editorFixture={id:'run_editor_fixture',project_id:${JSON.stringify(pid)},status:'running',tasks:[
      {id:'task-a',title:'合成测试：奖励规则',role:'web_engineer',status:'running',canvas_node_ids:['a'],depends_on:[],error:'',artifacts:[],started_at:null,finished_at:null},
      {id:'task-b',title:'合成测试：奖励反馈',role:'web_engineer',status:'pending',canvas_node_ids:['b'],depends_on:['task-a'],error:'',artifacts:[],started_at:null,finished_at:null}
    ]};window.retryRequests=[];window.retryRun=null;
    const nativeFetch=fetch.bind(window),json=value=>new Response(JSON.stringify(value),{status:200,headers:{'Content-Type':'application/json'}});
    window.fetch=async(url,options={})=>{
      const p=String(url);
      if(p.endsWith('/canvas/run')&&options.method==='POST'){
        const body=JSON.parse(options.body);retryRequests.push(body);
        const response=await nativeFetch(p.replace(/run$/,'compile'),{...options,body:JSON.stringify({node_ids:body.node_ids,expected_revision:body.expected_revision})});
        if(!response.ok)return response;
        const compiled=await response.json();window.retryRun={id:'run_editor_retry',status:'completed',tasks:compiled.tasks.map(t=>({...t,status:'completed',error:'',artifacts:[]}))};
        return json({run_id:retryRun.id,canvas:{tasks:compiled.tasks.map(t=>({id:t.id,node_ids:t.canvas_node_ids}))},warnings:[]});
      }
      if(p.endsWith('/runs/run_editor_fixture'))return json(editorFixture);
      if(p.endsWith('/runs/run_editor_retry'))return json(retryRun);
      return nativeFetch(url,options);
    };` })
  await send('Page.navigate', { url: base })
  await waitFor(`!!document.querySelector('[data-node=a]')`, 'canvas ready')
  const saved = () => call('GET', url)
  const settle = () => waitFor(`document.querySelector('.cv-save')?.textContent==='已保存'`, 'saved')
  const text = async (value, selector = 'button') => evaluate(`(()=>{const e=[...document.querySelectorAll(${JSON.stringify(selector)})].find(e=>e.textContent.includes(${JSON.stringify(value)}));if(!e||e.disabled)throw Error('Missing/disabled '+${JSON.stringify(value)});e.click()})()`)
  const field = async (selector, value) => evaluate(`(()=>{const e=document.querySelector(${JSON.stringify(selector)});if(!e)throw Error('Missing '+${JSON.stringify(selector)});e.focus();const proto=e.tagName==='SELECT'?HTMLSelectElement.prototype:e.tagName==='TEXTAREA'?HTMLTextAreaElement.prototype:HTMLInputElement.prototype;Object.getOwnPropertyDescriptor(proto,'value').set.call(e,${JSON.stringify(value)});e.dispatchEvent(new Event(e.tagName==='SELECT'?'change':'input',{bubbles:true}))})()`)
  const undo = async () => { await evaluate(`document.activeElement.blur();window.dispatchEvent(new KeyboardEvent('keydown',{key:'z',ctrlKey:true,bubbles:true}))`); await settle() }
  const point = selector => evaluate(`(()=>{const r=document.querySelector(${JSON.stringify(selector)}).getBoundingClientRect();return{x:r.x+r.width/2,y:r.y+r.height/2}})()`)
  const mouse = (type, p) => send('Input.dispatchMouseEvent', { type, ...p, button: 'left', buttons: type === 'mouseReleased' ? 0 : 1, clickCount: 1 })
  async function dragStart(selector, target) { const from = await point(selector); await mouse('mousePressed', from); await mouse('mouseMoved', { x: from.x + 30, y: from.y + 20 }); await mouse('mouseMoved', target); await sleep(80) }

  // Compact mode keeps the game brief editable while other cards show summaries.
  assert.deepEqual(await evaluate(`[...document.querySelectorAll('.cv-node textarea,.cv-node input')]
    .map(field => [field.closest('[data-node]').dataset.node, field.getAttribute('aria-label')])`),
    [['game', '游戏玩法'], ['game', '胜负条件']])
  await browser.click('[data-node=a] .cv-node-head')
  await waitFor(`!!document.querySelector('.cv-inspector [aria-label="规则结果"]')`)
  await field('.cv-inspector [aria-label="规则结果"]', '分数增加 20')
  await settle(); assert.equal((await saved()).doc.nodes.find(n => n.id === 'a').data.then, '分数增加 20')
  await undo(); assert.equal((await saved()).doc.nodes.find(n => n.id === 'a').data.then, '分数增加 10')
  await browser.screenshot(path.join(output, 'compact.png'))
  mark('默认紧凑节点；选中自动显示详情，详情编辑真实保存且可撤销')
  await browser.click('[aria-label="紧凑节点"]')
  assert.ok(await evaluate(`!!document.querySelector('[data-node=a] textarea')`))
  await browser.click('[aria-label="紧凑节点"]')
  mark('展开编辑模式保留卡片内编辑，切换不改变规则数据')

  await field('[aria-label="新连线类型"]', 'dependency')
  assert.ok(await evaluate(`!!document.querySelector('[data-node=params] [data-port-in]')`))
  assert.equal(await evaluate(`!!document.querySelector('[data-node=game] [data-port-in]')`), false)
  const blank = await evaluate(`(()=>{const r=document.querySelector('.cv-stage').getBoundingClientRect();return{x:r.x+70,y:r.bottom-115}})()`)
  await dragStart('[data-node=a] [data-port-out]', blank); await mouse('mouseReleased', blank)
  await waitFor(`!!document.querySelector('.cv-add-menu')`)
  const types = await evaluate(`[...document.querySelectorAll('.cv-add-menu [role=menuitem] strong')].map(e=>e.textContent)`)
  assert.deepEqual(types, ['特效', '输入映射', '动画', '数值表', '角色 / 道具', '关卡', '规则', '白膜场景', '游戏组件', '页面拼装'])
  await text('数值表', '.cv-add-menu [role=menuitem]'); await settle()
  const afterAdd = (await saved()).doc, added = afterAdd.nodes.find(n => !doc.nodes.some(old => old.id === n.id))
  assert.ok(afterAdd.edges.some(e => e.from === 'a' && e.to === added.id && e.kind === 'dependency'))
  await undo()
  mark('任务依赖拖线创建仅列出合法类型，并自动连接新增参数节点')

  const invalid = await point('[data-node=game] .cv-node-head')
  await dragStart('[data-node=a] [data-port-out]', invalid)
  await waitFor(`document.querySelector('.cv-link-feedback.invalid')?.textContent.includes('可执行节点')`)
  assert.ok(await evaluate(`document.querySelector('[data-node=params]').classList.contains('connection-valid')`))
  assert.equal(await evaluate(`document.querySelector('[data-node=game]').classList.contains('connection-valid')`), false)
  await browser.screenshot(path.join(output, 'connection.png'))
  await mouse('mouseReleased', invalid); await settle()
  assert.equal((await saved()).doc.edges.length, 2)
  const valid = await point('[data-node=params] [data-port-in]')
  await dragStart('[data-node=a] [data-port-out]', valid); await mouse('mouseReleased', valid); await settle()
  assert.ok((await saved()).doc.edges.some(e => e.from === 'a' && e.to === 'params' && e.kind === 'dependency'))
  await undo()
  mark('合法依赖目标高亮；非法目标显示原因且不创建连线；现有参数节点可连接')

  await browser.click('.cv-check-canvas')
  await waitFor(`document.querySelector('.cv-diagnostics-state')?.textContent==='已检查任务与源码绑定'`)
  await text('请补充规则结果', '.cv-problem')
  await waitFor(`document.activeElement?.getAttribute('aria-label')==='规则结果'`)
  await field('.cv-inspector [aria-label="触发条件"]', '关卡开始')
  await field('.cv-inspector [aria-label="规则结果"]', '显示欢迎提示'); await settle()
  assert.ok(await evaluate(`document.querySelector('.cv-diagnostics-state').textContent.includes('需重新检查')`))
  assert.equal(await evaluate(`document.querySelectorAll('.cv-problem').length`), 0)
  await browser.click('.cv-check-canvas'); await waitFor(`document.querySelector('.cv-diagnostics-state')?.textContent==='已检查任务与源码绑定'`)
  await browser.screenshot(path.join(output, 'diagnostics.png'))
  mark('检查面板连接真实编译与绑定接口；问题定位字段，修改后旧检查标为过期')

  const snapshot = (await saved()).doc
  await evaluate(`localStorage.setItem(${JSON.stringify(`ruojing.canvasRun:${pid}:run_editor_fixture`)},${JSON.stringify(JSON.stringify({ snapshot, ids: ['a', 'b'], all: false }))})`)
  await send('Page.reload')
  await waitFor(`document.querySelector('[data-node=a] .cv-status')?.textContent.includes('执行中')`)
  await waitFor(`document.querySelector('[data-node=b] .cv-status')?.textContent.includes('等待前置任务')`)
  await waitFor(`document.querySelector('[data-node=a] .cv-node-execution')?.textContent.includes('web_engineer')`)
  await browser.click('[aria-label="适配视图"]')
  await browser.click('[data-node=a] .cv-node-head')
  assert.equal(await evaluate(`getComputedStyle(document.querySelector('[data-edge=dep] .cv-edge-flow')).opacity`), '0')
  await evaluate(`editorFixture.tasks[0].status='completed';editorFixture.tasks[1].status='running'`)
  await waitFor(`document.querySelector('[data-edge=dep]')?.classList.contains('executing')`)
  assert.equal(await evaluate(`getComputedStyle(document.querySelector('[data-edge=influence] .cv-edge-flow')).opacity`), '0')
  await browser.click('.cv-diagnostics-toggle'); await text('执行', '.cv-diagnostics-tabs button')
  await waitFor(`document.querySelector('.cv-execution-task.running')?.textContent.includes('奖励反馈')`)
  await browser.screenshot(path.join(output, 'execution.png'))
  await evaluate(`editorFixture.status='interrupted'`)
  await waitFor(`document.querySelector('[data-node=b] .cv-status')?.textContent.includes('执行暂停')`)
  assert.equal(await evaluate(`document.querySelectorAll('.cv-edge.executing').length`), 0)
  mark('合成执行状态：等待节点不冒充运行；选中不产生流动动画；真实依赖运行时高亮，暂停后停止')

  await evaluate(`editorFixture.status='failed';editorFixture.tasks[1].status='failed';editorFixture.tasks[1].error='合成测试失败：反馈资源缺失'`)
  await waitFor(`document.querySelector('.cv-execution-task.failed')?.textContent.includes('反馈资源缺失')`); await settle()
  await text('问题', '.cv-diagnostics-tabs button'); await text('反馈资源缺失', '.cv-problem')
  await waitFor(`document.querySelector('.cv-inspector h3')?.textContent.includes('奖励反馈')`)
  await text('执行', '.cv-diagnostics-tabs button'); await text('重跑关联节点', '.cv-execution-task button')
  await waitFor(`retryRequests.length===1&&document.querySelector('[data-node=b] .cv-status')?.textContent==='已生效'`)
  assert.deepEqual(await evaluate('retryRequests[0].node_ids'), ['b'])
  assert.equal(await evaluate(`document.querySelectorAll('.cv-execution-task.failed').length`), 0)
  await text('问题', '.cv-diagnostics-tabs button')
  assert.equal(await evaluate(`document.querySelectorAll('.cv-problem').length`), 0)
  await text('执行', '.cv-diagnostics-tabs button')
  mark('合成失败状态：可定位错误节点，重跑只提交失败任务关联节点')

  await send('Emulation.setDeviceMetricsOverride', { width: 700, height: 900, deviceScaleFactor: 1, mobile: false }); await sleep(200)
  assert.ok(await evaluate(`document.documentElement.scrollWidth<=innerWidth+1`))
  assert.ok(await evaluate(`document.querySelector('.cv-stage').clientHeight>150`))
  assert.ok(await evaluate(`(()=>{const s=document.querySelector('.cv-stage').getBoundingClientRect();return [...document.querySelectorAll('.cv-node')].some(n=>{const r=n.getBoundingClientRect();return r.right>s.left&&r.left<s.right&&r.bottom>s.top&&r.top<s.bottom})})()`))
  await browser.screenshot(path.join(output, 'narrow.png'))
  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false })
  await evaluate(`document.documentElement.dataset.theme='dark'`); await sleep(200)
  await browser.screenshot(path.join(output, 'dark.png'))
  mark('700px 窄窗口无页面横向溢出；深色主题与诊断面板可显示')
  assert.deepEqual(browser.errors, []); assert.deepEqual(browser.consoleErrors, [])
  await writeFile(path.join(output, 'results.json'), JSON.stringify({ syntheticExecution: true, checks, pageErrors: browser.errors, consoleErrors: browser.consoleErrors }, null, 2))
  console.log(`${checks.length} checks passed: ${output}`)
} catch (error) { await browser?.screenshot(path.join(output, 'failure.png')).catch(() => {}); await writeFile(path.join(output, 'core.log'), log); console.error(output); throw error }
finally { await browser?.close(); core.kill() }
