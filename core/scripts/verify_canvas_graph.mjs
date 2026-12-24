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
const output = path.join(root, '.validation', 'canvas-graph-' + Date.now())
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
  const project = await call('POST', '/api/projects', { name: '复杂画布验收 · 合成测试项目', engine: 'web', dimension: '2d' })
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
      if(p.endsWith('/canvas/assist')&&options.method==='POST'){
        window.assistRequest=JSON.parse(options.body);const n=assistRequest.nodes[0];
        return json({summary:'合成 UI 建议：增加奖励',changes:[{id:n.id,name:n.name,data:{...n.data,then:'合成建议：增加 30 分'}}],new_nodes:[{type:'rule',name:'合成建议节点',data:{when:'获得奖励',then:'显示提示',enabled:true}}]});
      }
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

  await browser.click('[data-node=a] .cv-node-head')
  await text('结构与复用', '.cv-left-tabs button')
  assert.ok(await evaluate(`!!document.querySelector('.cv-palette [aria-label="搜索画布节点"]') && !!document.querySelector('.cv-side .cv-inspector')`))
  await text('专注画布', '.cv-workspace-actions button')
  assert.equal(await evaluate(`getComputedStyle(document.querySelector('.cv-side')).display`), 'none')
  await text('退出专注', '.cv-workspace-actions button')
  mark('左侧搜索与右侧详情同时可用；专注模式可退出')

  await field('[aria-label="关系视图"]', 'dependency')
  assert.equal(await evaluate(`document.querySelectorAll('.cv-edge').length`), 1)
  assert.ok(await evaluate(`!!document.querySelector('[data-edge=dep]')`))
  await field('[aria-label="关系视图"]', 'influence')
  assert.ok(await evaluate(`!!document.querySelector('[data-edge=influence]') && !document.querySelector('[data-edge=dep]')`))
  await field('[aria-label="关系视图"]', 'all')
  await field('[aria-label="关联路径"]', 'both')
  assert.equal(await evaluate(`document.querySelectorAll('.cv-edge.related').length`), 2)
  assert.equal(await evaluate(`document.querySelectorAll('.cv-edge.executing').length`), 0)
  mark('玩法 / 执行视图只过滤显示；上下游路径高亮不冒充执行')

  await text('AI 对话', '.cv-left-tabs button')
  await field('.cv-instruction','合成 UI 测试：增加奖励')
  const beforeAI = (await saved()).doc
  await text('生成修改建议')
  await waitFor(`document.querySelectorAll('.cv-proposal-ghost').length===1`)
  assert.ok(await evaluate(`document.querySelector('[data-node=a] .cv-proposal-delta')?.textContent.includes('增加 30 分')`))
  assert.ok(await evaluate(`assistRequest.context.includes('influence: params') && assistRequest.context.includes('dependency: a')`))
  assert.equal((await saved()).doc.nodes.length,beforeAI.nodes.length)
  await text('查看全部建议','.cv-assistant-pane button')
  await waitFor(`(()=>{const n=document.querySelector('.cv-proposal-ghost').getBoundingClientRect(),s=document.querySelector('.cv-stage').getBoundingClientRect();return n.left>=s.left&&n.right<=s.right&&n.top>=s.top&&n.bottom<=s.bottom})()`)
  await browser.screenshot(path.join(output,'ai-preview.png'))
  await text('放弃', '.cv-assistant-pane button')
  await waitFor(`!document.querySelector('.cv-proposal-ghost')`)
  assert.equal((await saved()).doc.nodes.length,beforeAI.nodes.length)
  mark('合成 AI 建议显示修改、新节点和连线；上下文携带显式关系；放弃不改文档')

  await browser.click('[data-node=a] .cv-node-head')
  await field('.cv-inspector [aria-label="规则表达"]','structured')
  await text('添加条件', '.cv-inspector button')
  const condition = await evaluate(`document.querySelector('.cv-inspector select[aria-label^="条件字段引用"]').getAttribute('aria-label')`)
  await field(`.cv-inspector [aria-label="${condition}"]`,'params:speed')
  await field('.cv-inspector [aria-label="动作类型"]','add')
  const target = await evaluate(`document.querySelector('.cv-inspector select[aria-label^="动作目标引用"]').getAttribute('aria-label')`)
  await field(`.cv-inspector [aria-label="${target}"]`,'params:speed')
  const actionValue = await evaluate(`document.querySelector('.cv-inspector input[aria-label^="动作值"]').getAttribute('aria-label')`)
  await field(`.cv-inspector [aria-label="${actionValue}"]`,'-1')
  await settle()
  assert.equal((await saved()).doc.nodes.find(n=>n.id==='a').data.structure.conditions[0].field_ref.item_id,'speed')
  await browser.click('[data-node=params] .cv-node-head')
  await field('.cv-inspector [aria-label="节点名称"]','全局参数')
  await settle()
  assert.ok((await saved()).doc.nodes.find(n=>n.id==='a').data.when.includes('全局参数 / 移动速度'))
  await browser.click('[data-node=a] .cv-node-head')
  await field(`.cv-inspector [aria-label="${actionValue}"]`,'不是数字')
  await browser.click('.cv-check-toolbar')
  await waitFor(`document.querySelector('.cv-diagnostics-body')?.textContent.includes('动作值必须是有限数字')`)
  await text('动作值必须是有限数字','.cv-problem')
  await waitFor(`document.activeElement.getAttribute('aria-label')===${JSON.stringify(actionValue)}`)
  await field(`.cv-inspector [aria-label="${actionValue}"]`,'-2'); await settle()
  await browser.screenshot(path.join(output,'references.png'))
  mark('下拉选择 ID 引用、真实保存、改名联动；无效数值定位到具体动作字段')

  await browser.click('.cv-diagnostics-toggle')
  await browser.click('[aria-label="适配视图"]')
  const linePoint=await point('[data-edge=influence] .cv-edge-hit')
  await evaluate(`document.querySelector('[data-edge=influence] .cv-edge-hit').dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,clientX:${linePoint.x},clientY:${linePoint.y}}))`)
  await text('添加重路由点','.cv-ctx button'); await settle()
  await waitFor(`!!document.querySelector('[data-edge=influence] [data-route]')`)
  const routeBefore=(await saved()).doc.edges.find(e=>e.id==='influence').points[0]
  const routeStart=await point('[data-edge=influence] [data-route]')
  const routeEnd={x:routeStart.x+30,y:routeStart.y+75}
  await dragStart('[data-edge=influence] [data-route]',routeEnd); await mouse('mouseReleased',routeEnd); await settle()
  const routed=(await saved()).doc.edges.find(e=>e.id==='influence')
  assert.equal(routed.points.length,1)
  assert.notDeepEqual(routed.points[0],routeBefore)
  const onCurve=await evaluate(`(()=>{const p=document.querySelector('[data-edge=influence] .cv-edge-hit');const v=p.getPointAtLength(p.getTotalLength()*.25),q=new DOMPoint(v.x,v.y).matrixTransform(p.getScreenCTM());return{x:q.x,y:q.y}})()`)
  await mouse('mousePressed',onCurve); await mouse('mouseReleased',onCurve)
  await waitFor(`!!document.querySelector('[aria-label="连线终点"]')`)
  await field('[aria-label="连线终点"]','game'); await settle()
  assert.equal((await saved()).doc.edges.find(e=>e.id==='influence').to,'game')
  await undo(); assert.equal((await saved()).doc.edges.find(e=>e.id==='influence').to,'a')
  mark('重路由点可拖动并保存；检查器重连端点可撤销')

  await text('结构与复用', '.cv-left-tabs button')
  await evaluate(`document.querySelector('.cv-node-library').open=true`)
  await text('注释框','.cv-node-library button'); await settle()
  await waitFor(`!!document.querySelector('.cv-annotation')`)
  const annotation=(await saved()).doc.nodes.find(n=>n.frame)
  await field('[aria-label="注释颜色"]','blue'); await settle()
  await evaluate(`document.querySelector('[data-frame-resize]').dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowRight',bubbles:true}))`)
  await settle(); assert.equal((await saved()).doc.nodes.find(n=>n.id===annotation.id).frame.width,620)
  await undo(); assert.equal((await saved()).doc.nodes.find(n=>n.id===annotation.id).frame.width,600)
  await browser.screenshot(path.join(output,'annotation.png'))
  mark('注释框标题、颜色、尺寸真实持久化，调整尺寸可撤销')

  await browser.click('[data-node=params] .cv-node-head')
  await field('[aria-label="新画布分组"]','数值子图')
  await text('归组','.cv-library button'); await settle()
  await evaluate(`document.querySelector('.cv-group-tree').open=true`)
  await text('进入子图','.cv-library button')
  assert.ok(await evaluate(`document.querySelector('.cv-breadcrumb')?.textContent.includes('数值子图')`))
  assert.equal(await evaluate(`document.querySelectorAll('.cv-node').length`),1)
  await text('完整画布','.cv-breadcrumb button')
  await text('全局参数','.cv-search-results button')
  await field('[aria-label="模板名称"]','可配置参数')
  await waitFor(`!!document.querySelector('.cv-template-interface')`)
  await evaluate(`document.querySelector('.cv-template-interface').open=true`)
  await browser.click('.cv-template-interface input')
  await text('保存选中子图','.cv-library button')
  await text('插入','.cv-library-row button')
  await waitFor(`!!document.querySelector('input[aria-label^="子图参数"]')`)
  await field('input[aria-label^="子图参数"]','25')
  await text('追加到画布'); await settle()
  const templateCopy=(await saved()).doc.nodes.find(n=>n.type==='params'&&n.id!=='params')
  assert.equal(templateCopy.data.items[0].value,25)
  assert.notEqual(templateCopy.data.items[0].id,'speed')
  assert.equal((await saved()).doc.nodes.find(n=>n.id==='params').data.items[0].value,10)
  mark('子图面包屑可返回；带参数模板插入新 ID 副本，原图数值保持不变')

  await evaluate(`document.querySelector('.cv-stage').dispatchEvent(new MouseEvent('dblclick',{bubbles:true,clientX:500,clientY:350}))`)
  await waitFor(`!!document.querySelector('[aria-label="搜索可创建节点"]')`)
  await field('[aria-label="搜索可创建节点"]','关卡')
  assert.equal(await evaluate(`document.querySelectorAll('.cv-add-option [role=menuitem]').length`),1)
  await browser.click('[aria-label="收藏关卡"]')
  await text('关卡','.cv-add-option [role=menuitem]'); await settle()
  assert.ok(await evaluate(`JSON.parse(localStorage.getItem('ruojing.canvasNodeMenu.v1')).favorites.includes('level')`))
  mark('创建菜单搜索、收藏、最近使用可持久化')

  await send('Emulation.setDeviceMetricsOverride',{width:700,height:900,deviceScaleFactor:1,mobile:false}); await sleep(200)
  assert.ok(await evaluate(`document.documentElement.scrollWidth<=innerWidth+1`))
  assert.ok(await evaluate(`document.querySelector('.cv-stage').clientHeight>150`))
  await browser.click('.cv-workspace-actions .cv-mobile-library')
  assert.notEqual(await evaluate(`getComputedStyle(document.querySelector('.cv-palette')).display`),'none')
  await browser.click('.cv-palette button[aria-label="关闭左侧面板"]')
  assert.equal(await evaluate(`getComputedStyle(document.querySelector('.cv-palette')).display`),'none')
  assert.equal(await evaluate(`document.querySelector('.cv-workspace-actions .cv-mobile-library').getAttribute('aria-expanded')`),'false')
  mark('窄屏可打开结构面板并用关闭按钮收起，工具栏同步展开状态')
  await browser.screenshot(path.join(output,'narrow.png'))
  await send('Emulation.setDeviceMetricsOverride',{width:1440,height:1000,deviceScaleFactor:1,mobile:false})
  await evaluate(`document.documentElement.dataset.theme='dark'`); await sleep(200)
  await browser.screenshot(path.join(output,'dark.png'))
  assert.deepEqual(browser.errors,[]); assert.deepEqual(browser.consoleErrors,[])
  await writeFile(path.join(output,'results.json'),JSON.stringify({syntheticAI:true,checks,pageErrors:browser.errors,consoleErrors:browser.consoleErrors},null,2))
  console.log(`${checks.length} checks passed: ${output}`)
} catch (error) { await browser?.screenshot(path.join(output,'failure.png')).catch(()=>{}); await writeFile(path.join(output,'core.log'),log); console.error(output); throw error }
finally { await browser?.close(); core.kill() }
