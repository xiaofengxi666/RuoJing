// Isolated, repeatable browser baseline. Build web first; no model calls.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdir, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'
const root = fileURLToPath(new URL('../..', import.meta.url))
const label = (process.argv[2] || 'current').replace(/[^a-z0-9_-]/gi, '')
const output = path.join(root, '.validation', `canvas-performance-${label}-${Date.now()}`)
await mkdir(output, { recursive: true })
const port = await new Promise(resolve => { const server = createServer(); server.listen(0, '127.0.0.1', () => { const port = server.address().port; server.close(() => resolve(port)) }) })
const base = `http://127.0.0.1:${port}`, token = 'canvas-performance-fixture-0123456789abcdef'
const env = { ...process.env, RUOJING_HOME: path.join(output, 'data'), RUOJING_AUTH_TOKEN: token,
  RUOJING_CREATOR_ORIGINS: base, RUOJING_CORE_URL: base, RUOJING_WEB_DIST: process.env.CANVAS_WEB_DIST || path.join(root, 'web/dist'), PYTHONIOENCODING: 'utf-8' }
delete env.RUOJING_CREATOR_HOSTS
const core = spawn(process.env.RUOJING_PYTHON || 'python', ['-B', '-m', 'uvicorn', 'ruojing.app:app', '--port', String(port)],
  { cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore','pipe','pipe'] })
let log = '', browser
core.stdout.on('data', v => { log += v }); core.stderr.on('data', v => { log += v })
async function call(method, url, body) {
  const response = await fetch(base + url, { method, headers: { Authorization: `Bearer ${token}`, 'Content-Type':'application/json' }, body: body && JSON.stringify(body) })
  assert.ok(response.ok, await response.clone().text()); return response.json()
}
const samples = []
try {
  for (let i=0; i<100; i++) { try { if ((await fetch(base+'/api/health')).ok) break } catch {} if (core.exitCode !== null) throw Error(log); await sleep(100) }
  browser = await openBrowser({ executable: process.argv[3] || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe', profile:path.join(output,'browser') })
  await browser.send('Page.addScriptToEvaluateOnNewDocument', { source:`sessionStorage.setItem('ruojing.session:'+location.origin,${JSON.stringify(token)});localStorage.setItem('ruojing.view','canvas');` })
  await browser.send('Page.navigate', { url:base })
  await browser.waitFor('document.readyState === "complete"')
  for (const count of [100,200,400]) {
    const project = await call('POST','/api/projects',{name:`性能基线 ${count}`,engine:'web',dimension:'2d'})
    const nodes = Array.from({length:count},(_,i)=>({ id:`rule${i}`,type:'rule',name:`规则 ${i}`,x:(i%20)*350,y:Math.floor(i/20)*550,
      data:{when:'收集金币',then:'增加分数',enabled:true},synced:{when:'收集金币',then:'增加分数',enabled:true} }))
    const edges = nodes.slice(1).map((n,i)=>({id:`dep${i}`,from:`rule${i}`,to:n.id,kind:'dependency'}))
    edges.push(...nodes.filter((_,i)=>i%4===0&&i+20<count).map(n=>({id:`design${n.id}`,from:n.id,to:`rule${Number(n.id.slice(4))+20}`,kind:'influence'})))
    await call('PUT',`/api/projects/${project.id}/canvas`,{doc:{version:1,nodes,edges,removed:[],viewport:{x:70,y:60,zoom:0.6}},expected_revision:null})
    await browser.evaluate(`localStorage.setItem('ruojing.canvasProject',${JSON.stringify(project.id)})`)
    const started = performance.now()
    await browser.send('Page.reload')
    await browser.waitFor(`!!document.querySelector('[data-node=rule0]') && document.querySelector('.cv-project select')?.value === ${JSON.stringify(project.id)}`, 'canvas ready',30000)
    const loadMs = performance.now()-started
    await sleep(800)
    const result = await browser.evaluate(`(async()=>{
      let draftWrites=0;
      const original=Storage.prototype.setItem;
      Storage.prototype.setItem=function(k,v){ if(k.startsWith('ruojing.canvasDraft:'))draftWrites++; return original.call(this,k,v) };
      const head=document.querySelector('[data-node=rule0] .cv-node-head'), box=head.getBoundingClientRect();
      const x=box.x+80,y=box.y+20;
      head.dispatchEvent(new PointerEvent('pointerdown',{bubbles:true,button:0,clientX:x,clientY:y,pointerId:1}));
      const frames=[];let last=performance.now();
      for(let i=0;i<75;i++) {
        await new Promise(requestAnimationFrame);
        const now=performance.now();if(i>=15)frames.push(now-last);last=now;
        window.dispatchEvent(new PointerEvent('pointermove',{clientX:x+i*2,clientY:y+i*.3,pointerId:1}));
      }
      window.dispatchEvent(new PointerEvent('pointerup',{clientX:x+148,clientY:y+22.2,pointerId:1}));
      Storage.prototype.setItem=original;
      frames.sort((a,b)=>a-b);
      return {rendered:document.querySelectorAll('[data-node]').length,p50FrameMs:frames[Math.floor(frames.length*.5)],p95FrameMs:frames[Math.floor(frames.length*.95)],draftWrites};
    })()`)
    await browser.waitFor(`document.querySelector('.cv-save')?.textContent === '已保存'`, 'drag saved')
    const saved=await call('GET',`/api/projects/${project.id}/canvas`)
    assert.notEqual(saved.doc.nodes[0].x,0)
    const interaction = await browser.evaluate(`(async()=>{
      const settle=()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));
      const stage=document.querySelector('.cv-stage'),r=stage.getBoundingClientRect(),zoom=[];
      let last=performance.now();
      for(let i=0;i<50;i++) { stage.dispatchEvent(new WheelEvent('wheel',{bubbles:true,cancelable:true,deltaY:i%2?20:-20,clientX:r.x+r.width/2,clientY:r.y+r.height/2}));await settle();const now=performance.now();if(i>=10)zoom.push(now-last);last=now }
      const set=(e,value)=>{Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(e,value);e.dispatchEvent(new Event('input',{bubbles:true}))};
      const input=document.querySelector('.cv-inspector [aria-label="节点名称"]'),typing=[];
      for(let i=0;i<12;i++){const t=performance.now();set(input,'规则 0 '+i);await settle();typing.push(performance.now()-t)}
      const search=document.querySelector('[aria-label="搜索画布节点"]'),searchTimes=[];
      for(let i=0;i<12;i++){const t=performance.now();set(search,i%2?'':'规则 1');await settle();searchTimes.push(performance.now()-t)}
      const stats=values=>{values.sort((a,b)=>a-b);return{p50Ms:values[Math.floor(values.length*.5)],p95Ms:values[Math.floor(values.length*.95)]}};
      const searchCount=[...document.querySelectorAll('.cv-library .cv-hint')].find(e=>e.textContent.includes('个节点'))?.textContent||'';
      return {zoom:stats(zoom),typing:stats(typing),search:stats(searchTimes),searchResults:document.querySelectorAll('.cv-search-results button').length,searchCount};
    })()`)
    assert.equal(interaction.searchResults,Math.min(count,60))
    assert.match(interaction.searchCount,new RegExp(`^${count} / ${count} 个节点`))
    await browser.waitFor(`document.querySelector('.cv-save')?.textContent === '已保存'`, 'inputs saved')
    samples.push({count,edges:edges.length,loadMs,...result,...interaction}); console.log(JSON.stringify(samples.at(-1)))
  }
  assert.deepEqual(browser.errors,[])
  assert.deepEqual(browser.consoleErrors,[])
  await writeFile(path.join(output,'results.json'),JSON.stringify({label,fixture:'isolated synthetic rule graph; no model calls',measurement:'headless Chromium; zoom/input/search include two animation frames per sample',viewport:'1440x1000',zoom:.6,samples,pageErrors:browser.errors,consoleErrors:browser.consoleErrors},null,2))
  console.log(output)
} finally { await browser?.close();core.kill() }
