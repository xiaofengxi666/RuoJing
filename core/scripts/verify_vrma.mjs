// Real Edge, Blender and production APIs. All projects and assets are labelled isolated fixtures.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { cp, mkdir, readFile, writeFile } from 'node:fs/promises'
import { createHash } from 'node:crypto'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { build } from '../../web/node_modules/esbuild/lib/main.js'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const fixtureDir = path.resolve(process.argv[2] || path.join(root,'.validation/vrma-real-full-v2'))
const output = path.join(root,'.validation','vrma-browser-'+Date.now())
await mkdir(output,{recursive:true}); await cp(path.join(root,'web/dist'),path.join(output,'web'),{recursive:true})
await build({entryPoints:[path.join(root,'web/tests/vrma-runtime.ts')], bundle:true, format:'esm', outfile:path.join(output,'web/vrma-runtime.js')})
const port = await new Promise(resolve=>{const server=createServer();server.listen(0,'127.0.0.1',()=>{const p=server.address().port;server.close(()=>resolve(p))})})
const base=`http://127.0.0.1:${port}`, token='isolated-vrma-browser-test-0123456789'
const env={...process.env,RUOJING_HOME:path.join(output,'data'),RUOJING_AUTH_TOKEN:token,RUOJING_CREATOR_ORIGINS:base,RUOJING_WEB_DIST:path.join(output,'web'),PYTHONIOENCODING:'utf-8'}
delete env.RUOJING_CREATOR_HOSTS; delete env.RUOJING_ORDERS_DIR
const child=spawn(process.env.RUOJING_PYTHON || 'D:/dev/Python3.12.8/python.exe',['-B','scripts/serve_vrma_acceptance.py','--port',String(port),'--fixture',fixtureDir,'--blender',process.env.RUOJING_BLENDER || 'D:/Blender5/blender.exe'],{cwd:path.join(root,'core'),env,windowsHide:true,stdio:['ignore','pipe','pipe']})
let browser, log=''
child.stdout.on('data',data=>{log+=data}); child.stderr.on('data',data=>{log+=data})
const checks=[], mark=value=>{checks.push(value);console.log('PASS: '+value)}
const call=async(method,route,body)=>{const r=await fetch(base+route,{method,headers:{Authorization:`Bearer ${token}`,'Content-Type':'application/json'},body:body&&JSON.stringify(body)});assert.ok(r.ok,route+': '+await r.clone().text());return r.json()}
const hash=bytes=>createHash('sha256').update(bytes).digest('hex')
const sourceHash=hash(await readFile(path.join(fixtureDir,'source.blend')))
try {
  for(let i=0;i<100;i++){try{if((await fetch(base+'/api/health')).ok)break}catch{}if(child.exitCode!==null)throw Error(log);await sleep(100)}
  const project=await call('POST','/api/projects',{name:'VRMA 动作 · 隔离测试',engine:'web',dimension:'3d'})
  const fixture=await call('POST',`/api/acceptance/vrma/${project.id}`)
  await call('PUT',`/api/projects/${project.id}/canvas`,{doc:{version:1,nodes:[{id:'character',type:'model3d',name:'VRMA 功能测试',x:100,y:100,data:{prompt:'合成样本，不代表美术质量',asset_id:fixture.models.source.id,candidates:[fixture.models.source.id,fixture.models.tall.id],reference_asset_id:fixture.reference_asset_id}}],edges:[]}})
  const assets=()=>call('GET',`/api/projects/${project.id}/assets`)
  browser=await openBrowser({executable:process.env.RUOJING_BROWSER || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',profile:path.join(output,'browser'),width:1600,height:1050})
  const {evaluate,waitFor,send,click,screenshot}=browser
  const clickText=(selector,text)=>evaluate(`(()=>{const e=[...document.querySelectorAll(${JSON.stringify(selector)})].find(e=>e.textContent.includes(${JSON.stringify(text)}));if(!e||e.disabled)throw Error('Missing or disabled '+${JSON.stringify(text)});e.click()})()`)
  const field=(selector,value,tag='input')=>evaluate(`(()=>{const e=document.querySelector(${JSON.stringify(selector)});Object.getOwnPropertyDescriptor(${tag==='select'?'HTMLSelectElement':'HTMLInputElement'}.prototype,'value').set.call(e,${JSON.stringify(value)});e.dispatchEvent(new Event(${JSON.stringify(tag==='select'?'change':'input')},{bubbles:true}))})()`)
  await send('Page.addScriptToEvaluateOnNewDocument',{source:`sessionStorage.setItem('ruojing.session:'+location.origin,${JSON.stringify(token)});localStorage.setItem('ruojing.view','canvas')`})
  await send('Page.navigate',{url:base})
  await waitFor(`!!document.querySelector('.cv-open-workbench')`,'3D canvas node');await click('.cv-open-workbench')
  await waitFor(`!!document.querySelector('.vrm-motion-library') && !!document.querySelector('.model-viewer-avatar-controls')`,'VRMA library in quick workbench',20000)
  await click('.vrm-motion-library summary')
  const dom=await send('DOM.getDocument',{}), input=await send('DOM.querySelector',{nodeId:dom.root.nodeId,selector:'input[aria-label="导入 VRMA 动作文件"]'})
  await send('DOM.setFileInputFiles',{nodeId:input.nodeId,files:[path.join(fixtureDir,'walk.vrma')]})
  await waitFor(`document.querySelector('.model-motion-status')?.textContent.includes('已匹配')`,'uploaded VRMA retargeted',20000)
  const uploaded=(await assets()).find(asset=>asset.source==='upload'&&asset.path.endsWith('.vrma'))
  assert.ok(uploaded);assert.equal(uploaded.kind,'file')
  assert.equal((await call('GET',`/api/projects/${project.id}/canvas`)).doc.nodes[0].data.asset_id,fixture.models.source.id)
  const urls={source:fixture.models.source.url,tall:fixture.models.tall.url,motion:uploaded.url,expressions:fixture.models.expressions.url}
  const runtime=await evaluate(`import('/vrma-runtime.js').then(m=>m.verifyVrma(${JSON.stringify(urls)},${JSON.stringify(token)}))`)
  mark('Real VRMA import retargets two different-height/named rigs, scales root motion, preserves STEP and morph expressions, and restores raw playback')
  await field('select[aria-label="动画播放速度"]','0.5','select');await click('button[aria-label="播放模型动画"]')
  await waitFor(`parseFloat(document.querySelector('.model-viewer-animation > span')?.textContent)>0.1`,'motion clock advances')
  await click('button[aria-label="暂停模型动画"]')
  assert.ok(await evaluate(`(()=>{const e=document.querySelector('select[aria-label="模型动画"]'),r=e.getBoundingClientRect();return document.elementFromPoint(r.x+r.width/2,r.y+r.height/2)===e})()`), 'Camera controls must not cover the motion selector')
  await screenshot(path.join(output,'01-vrma-import.png'))
  await clickText('.mw-tabs button','模型候选')
  await field('select[aria-label="选择已有 3D 模型"]',fixture.models.tall.id,'select')
  await waitFor(`document.querySelector('.model-motion-status')?.textContent.includes('已匹配') && Math.abs(parseFloat(document.querySelector('.model-inspection-info')?.textContent.split('×')[1] || '')-2.295)<.01`,'same motion reused on tall avatar',20000)
  await click('.vrm-motion-library summary')
  await field('input[aria-label="VRMA 导出动作名称"]','idle')
  await click('.vrm-motion-export button')
  await waitFor(`document.querySelector('.vrm-motion-library p[role=status]')?.textContent.includes('已保存独立')`,'export from VRM asset')
  const standalone=(await assets()).find(asset=>asset.source==='avatar_animation'&&asset.meta.provenance.source_mode==='vrm')
  assert.ok(standalone&&standalone.name==='idle.vrma')
  mark('Workbench stores imported motions independently, reuses the selection on another model, and exports an embedded clip to the library')
  const endpoint=`/api/projects/${project.id}/canvas/character/character-workflow`
  const canvas=await call('GET',`/api/projects/${project.id}/canvas`)
  await call('POST',endpoint,{request_id:'vrma-character',expected_canvas_revision:canvas.revision,reference_asset_id:fixture.reference_asset_id,brief:'明确标注的合成 VRMA 工作流测试',candidate_count:1,delivery:'vrm',avatar_meta:{name:'Synthetic VRMA source',authors:['Isolated fixture']}})
  const workflow=()=>call('GET',endpoint)
  const change=async(action,stage,fields={})=>{const state=(await workflow()).workflow;return call('POST',endpoint+'/'+action,{request_id:crypto.randomUUID(),expected_revision:state.revision,version_id:state.active_version_id,stage,...fields})}
  const specs=(await workflow()).stages
  for(const spec of specs){await change('external',spec.id,{result:fixture.results[spec.id]});if(spec.id==='avatar')break;const attempt=(await workflow()).workflow.versions[0].stages.find(s=>s.id===spec.id).attempts.at(-1);await change('approve',spec.id,{attempt_id:attempt.id,checks:spec.checks,selections:spec.id==='candidates'?Object.fromEntries(fixture.results.candidates.outputs.map(o=>[o.slot,o.asset_id])):{}})}
  await clickText('.mw-mode-tabs button','角色工作流')
  await waitFor(`!!document.querySelector('.cw-library .vrm-motion-library') && !!document.querySelector('.model-viewer-avatar-controls')`,'motion library in seventh stage',20000)
  const before=(await workflow()).workflow
  await click('.cw-library .vrm-motion-library summary')
  await field('select[aria-label="VRMA 导出来源"]','blender','select')
  await field('input[aria-label="VRMA 导出动作名称"]','walk')
  await click('.vrm-motion-export button')
  await waitFor(`document.querySelector('.vrm-motion-library p[role=status]')?.textContent.includes('已保存独立') && document.querySelector('.model-motion-status')?.textContent.includes('已匹配')`,'real Blender motion export',20000)
  const produced=(await assets()).find(asset=>asset.source==='avatar_animation'&&asset.meta.provenance.source_mode==='blender')
  assert.ok(produced);assert.deepEqual((await workflow()).workflow,before)
  const download=await fetch(base+produced.url,{headers:{Authorization:`Bearer ${token}`}})
  assert.equal(Buffer.from(await download.arrayBuffer()).subarray(0,4).toString(),'glTF')
  mark('Character workbench exports a real saved Blender action, records provenance, and leaves all stage approvals unchanged')
  await field('select[aria-label="效果对比基准"]',fixture.models.tall.id,'select')
  await waitFor(`document.querySelectorAll('.model-motion-status').length===2 && [...document.querySelectorAll('.model-motion-status')].every(e=>e.textContent.includes('已匹配'))`,'VRMA on both comparison avatars',20000)
  await field('.cw-preview-pane:first-child select[aria-label="动画播放速度"]','0.25','select')
  await waitFor(`document.querySelectorAll('select[aria-label="动画播放速度"]')[1]?.value==='0.25'`,'synchronized VRMA playback speed')
  assert.ok(await evaluate(`[...document.querySelectorAll('select[aria-label="模型动画"]')].every(e=>e.selectedOptions[0].textContent.includes('VRMA'))`))
  await click('.cw-preview-pane:first-child button[aria-label="播放模型动画"]')
  await waitFor(`document.querySelectorAll('button[aria-label="暂停模型动画"]').length===2 && [...document.querySelectorAll('.model-viewer-animation > span')].every(e=>parseFloat(e.textContent)>.1)`,'both VRMA clocks advance together')
  await click('.cw-preview-pane:first-child button[aria-label="暂停模型动画"]')
  assert.ok(await evaluate(`[...document.querySelectorAll('.cw-preview-pane')].every(e=>e.querySelector('.cw-comparison-label').getBoundingClientRect().bottom<=e.querySelector('.model-viewer-animation').getBoundingClientRect().top)`), 'Comparison names must not cover the motion controls')
  await screenshot(path.join(output,'02-vrma-comparison.png'))
  await field('select[aria-label="VRMA 动作文件"]','','select')
  await waitFor(`![...document.querySelectorAll('select[aria-label="模型动画"] option')].some(e=>e.textContent.includes('VRMA'))`,'remove external clip')
  await field('.cw-preview-pane:first-child select[aria-label="模型动画"]','1','select')
  assert.ok(await evaluate(`[...document.querySelectorAll('select[aria-label="模型动画"]')].every(e=>e.selectedOptions[0].textContent==='walk')`))
  await field('select[aria-label="VRMA 动作文件"]',produced.id,'select')
  await waitFor(`document.querySelector('.model-motion-status')?.textContent.includes('已匹配')`,'reuse saved motion')
  mark('Two VRM previews share the external clip and speed; removing it restores the built-in animation list')
  await field('select[aria-label="效果对比基准"]','','select')
  await send('Emulation.setDeviceMetricsOverride',{width:600,height:900,deviceScaleFactor:1,mobile:false});await sleep(300)
  assert.ok(await evaluate(`document.querySelector('.character-workflow').scrollWidth<=document.querySelector('.model-workbench-modal').clientWidth`))
  await evaluate(`document.querySelector('.vrm-motion-library').scrollIntoView({block:'start'})`)
  assert.ok(await evaluate(`document.querySelector('.vrm-motion-library').getBoundingClientRect().width>400`), 'Narrow motion library must offer a readable full-width form')
  await screenshot(path.join(output,'03-vrma-narrow.png'))
  assert.equal(hash(await readFile(path.join(fixtureDir,'source.blend'))),sourceHash)
  assert.deepEqual(browser.errors,[]);assert.deepEqual(browser.consoleErrors,[])
  mark('Narrow workbench remains usable; original Blender source is unchanged and browser reports no errors')
  const report={checks,runtime,syntheticFixtures:true,realBlender:true,paidProviderCalls:0,output}
  await writeFile(path.join(output,'report.json'),JSON.stringify(report,null,2));console.log(JSON.stringify(report,null,2))
}catch(error){if(browser){await browser.screenshot(path.join(output,'failure.png')).catch(()=>{});await writeFile(path.join(output,'failure-dom.txt'),await browser.evaluate('document.body.innerText').catch(()=>''))}console.error('Artifacts:',output);throw error}
finally{if(browser)await browser.close();child.kill();await writeFile(path.join(output,'server.log'),log)}
