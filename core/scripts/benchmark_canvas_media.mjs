// Repeatable mixed-media browser benchmark with isolated, explicitly synthetic data.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { cp, mkdir, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const label = (process.argv[2] || 'current').replace(/[^a-z0-9_-]/gi, '')
const output = path.join(root, '.validation', `canvas-media-performance-${label}-${Date.now()}`)
await mkdir(output, { recursive: true })
const webDist = path.join(output, 'web')
await cp(process.env.CANVAS_WEB_DIST || path.join(root, 'web/dist'), webDist, { recursive: true })
const port = await new Promise(resolve => { const server = createServer(); server.listen(0, '127.0.0.1', () => { const port = server.address().port; server.close(() => resolve(port)) }) })
const base = `http://127.0.0.1:${port}`, token = 'isolated-media-benchmark-0123456789abcdef'
const env = { ...process.env, RUOJING_HOME: path.join(output, 'data'), RUOJING_AUTH_TOKEN: token,
  RUOJING_CREATOR_ORIGINS: base, RUOJING_WEB_DIST: webDist, PYTHONIOENCODING: 'utf-8' }
delete env.RUOJING_CREATOR_HOSTS
const child = spawn(process.env.RUOJING_PYTHON || 'python', ['-B', 'scripts/serve_canvas_creation_acceptance.py', '--port', String(port)],
  { cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
let browser, log = ''
child.stdout.on('data', chunk => { log += chunk }); child.stderr.on('data', chunk => { log += chunk })
const call = async (method, endpoint, body) => {
  const response = await fetch(base + endpoint, { method, headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' }, body: body && JSON.stringify(body) })
  assert.ok(response.ok, await response.clone().text()); return response.json()
}
const samples = []
try {
  for (let i = 0; i < 100; i++) { try { if ((await fetch(base + '/api/health')).ok) break } catch {} if (child.exitCode !== null) throw Error(log); await sleep(100) }
  browser = await openBrowser({ executable: process.argv[3] || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe', profile: path.join(output, 'browser') })
  const { send, evaluate, waitFor } = browser
  await send('Page.addScriptToEvaluateOnNewDocument', { source: `sessionStorage.setItem('ruojing.session:'+location.origin,${JSON.stringify(token)});localStorage.setItem('ruojing.view','canvas');performance.setResourceTimingBufferSize(2000);` })
  await send('Page.navigate', { url: base })
  await waitFor('document.readyState === "complete"')
  const video = await evaluate(`(async () => {
    const canvas=document.createElement('canvas');canvas.width=320;canvas.height=180;const context=canvas.getContext('2d');
    const stream=canvas.captureStream(10),recorder=new MediaRecorder(stream,{mimeType:'video/webm'}),chunks=[];
    recorder.ondataavailable=e=>chunks.push(e.data);const done=new Promise(resolve=>recorder.onstop=resolve);recorder.start();
    const timer=setInterval(()=>{context.fillStyle='#202636';context.fillRect(0,0,320,180);context.fillStyle='white';context.font='16px sans-serif';context.fillText('ISOLATED MEDIA BENCHMARK',18,80)},100);
    await new Promise(resolve=>setTimeout(resolve,800));clearInterval(timer);recorder.stop();await done;stream.getTracks().forEach(track=>track.stop());
    return new Promise(resolve=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result.split(',')[1]);reader.readAsDataURL(new Blob(chunks,{type:'video/webm'}))})
  })()`)
  for (const count of [100, 200, 400]) {
    const project = await call('POST', '/api/projects', { name: `混合媒体性能 ${count}`, engine: 'web', dimension: '3d' })
    const asset = await call('POST', `/api/projects/${project.id}/uploads`, { name: 'isolated-benchmark.webm', data: video })
    await call('POST', '/api/acceptance/canvas-media-benchmark', { pid: project.id, count, video_asset_id: asset.id })
    await evaluate(`localStorage.setItem('ruojing.canvasProject',${JSON.stringify(project.id)})`)
    const start = performance.now()
    await send('Page.reload', {})
    await waitFor(`!!document.querySelector('[data-node=media0]') && document.querySelector('.cv-project select')?.value === ${JSON.stringify(project.id)}`, 'mixed canvas ready', 30000)
    await waitFor(`document.querySelector('.cv-image-preview img')?.naturalWidth > 0 && document.querySelector('.cv-video video')?.readyState >= 2`, 'media ready', 20000)
    const loadMs = performance.now() - start
    await sleep(800)
    const result = await evaluate(`(async () => {
      const settle=()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
      const stats=values=>{values.sort((a,b)=>a-b);return {p50Ms:values[Math.floor(values.length*.5)],p95Ms:values[Math.floor(values.length*.95)]}};
      const head=document.querySelector('[data-node=media0] .cv-node-head'),rect=head.getBoundingClientRect(),x=rect.x+80,y=rect.y+16;
      head.dispatchEvent(new PointerEvent('pointerdown',{bubbles:true,button:0,clientX:x,clientY:y,pointerId:1}));
      const frames=[];let last=performance.now();
      for(let i=0;i<75;i++){await new Promise(requestAnimationFrame);const now=performance.now();if(i>=15)frames.push(now-last);last=now;window.dispatchEvent(new PointerEvent('pointermove',{clientX:x+i*2,clientY:y+i*.2,pointerId:1}))}
      window.dispatchEvent(new PointerEvent('pointerup',{clientX:x+148,clientY:y+14.8,pointerId:1}));await settle();
      const stage=document.querySelector('.cv-stage'),bounds=stage.getBoundingClientRect(),zoom=[];
      for(let i=0;i<30;i++){const start=performance.now();stage.dispatchEvent(new WheelEvent('wheel',{bubbles:true,cancelable:true,deltaY:i%2?12:-12,clientX:bounds.x+bounds.width/2,clientY:bounds.y+bounds.height/2}));await settle();if(i>=5)zoom.push(performance.now()-start)}
      const textarea=document.querySelector('[data-node=media0] .cv-generation-prompt textarea'),typing=[];
      for(let i=0;i<12;i++){const start=performance.now();Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,'value').set.call(textarea,'Isolated benchmark input '+i);textarea.dispatchEvent(new Event('input',{bubbles:true}));await settle();typing.push(performance.now()-start)}
      return {rendered:document.querySelectorAll('[data-node]').length,renderedVideos:document.querySelectorAll('.cv-video video').length,drag:stats(frames),zoom:stats(zoom),typing:stats(typing)}
    })()`)
    await waitFor(`document.querySelector('.cv-save')?.textContent === '已保存'`, 'benchmark edits saved')
    const saved = await call('GET', `/api/projects/${project.id}/canvas`)
    assert.equal(saved.doc.nodes[0].data.prompt, 'Isolated benchmark input 11')
    assert.notEqual(saved.doc.nodes[0].x, 0)
    await evaluate('performance.clearResourceTimings()')
    for (let index = 0; index < 3; index++) { await evaluate(`document.dispatchEvent(new Event('visibilitychange'))`); await sleep(900) }
    const polls = await evaluate(`performance.getEntriesByType('resource').filter(entry=>entry.name.includes('/canvas/generations')).map(entry=>({bytes:entry.encodedBodySize,durationMs:entry.duration}))`)
    assert.ok(polls.length >= 2)
    samples.push({ count, loadMs, ...result, unchangedPolls: polls })
    console.log(JSON.stringify(samples.at(-1)))
    if (count === 400) await browser.screenshot(path.join(output, 'mixed-media-400.png'))
  }
  assert.deepEqual(browser.errors, []); assert.deepEqual(browser.consoleErrors, [])
  const report = { label, fixture: 'isolated synthetic text/image/video/model/rule mix; no provider calls', viewport: '1440x1000', zoom: .65,
    measurement: 'drag measures frame intervals; zoom/typing include two animation frames; polls use Resource Timing encodedBodySize', samples, pageErrors: browser.errors, consoleErrors: browser.consoleErrors }
  await writeFile(path.join(output, 'results.json'), JSON.stringify(report, null, 2)); console.log(output)
} catch (error) {
  await browser?.screenshot(path.join(output, 'failure.png')).catch(() => {})
  if (browser) await writeFile(path.join(output, 'failure-dom.txt'), await browser.evaluate('document.body.innerText').catch(() => ''))
  throw error
} finally { await browser?.close(); child.kill(); await writeFile(path.join(output, 'server.log'), log) }
