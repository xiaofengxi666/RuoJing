// P1/P2 acceptance in an isolated Core and installed Chromium. AI output and
// historical playtest data are fixtures; save/compile/binding/import/diff/restore
// APIs, resource grants, DOM interactions and undo all use production code.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdir, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root=fileURLToPath(new URL('../..',import.meta.url))
const output=path.join(root,'.validation','canvas-workbench-'+Date.now())
await mkdir(output,{recursive:true})
const port=await new Promise(resolve=>{const s=createServer();s.listen(0,'127.0.0.1',()=>{const p=s.address().port;s.close(()=>resolve(p))})})
const base=`http://127.0.0.1:${port}`,token='canvas-workbench-fixture-0123456789abcdef'
const env={...process.env,RUOJING_HOME:path.join(output,'data'),RUOJING_AUTH_TOKEN:token,RUOJING_CREATOR_ORIGINS:base,RUOJING_CORE_URL:base,RUOJING_WEB_DIST:process.env.RUOJING_WEB_DIST||path.join(root,'web/dist'),PYTHONIOENCODING:'utf-8'}
delete env.RUOJING_CREATOR_HOSTS
const core=spawn(process.env.RUOJING_PYTHON||'python',['-B','-m','uvicorn','ruojing.app:app','--port',String(port)],{cwd:path.join(root,'core'),env,windowsHide:true,stdio:['ignore','pipe','pipe']})
let log='',browser
core.stdout.on('data',v=>{log+=v});core.stderr.on('data',v=>{log+=v})
const checks=[],mark=s=>{checks.push(s);console.log('PASS: '+s)}
async function call(method,url,body){const r=await fetch(base+url,{method,headers:{Authorization:`Bearer ${token}`,'Content-Type':'application/json'},body:body&&JSON.stringify(body)});assert.ok(r.ok,await r.clone().text());return r.json()}
async function python(source,args){
  const p=spawn(process.env.RUOJING_PYTHON||'python',['-B','-c',source,...args],{cwd:path.join(root,'core'),env,windowsHide:true,stdio:['ignore','pipe','pipe']})
  let out='',err='';p.stdout.on('data',v=>{out+=v});p.stderr.on('data',v=>{err+=v})
  const code=await new Promise(resolve=>p.on('exit',resolve));assert.equal(code,0,err);return JSON.parse(out)
}
try{
  for(let i=0;i<100;i++){try{if((await fetch(base+'/api/health')).ok)break}catch{}if(core.exitCode!==null)throw Error(log);await sleep(100)}
  const project=await call('POST','/api/projects',{name:'画布 P1 P2 验收',engine:'web',dimension:'2d'})
  const pid=project.id,url=`/api/projects/${pid}/canvas`
  const history=await python(`
import os,sys,json,base64
from pathlib import Path
from types import SimpleNamespace
from ruojing.storage import Storage
from ruojing.events import now
from ruojing.task_changes import record_change
s=Storage(Path(os.environ['RUOJING_HOME']));pid=sys.argv[1];rid='run_workbench_fixture'
s.write_game_file(pid,'index.html','<h1>Canvas acceptance fixture</h1>')
s.write_game_file(pid,'src/main.js','const SPEED = 10;\\n')
first=s.history.capture(pid,kind='run_start',label='修改前')
s.write_game_file(pid,'src/main.js','const SPEED = 20;\\n')
ctx=SimpleNamespace(project_id=pid,run_id=rid,task_id='task',role='web_engineer',active_tool='write_file',active_call_key='fixture',services=SimpleNamespace(storage=s))
record_change(ctx,pid,'src/main.js',b'const SPEED = 10;\\n',b'const SPEED = 20;\\n')
revision=s.game_revision(pid);stamp=now()
folder=s.project_dir(pid)/'playtests'/'fixture';folder.mkdir(parents=True)
(folder/'frame.png').write_bytes(base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aFOkAAAAASUVORK5CYII='))
(folder/'report.json').write_text('{}',encoding='utf-8')
evidence=dict(id='play',name='历史验收样例',device='desktop',ok=True,revision=revision,report_url=f'/files/{pid}/playtests/fixture/report.json',screenshots=[dict(file='frame.png',label='验收截图样例',url=f'/files/{pid}/playtests/fixture/frame.png')],checks=[],errors=[])
task=dict(id='task',title='调整移动速度',role='web_engineer',status='completed',canvas_node_ids=['proof'],error='',result='修改完成',depends_on=[],artifacts=[],instructions='fixture')
qa=dict(id='qa',title='验收',role='qa',status='completed',error='',result='',depends_on=['task'],artifacts=[],instructions='',qa=dict(passed=True,summary='通过',issues=[],checks={a:dict(ok=True,revision=revision) for a in ('validate','run')}),experience=dict(passed=True,summary='历史试玩夹具',revision=revision,evidence=[evidence],issues=[],suggestions=[],unverified=[],regression_receipts={'play':dict(source='previous_task',reason='')}))
run=dict(id=rid,project_id=pid,status='completed',created_at=stamp,finished_at=stamp,tasks=[task,qa],final_qa_id='qa',final_playtest_id='qa',error='',prompt='fixture',mode='expert',events=[])
s.save_run(run);last=s.history.capture(pid,kind='run_end',label='修改后',run=run,parent_id=first['id'])
print(json.dumps(dict(before=first['id'],after=last['id'],revision=revision)))
`,[pid])
  const rule=(id,name,x,y)=>({id,type:'rule',name,x,y,data:{when:'碰撞',then:'增加分数',enabled:true},synced:{when:'碰撞',then:'增加分数',enabled:true}})
  const value={id:'speed',key:'SPEED',label:'移动速度',kind:'number',value:10,binding:{file:'src/main.js',anchor:'const SPEED = 10'}}
  const initial={version:1,nodes:[{id:'p',type:'params',name:'游戏参数',x:0,y:0,data:{items:[{...value,value:15}]},synced:{items:[value]},exec:{group:'balance'}},rule('r1','碰撞规则',370,0),rule('r2','得分规则',740,0),{id:'note',type:'note',name:'手工便签',x:0,y:450,data:{text:'始终保留这条设计备注'}},{...rule('proof','已完成的修改',370,450),evidence:{run_id:'run_workbench_fixture',task_ids:['task']}}],edges:[{id:'influence',from:'p',to:'r1',kind:'influence'}],removed:[],viewport:{x:50,y:60,zoom:.65}}
  await call('PUT',url,{doc:{...initial,game_source_revision:history.revision},expected_revision:null})
  browser=await openBrowser({executable:process.argv[2]||'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',profile:path.join(output,'edge')})
  const {evaluate,waitFor,send}=browser
  await send('Page.addScriptToEvaluateOnNewDocument',{source:`
    sessionStorage.setItem('ruojing.session:'+location.origin,${JSON.stringify(token)});
    localStorage.setItem('ruojing.view','canvas');localStorage.setItem('ruojing.canvasProject',${JSON.stringify(pid)});localStorage.setItem('ruojing.canvasCompact','off');
    window.probe={requests:[],fail:true};const original=fetch.bind(window);
    window.fetch=async(url,options={})=>{
      const p=String(url),json=v=>new Response(JSON.stringify(v),{status:200,headers:{'Content-Type':'application/json'}});
      if(p.endsWith('/canvas/extract'))return json({summary:'增量读取样例',nodes:[{type:'params',name:'游戏参数',data:{items:[{id:'new-source',key:'SPEED',label:'移动速度',kind:'number',value:20,binding:{file:'src/main.js',anchor:'const SPEED = 20'}}]}}],edges:[]});
      if(p.endsWith('/canvas/assist')){const body=JSON.parse(options.body),n=body.nodes[0];probe.requests.push(n.id);if(n.id==='r2'&&probe.fail){probe.fail=false;return new Response(JSON.stringify({detail:'模型暂时失败'}),{status:502,headers:{'Content-Type':'application/json'}})}return json({summary:'调整'+n.name,changes:[{id:n.id,name:n.name,data:{...n.data,then:'AI修改'+n.id,structure:null}}],new_nodes:[]})}
      return original(url,options);
    };`})
  await send('Page.navigate',{url:base})
  await waitFor(`!!document.querySelector('[data-node=r1]')`,'canvas ready')
  const clickText=async(text,scope='button')=>evaluate(`(()=>{const e=[...document.querySelectorAll(${JSON.stringify(scope)})].find(e=>e.textContent.includes(${JSON.stringify(text)}));if(!e||e.disabled)throw Error('Missing/disabled: '+${JSON.stringify(text)});e.click()})()`)
  const field=async(selector,value)=>evaluate(`(()=>{const e=document.querySelector(${JSON.stringify(selector)});if(!e)throw Error('Missing field '+${JSON.stringify(selector)});e.focus();const proto=e.tagName==='SELECT'?HTMLSelectElement.prototype:e.tagName==='TEXTAREA'?HTMLTextAreaElement.prototype:HTMLInputElement.prototype;Object.getOwnPropertyDescriptor(proto,'value').set.call(e,${JSON.stringify(value)});e.dispatchEvent(new Event(e.tagName==='SELECT'?'change':'input',{bubbles:true}))})()`)
  const tab=t=>t==='画布'?clickText('结构与复用','.cv-left-tabs button'):clickText(t,'.cv-side-tabs button')
  const settle=()=>waitFor(`document.querySelector('.cv-save')?.textContent==='已保存'`,'saved')
  const saved=()=>call('GET',url)
  async function select(ids){
    await evaluate(`document.querySelector('.cv-stage').dispatchEvent(new PointerEvent('pointerdown',{bubbles:true,button:0,clientX:10,clientY:10}));window.dispatchEvent(new PointerEvent('pointerup'))`)
    for(let i=0;i<ids.length;i++)await evaluate(`document.querySelector('[data-node="${ids[i]}"] [data-node-drag]').dispatchEvent(new PointerEvent('pointerdown',{bubbles:true,button:0,shiftKey:${i>0},clientX:100,clientY:100}));window.dispatchEvent(new PointerEvent('pointerup'))`)
  }
  await select(['proof']);await tab('节点');await waitFor(`!!document.querySelector('.cv-verification.passed')`,'current QA and playtest pass')
  await clickText('历史验收样例','.cv-node-evidence .playtest-record summary')
  await waitFor(`document.querySelector('.cv-node-evidence .playtest-record[open] .playtest-shots img')?.naturalWidth===1`,'reused screenshot loads')
  assert.ok(await evaluate(`document.querySelector('.cv-node-evidence .playtest-record[open] summary').textContent.includes('复用先前任务的记录')`))
  await evaluate(`document.querySelector('.cv-node-evidence .playtest-record[open]').scrollIntoView({block:'center'})`)
  await browser.screenshot(path.join(output,'regression-receipt.png'))
  await clickText('历史验收样例','.cv-node-evidence .playtest-record summary')
  mark('画布试玩记录：标记先前任务的复用来源，原截图可打开')
  await field('[data-node=proof] textarea[placeholder^="结果"]','尚未应用的设计');await waitFor(`!!document.querySelector('.cv-verification.stale')`)
  await evaluate(`document.activeElement.blur();window.dispatchEvent(new KeyboardEvent('keydown',{key:'z',ctrlKey:true,bubbles:true}))`)
  await waitFor(`!!document.querySelector('.cv-verification.passed')`);await settle()
  mark('验收判定：当前源码的 QA 与试玩通过才显示通过，后续设计编辑立即使节点证据过期')
  await tab('画布');await clickText('从游戏读取','.cv-palette button')
  await waitFor(`!!document.querySelector('.modal-body .cv-merge-fields fieldset')`,'incremental conflict')
  assert.ok(await evaluate(`document.querySelector('.modal-footer .primary').disabled`))
  await browser.click('.cv-merge-fields input')
  await clickText('应用增量更新','.modal-footer button');await settle()
  let doc=(await saved()).doc
  assert.equal(doc.nodes.length,5);assert.equal(doc.nodes.find(n=>n.id==='p').data.items[0].value,15);assert.equal(doc.nodes.find(n=>n.id==='p').synced.items[0].value,20)
  assert.equal(doc.nodes.find(n=>n.id==='p').x,0);assert.equal(doc.nodes.find(n=>n.id==='p').exec.group,'balance');assert.ok(doc.nodes.some(n=>n.id==='note'))
  await clickText('从游戏读取','.cv-palette button');await waitFor(`document.querySelector('.modal-title')?.textContent.includes('增量')`);await clickText('应用增量更新','.modal-footer button');await settle();assert.equal((await saved()).doc.nodes.length,5)
  mark('增量读取：同字段冲突需选择，保留手工数值、节点、布局和配置；重复读取不重复建点')

  await select(['r1']);await tab('节点')
  await field('[aria-label="任务分组"]','shared');await field('[aria-label="节点模型"]','fixture-model');await field('[aria-label="失败重试次数"]','2')
  await field('[aria-label="节点工具"]','engine_validate, engine_run');await evaluate(`document.querySelector('[aria-label="节点工具"]').blur()`)
  await select(['r2']);await field('[aria-label="任务分组"]','shared');await clickText('查看实际任务分组');await waitFor(`document.querySelector('.cv-task-groups')?.textContent.includes('碰撞规则')`)
  assert.ok(await evaluate(`[...document.querySelectorAll('.cv-task-groups article')].some(e=>e.textContent.includes('碰撞规则')&&e.textContent.includes('得分规则'))`))
  await select(['p']);await field('[aria-label="依赖目标"]','r1');await clickText('添加任务依赖');await settle()
  let plan=await call('POST',url+'/compile',{}),shared=plan.tasks.find(t=>t.canvas_node_ids.includes('r1'))
  assert.deepEqual(shared.canvas_node_ids,['r1','r2']);assert.equal(shared.retries,2);assert.equal(shared.model,'fixture-model');assert.deepEqual(shared.tools,['engine_validate','engine_run']);assert.equal(shared.depends_on.length,1)
  mark('节点检查器：配置保存，同名任务组可合并断开的节点，依赖排序独立于玩法影响')

  await select(['r1']);await field('[data-node=r1] [aria-label="规则表达"]','structured');await field('[data-node=r1] [aria-label="事件类型"]','collision')
  await clickText('添加条件','[data-node=r1] button');await field('[data-node=r1] [aria-label="条件字段"]','score');await field('[data-node=r1] [aria-label="条件值"]','10')
  await field('[data-node=r1] [aria-label="动作类型"]','add');await field('[data-node=r1] [aria-label="动作目标"]','score');await field('[data-node=r1] [aria-label="动作值"]','20');await settle()
  plan=await call('POST',url+'/compile',{});assert.ok(plan.tasks.find(t=>t.canvas_node_ids.includes('r1')).instructions.includes('"target": "score", "value": "20"'))
  await browser.screenshot(path.join(output,'structured-inspector.png'))
  mark('结构化规则：事件、条件和顺序动作保存，并完整进入编译任务')

  await field('[data-node=r1] [aria-label="规则表达"]','text');await select(['r1','r2']);await clickText('AI 对话','.cv-left-tabs button');await field('.cv-instruction','提高奖励反馈');await clickText('生成修改建议','.cv-assistant-pane button')
  await waitFor(`!!document.querySelector('.cv-ai-failures')&&!!document.querySelector('.cv-proposal')`)
  await evaluate(`document.querySelector('.cv-proposal input[type=checkbox]').click()`)
  await clickText('只重试失败项');await waitFor('probe.requests.length===3&&!document.querySelector(".cv-ai-failures")')
  assert.deepEqual(await evaluate('probe.requests'),['r1','r2','r2'])
  assert.equal(await evaluate(`[...document.querySelectorAll('.cv-proposal input[type=checkbox]')].filter(e=>e.checked).length`),1)
  await clickText('采纳到画布','.cv-proposal-actions button');await settle();doc=(await saved()).doc
  assert.equal(doc.nodes.find(n=>n.id==='r2').data.then,'AI修改r2');assert.notEqual(doc.nodes.find(n=>n.id==='r1').data.then,'AI修改r1')
  assert.ok(await evaluate(`document.querySelector('.cv-proposal')?.textContent.includes('碰撞规则')`))
  await clickText('放弃','.cv-proposal-actions button')
  mark('AI 部分失败：成功建议保留，只重试失败节点，保留勾选状态并仅采纳所选项')

  // Deliberately invalidate a binding through an external source edit.
  await python(`import os,sys,json;from pathlib import Path;from ruojing.storage import Storage;s=Storage(Path(os.environ['RUOJING_HOME']));s.write_game_file(sys.argv[1],'src/main.js','const SPEED = 25;\\n');print('{}')`,[pid])
  await select(['p']);await tab('节点');await clickText('检查源码绑定');await waitFor(`!!document.querySelector('.cv-binding-results button')`)
  assert.ok(await evaluate(`document.querySelector('.cv-binding-results').textContent.includes('移动速度')`))
  await field('[aria-label="移动速度关联候选"]','0');await clickText('校验并关联');await waitFor('!document.querySelector(".cv-binding-results")','binding request completed');await settle()
  doc=(await saved()).doc;const p=doc.nodes.find(n=>n.id==='p');assert.equal(p.data.items[0].value,15);assert.equal(p.synced.items[0].value,25);assert.equal(p.data.items[0].binding.anchor,'const SPEED = 25')
  mark('绑定修复：定位具体项、显示源码候选，重新关联保留目标值并更新真实同步基线')

  await tab('画布');await field('[aria-label="搜索画布节点"]','得分');await waitFor(`document.querySelectorAll('.cv-search-results button').length===1`)
  assert.equal(await evaluate(`document.querySelectorAll('.cv-node').length`),1)
  await clickText('得分规则','.cv-search-results button');await select(['r1','r2']);await field('[aria-label="新画布分组"]','奖励反馈');await clickText('将选中 2 个节点归组')
  await clickText('折叠分组','.cv-library-row button');await waitFor(`!!document.querySelector('[data-group="奖励反馈"]')`)
  assert.ok(!await evaluate(`document.querySelector('[data-node=r2]')`))
  await browser.screenshot(path.join(output,'group-library.png'))
  await clickText('展开分组','.cv-library-row button');await select(['r1','r2']);await field('[aria-label="模板名称"]','奖励子图');await clickText('保存选中子图');await clickText('插入','.cv-library-row button')
  await waitFor(`document.querySelector('.modal-title')?.textContent.includes('导入预览')`);await clickText('追加到画布','.modal-footer button');await settle()
  doc=(await saved()).doc;assert.equal(doc.nodes.length,7);assert.ok(doc.nodes.slice(5).every(n=>!n.synced&&!n.evidence&&!n.source_key));assert.equal(doc.nodes[5].exec.group,'shared')
  await evaluate(`document.activeElement.blur();window.dispatchEvent(new KeyboardEvent('keydown',{key:'z',ctrlKey:true,bubbles:true}))`);await settle();assert.equal((await saved()).doc.nodes.length,5)
  mark('搜索、分组折叠和子图模板：定位正确，模板保留配置并清除旧项目状态，插入可撤销')

  const imported={format:'ruojing-canvas',version:1,doc:{version:1,nodes:[rule('imported','导入规则',0,0)],edges:[],removed:[]}}
  await evaluate(`(()=>{const dt=new DataTransfer();dt.items.add(new File([${JSON.stringify(JSON.stringify(imported))}],'canvas.json',{type:'application/json'}));const input=document.querySelector('.cv-library input[type=file]');input.files=dt.files;input.dispatchEvent(new Event('change',{bubbles:true}))})()`)
  await waitFor(`document.querySelector('.modal-title')?.textContent.includes('导入预览')`);await clickText('追加到画布','.modal-footer button');await settle();assert.equal((await saved()).doc.nodes.length,6)
  await evaluate(`(()=>{window.exported=null;const original=URL.createObjectURL;URL.createObjectURL=b=>{b.text().then(t=>window.exported=JSON.parse(t));return original(b)}})()`)
  await clickText('导出完整画布');await waitFor('!!window.exported');assert.equal(await evaluate('window.exported.doc.nodes.length'),6)
  await field('[aria-label="节点状态筛选"]','pending');await waitFor(`document.querySelector('.cv-search-results')?.textContent.includes('导入规则')`)
  mark('JSON 导入经后端校验并追加；完整导出包含新增节点，状态筛选显示待同步项')

  await field('[aria-label="节点状态筛选"]','all');await select(['proof']);await tab('节点');await waitFor(`!!document.querySelector('.cv-verification.stale')`,'changed source invalidates proof')
  await clickText('查看文件差异');await waitFor(`document.querySelector('.cv-node-evidence pre')?.textContent.includes('SPEED = 20')`)
  await clickText('历史验收样例','.playtest-record summary');await waitFor(`document.querySelector('.playtest-shots img')?.naturalWidth===1`,'protected screenshot loads')
  await evaluate(`document.querySelector('.cv-node-evidence').scrollIntoView({block:'start'})`)
  await browser.screenshot(path.join(output,'evidence.png'))
  await clickText('比较 / 恢复：修改前');await waitFor(`document.querySelector('.modal-title')?.textContent.includes('恢复工程版本')`)
  await clickText('恢复此版本并保留当前备份','.modal-footer button');await waitFor(`!document.querySelector('.modal-title')`,'restore done');await settle()
  const versions=await call('GET',`/api/projects/${pid}/versions`)
  assert.ok(versions.versions.some(v=>v.kind==='before_restore'));assert.ok(versions.versions.some(v=>v.restored_from===history.before))
  assert.ok((await saved()).doc.nodes.filter(n=>n.type!=='note').every(n=>n.synced===null))
  assert.ok((await saved()).doc.nodes.some(n=>n.name==='导入规则'))
  mark('节点证据：真实任务差异与受保护截图可读，源码变化使验收过期；恢复版本先备份并保留画布设计')

  await tab('画布');await send('Emulation.setDeviceMetricsOverride',{width:700,height:900,deviceScaleFactor:1,mobile:false});await sleep(200)
  assert.ok(await evaluate(`document.documentElement.scrollWidth<=innerWidth+1`));assert.ok(await evaluate(`document.querySelector('.cv-workbench').clientHeight>100`))
  await browser.screenshot(path.join(output,'narrow.png'))
  mark('窄窗口：侧栏移至底部，搜索与模板面板可滚动，无页面横向溢出')
  assert.deepEqual(browser.errors,[]);assert.deepEqual(browser.consoleErrors,[])
  await writeFile(path.join(output,'results.json'),JSON.stringify({checks,pageErrors:browser.errors,consoleErrors:browser.consoleErrors},null,2))
  console.log(`${checks.length} checks passed: ${output}`)
}catch(e){await browser?.screenshot(path.join(output,'failure.png')).catch(()=>{});await writeFile(path.join(output,'core.log'),log);console.error(output);throw e}
finally{await browser?.close();core.kill()}
