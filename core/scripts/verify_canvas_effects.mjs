// Real browser and production APIs; effects render locally with isolated project storage.
// Run after `npm --prefix web run build`: node core/scripts/verify_canvas_effects.mjs [Chromium path] [--creation]
// --creation adds manual editing and scripted AI acceptance through the real production API, without paid calls.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { cp, mkdir, readFile, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const creation = process.argv.includes('--creation')
const output = path.join(root, '.validation', 'canvas-effects-' + Date.now())
await mkdir(output, { recursive: true })
const webDist = path.join(output, 'web'), downloads = path.join(output, 'downloads')
await cp(path.join(root, 'web/dist'), webDist, { recursive: true })
await mkdir(downloads)
const port = await new Promise(resolve => {
  const server = createServer()
  server.listen(0, '127.0.0.1', () => { const value = server.address().port; server.close(() => resolve(value)) })
})
const base = `http://127.0.0.1:${port}`, token = 'local-canvas-effects-validation-only'
const env = { ...process.env, RUOJING_HOME: path.join(output, 'data'), RUOJING_AUTH_TOKEN: token,
  RUOJING_CREATOR_ORIGINS: base, RUOJING_WEB_DIST: webDist, PYTHONUTF8: '1',
  RUOJING_EFFECT_FIXTURE_LOG: path.join(output, 'scripted-ai-calls.json') }
delete env.RUOJING_CREATOR_HOSTS
const serverArgs = creation ? ['-B', 'scripts/serve_canvas_effects_acceptance.py', '--port', String(port)]
  : ['-B', '-m', 'uvicorn', 'ruojing.app:app', '--host', '127.0.0.1', '--port', String(port), '--log-level', 'warning']
const child = spawn(process.env.RUOJING_PYTHON || path.join(root, '.venv/Scripts/python.exe'), serverArgs,
  { cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
let log = '', browser
child.stdout.on('data', chunk => { log += chunk.toString() }); child.stderr.on('data', chunk => { log += chunk.toString() })
const checks = []
const mark = text => { checks.push(text); console.log('PASS: ' + text) }
async function call(endpoint, method = 'GET', body) {
  const response = await fetch(base + endpoint, { method, headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' }, body: body && JSON.stringify(body) })
  assert.ok(response.ok, `${method} ${endpoint}: ${await response.clone().text()}`)
  return response.json()
}
async function waitDoc(pid, predicate) {
  for (let i = 0; i < 100; i++) {
    const doc = (await call(`/api/projects/${pid}/canvas`)).doc
    if (doc && predicate(doc)) return doc
    await sleep(100)
  }
  throw Error('Canvas autosave did not persist the expected effect state')
}
async function downloaded(name) {
  for (let i = 0; i < 100; i++) { try { return await readFile(path.join(downloads, name)) } catch {} await sleep(100) }
  throw Error('Missing download: ' + name)
}
try {
  for (let i = 0; i < 100; i++) {
    try { if ((await fetch(base + '/api/health')).ok) break } catch {}
    if (child.exitCode !== null) throw Error(log)
    await sleep(100)
  }
  const project = await call('/api/projects', 'POST', { name: '画布特效验收', engine: 'web', dimension: '2d' })
  browser = await openBrowser({ executable: process.argv.slice(2).find(arg => !arg.startsWith('--')) || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    profile: path.join(output, 'browser'), width: 1440, height: 1000 })
  const { send, evaluate, waitFor, screenshot } = browser
  // Let transformed canvas hit-testing catch up after scrolling before dispatching native input.
  const click = async selector => {
    await evaluate(`new Promise(resolve => { document.querySelector(${JSON.stringify(selector)}).scrollIntoView({block:'center'}); requestAnimationFrame(() => requestAnimationFrame(resolve)); })`)
    await browser.click(selector)
  }
  await send('Browser.setDownloadBehavior', { behavior: 'allow', downloadPath: downloads })
  await send('Page.addScriptToEvaluateOnNewDocument', { source: `sessionStorage.setItem('ruojing.session:'+location.origin,${JSON.stringify(token)});localStorage.setItem('ruojing.view','canvas');localStorage.setItem('ruojing.canvasProject',${JSON.stringify(project.id)})` })
  await send('Page.navigate', { url: base })
  await waitFor("!!document.querySelector('.cv-creation-empty')", 'empty canvas')
  assert.equal(await evaluate("document.querySelectorAll('.cv-start-nodes button').length"), 5)
  await click('button[aria-label="添加特效节点"]')
  await waitFor("!!document.querySelector('.cv-effect-open') && !!document.querySelector('.cv-effect-preview canvas')", 'effect node and local preview')
  assert.equal((await waitDoc(project.id, doc => doc.nodes.length === 1)).nodes[0].type, 'effect')
  await screenshot(path.join(output, '01-effect-node.png'))
  await click('.cv-effect-open')
  await waitFor("!!document.querySelector('.effect-workbench-modal .efw-preview canvas')", 'effect workbench')
  const select = async (label, value) => evaluate(`(() => { const el = document.querySelector(${JSON.stringify(`select[aria-label="${label}"]`)}); if(!el) throw Error('Missing select'); el.value=${JSON.stringify(value)}; el.dispatchEvent(new Event('change',{bubbles:true})); })()`)
  await select('工作台特效配色', 'frost')
  await select('工作台特效速度', '1.5')
  await click('[aria-label="工作台特效水平镜像"]')
  await click('.efw-save')
  await waitFor("document.querySelector('.efw-save')?.textContent.includes('已保存到节点')", 'pixel atlas saved', 30000)
  const first = (await waitDoc(project.id, doc => !!doc.nodes[0].data.asset_id)).nodes[0]
  let assets = await call(`/api/projects/${project.id}/assets`)
  assert.equal(assets.length, 1)
  assert.equal(assets[0].id, first.data.asset_id)
  assert.deepEqual(assets[0].meta.pixel_effect.options, { palette: 'frost', speed: 1.5, mirror: true, seed: 4 })
  assert.deepEqual(first.data.rendered, { effect_id: first.data.effect_id, options: first.data.options })
  mark('Canvas creates a local effect node and saves an actual pixel atlas with matching rendering parameters')

  await select('工作台预览背景', 'checker')
  await click('[aria-label="工作台特效使用说明"]')
  await send('Input.insertText', { text: '攻击命中时在敌人身上播放' })
  assert.equal(await evaluate("document.querySelector('.efw-save').disabled"), true)
  await select('工作台特效配色', 'gold')
  await waitFor("!document.querySelector('.efw-save').disabled", 'changed palette expires atlas')
  await waitDoc(project.id, doc => doc.nodes[0].data.options.palette === 'gold')
  await select('恢复项目特效资产', first.data.asset_id)
  await waitFor("document.querySelector('select[aria-label=\"工作台特效配色\"]').value==='frost' && document.querySelector('.efw-save').disabled", 'restore saved parameters')
  assert.equal(await evaluate("document.querySelector('[aria-label=\"工作台特效使用说明\"]').value"), '攻击命中时在敌人身上播放')
  mark('Render edits expire saved results; preview and usage edits preserve them; project assets restore the exact recipe')

  await click('.efw-families button:nth-child(2)')
  await click('[aria-label="选择星芒绽放"]')
  await click('.efw-save')
  await waitFor("document.querySelector('.efw-save')?.textContent.includes('已保存到节点')", '2D atlas saved', 30000)
  assets = await call(`/api/projects/${project.id}/assets`)
  assert.equal(assets.length, 2)
  assert.ok(assets.some(asset => asset.source === 'effect_2d' && asset.meta.pixel_effect.effect_id === 'ruojing/star-bloom'))
  await screenshot(path.join(output, '02-workbench-2d.png'))
  mark('Smooth 2D effects render and save through the same workbench with correct asset metadata')

  await click('.efw-families button:nth-child(3)')
  await click('[aria-label="选择能量弹"]')
  await sleep(500)
  const webgl = await evaluate("!document.querySelector('.efw-preview-error')")
  if (webgl) {
    await click('.efw-save')
    await waitFor("document.querySelector('.efw-save')?.textContent.includes('已保存到节点')", '3D atlas saved', 45000)
    assets = await call(`/api/projects/${project.id}/assets`)
    assert.ok(assets.some(asset => asset.source === 'effect_3d' && asset.meta.pixel_effect.effect_id === 'ruojing/energy-bolt' && asset.meta.pixel_effect.dimension === '3d'))
    mark('3D effects render with WebGL and save a transparent baked atlas')
  } else {
    assert.equal(await evaluate("document.querySelector('.efw-save').disabled"), true)
    await click('.efw-families button:nth-child(2)')
    await click('[aria-label="选择星芒绽放"]')
    mark('Unavailable WebGL shows an actionable message and disables 3D export; 2D editing remains usable')
  }
  await evaluate("document.querySelector('.efw-library').scrollTop=0;document.querySelector('.efw-properties').scrollTop=0")
  await screenshot(path.join(output, '03-workbench-desktop.png'))
  const name = await evaluate("document.querySelector('.efw-stage h2').textContent")
  await click('.efw-downloads button:nth-child(2)')
  const png = await downloaded(`${name}.png`)
  assert.equal(png.subarray(1, 4).toString(), 'PNG')
  await click('.efw-downloads button:nth-child(3)')
  const meta = JSON.parse((await downloaded(`${name}.json`)).toString())
  assert.equal(meta.format, 'pixelfx-spritesheet')
  assert.equal(meta.image, `${name}.png`)
  assert.equal(png.readUInt32BE(16), meta.columns * meta.frame_width)
  assert.equal(png.readUInt32BE(20), Math.ceil(meta.frames / meta.columns) * meta.frame_height)
  await click('.efw-downloads button:nth-child(1)')
  assert.equal((await downloaded(`${name}_预览.png`)).readUInt32BE(16), meta.frame_width)
  mark('Downloaded transparent atlas, current frame and animation JSON contain matching frame dimensions')

  const final = await waitDoc(project.id, doc => doc.nodes[0].data.rendered?.effect_id === meta.effect_id && doc.nodes[0].data.workbench.background === 'checker')
  await click('.efw-back')
  await waitFor("!document.querySelector('.effect-workbench-modal')", 'return to canvas')
  await evaluate('window.__beforeEffectReload=true')
  await browser.reload()
  await waitFor("!window.__beforeEffectReload && !!document.querySelector('.cv-effect-open')", 'reload preserves effect node')
  await click('.cv-effect-open')
  await waitFor("document.querySelector('.efw-save')?.textContent.includes('已保存到节点')", 'reload preserves saved atlas')
  assert.equal(await evaluate("document.querySelector('select[aria-label=\"工作台预览背景\"]').value"), 'checker')
  assert.equal(await evaluate("document.querySelector('[aria-label=\"工作台特效使用说明\"]').value"), '攻击命中时在敌人身上播放')
  const compiled = await call(`/api/projects/${project.id}/canvas/compile`, 'POST')
  assert.ok(compiled.tasks[0].instructions.includes(final.nodes[0].data.asset_id))
  mark('Refresh restores the node, parameters and asset; game integration instructions include the saved atlas')

  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await evaluate("document.querySelector('.efw-stage').scrollIntoView({block:'start'})")
  await sleep(200)
  assert.equal(await evaluate("document.documentElement.scrollWidth <= innerWidth + 1 && document.querySelector('.efw-layout').scrollWidth <= document.querySelector('.efw-layout').clientWidth + 1"), true)
  await screenshot(path.join(output, '04-workbench-mobile.png'))
  await evaluate("document.querySelector('.efw-properties').scrollIntoView({block:'start'})")
  await screenshot(path.join(output, '05-workbench-mobile-properties.png'))
  assert.deepEqual(await call(`/api/projects/${project.id}/canvas/generations`), [])
  assert.deepEqual(await call(`/api/projects/${project.id}/runs`), [])
  assert.deepEqual(browser.errors, [])
  assert.deepEqual(browser.consoleErrors, [])
  mark('Mobile preview and properties fit the viewport; the entire workflow invokes no generation jobs or agents')
  if (creation) {
    const fill = async (selector, value) => {
      await evaluate(`(() => { const el = document.querySelector(${JSON.stringify(selector)}); el.scrollIntoView({block:'center'}); el.focus(); el.select(); })()`)
      await send('Input.insertText', { text: value })
    }
    const number = async (label, value) => evaluate(`(() => { const el = document.querySelector(${JSON.stringify(`input[aria-label="${label}"]`)}); Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(el,${JSON.stringify(String(value))}); el.dispatchEvent(new Event('input',{bubbles:true})); })()`)
    const seek = async value => { await number('特效时间线播放位置', value); await sleep(100) }
    const pixelHash = () => evaluate(`(() => { const c=document.querySelector('.efw-preview canvas'); const a=c.getContext('2d').getImageData(0,0,c.width,c.height).data;let hash=0,visible=0; for(let i=0;i<a.length;i++){hash=(Math.imul(hash,31)+a[i])|0;if(i%4===3&&a[i]>0)visible++;}return {hash,visible}; })()`)
    const settle = () => evaluate("Promise.allSettled([...document.querySelectorAll('.effect-workbench-modal,.full-window-backdrop')].flatMap(el=>el.getAnimations()).map(animation=>animation.finished))")
    await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false })
    await click('.efw-modes button:nth-child(3)')
    await click('.efw-project-actions button:first-child')
    await waitFor("!!document.querySelector('.efw-timeline') && document.querySelectorAll('.efw-layer').length === 2", 'new editable project')
    await fill('[aria-label="自制特效名称"]', '手工星环')
    await number('图层粒子数量', 55)
    await click('[aria-label="添加弧光图层"]')
    await number('图层开始时间（秒）', .35)
    await number('图层持续时间（秒）', .7)
    const arc = await evaluate("document.querySelector('.efw-time-bar[aria-label=\"弧光开始时间\"]').getBoundingClientRect().toJSON()")
    await send('Input.dispatchMouseEvent', { type: 'mousePressed', x: arc.x + 3, y: arc.y + 5, button: 'left', clickCount: 1 })
    await send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: arc.x + 35, y: arc.y + 5, button: 'left', buttons: 1 })
    await send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: arc.x + 35, y: arc.y + 5, button: 'left', clickCount: 1 })
    const manual = (await waitDoc(project.id, doc => doc.nodes[0].data.composition?.layers[2]?.start > .35 && doc.nodes[0].data.composition.layers[0].count === 55)).nodes[0].data.composition
    assert.equal(manual.name, '手工星环')
    assert.equal(manual.layers[2].duration, .7)
    await seek(.7); const sample = await pixelHash(); assert.ok(sample.visible > 30)
    await seek(1.2); await seek(.7); assert.deepEqual(await pixelHash(), sample)
    await screenshot(path.join(output, '06-manual-editor.png'))
    await click('.efw-save')
    await waitFor("document.querySelector('.efw-save')?.textContent.includes('已保存到节点')", 'manual atlas saved', 30000)
    const manualNode = (await waitDoc(project.id, doc => doc.nodes[0].data.rendered?.composition?.name === '手工星环')).nodes[0]
    const manualAsset = (await call(`/api/projects/${project.id}/assets`)).find(asset => asset.id === manualNode.data.asset_id)
    assert.equal(manualAsset.source, 'effect_custom')
    assert.deepEqual(manualAsset.meta.pixel_effect.composition, manual)
    await click('.efw-downloads button:nth-child(4)')
    const exportedProject = JSON.parse((await downloaded('手工星环.effect.json')).toString())
    assert.deepEqual(exportedProject, manual)
    await click('[aria-label="导出 Godot 2D 场景"]')
    const native = (await downloaded('手工星环.tscn')).toString()
    assert.match(native, /type="GPUParticles2D"/)
    assert.match(native, /amount = 55/)
    assert.match(native, /kind = "arc"/)
    mark('Manual editing creates actual layers, authored particle motion and draggable timelines; seeking is deterministic and baking retains the exact project')

    await select('自制特效画风', 'pixel')
    await waitFor("document.querySelector('.efw-preview canvas')?.width === 64 && !document.querySelector('.efw-preview canvas').classList.contains('smooth')", 'custom pixel renderer')
    await click('.efw-save')
    await waitFor("document.querySelector('.efw-save')?.textContent.includes('已保存到节点')", 'custom pixel atlas', 30000)
    if (webgl) {
      await select('自制特效画风', '3d')
      await seek(.7); assert.ok((await pixelHash()).visible > 20)
      await click('.efw-save')
      await waitFor("document.querySelector('.efw-save')?.textContent.includes('已保存到节点')", 'custom 3D atlas', 45000)
      await waitDoc(project.id, doc => doc.nodes[0].data.rendered?.composition?.dimension === '3d')
      await screenshot(path.join(output, '07-custom-3d.png'))
    }
    await select('恢复项目特效资产', manualAsset.id)
    await waitFor("document.querySelector('select[aria-label=\"自制特效画风\"]')?.value==='2d' && document.querySelector('.efw-save').disabled", 'restore full editable project')
    await click('.efw-layer-properties .efw-layer-actions button:last-child')
    assert.equal(await evaluate("document.querySelectorAll('.efw-layer').length"), 2)
    const fileInput = await send('DOM.getDocument')
    const { nodeId } = await send('DOM.querySelector', { nodeId: fileInput.root.nodeId, selector: '.efw-project-actions input[type=file]' })
    await send('DOM.setFileInputFiles', { nodeId, files: [path.join(downloads, '手工星环.effect.json')] })
    await waitFor("document.querySelectorAll('.efw-layer').length === 3", 'import editable project JSON')
    mark('Custom pixel and WebGL effects export real atlases; saved project assets and imported JSON restore editable layers')

    await select('工作台预览背景', 'dark')
    await click('.efw-modes button:nth-child(2)')
    await fill('[aria-label="工作台特效制作描述"]', 'FAIL_EFFECT_FIXTURE 制作错误草稿测试')
    await click('.efw-create-ai')
    await waitFor("!!document.querySelector('.efw-error') && !document.querySelector('.efw-create-ai').disabled", 'invalid AI draft is rejected')
    assert.equal((await call(`/api/projects/${project.id}/canvas`)).doc.nodes[0].data.composition.name, '手工星环')
    assert.equal(await evaluate("!!document.querySelector('.efw-ai-draft')"), false)
    await fill('[aria-label="工作台特效制作描述"]', '制作蓝焰蓄力、扩散星环和金色火花，2 秒内消散')
    await click('.efw-create-ai')
    await click('.efw-back')
    await waitFor("!!document.querySelector('.cv-effect-draft')", 'AI result survives closing the workbench', 15000)
    assert.equal((await waitDoc(project.id, doc => !!doc.nodes[0].data.ai_draft)).nodes[0].data.composition.name, '手工星环')
    await click('.cv-effect-draft')
    await waitFor("!!document.querySelector('.efw-ai-draft') && document.querySelector('.efw-stage h2').textContent==='AI 蓝焰星环'", 'draft preview without overwriting accepted project')
    assert.equal(await evaluate("document.querySelector('.efw-save').disabled"), true)
    await settle(); await seek(.7)
    await screenshot(path.join(output, '08-ai-draft.png'))
    await click('.efw-ai-draft button:first-of-type')
    await waitFor("document.querySelectorAll('.efw-layer').length===3 && document.querySelector('[aria-label=\"图层名称\"]')?.value==='蓝焰蓄力'", 'AI project becomes editable after adoption')
    await click('[aria-label="选择时间线图层金色火花"]')
    await number('图层粒子数量', 66)
    await click('.efw-save')
    await waitFor("document.querySelector('.efw-save')?.textContent.includes('已保存到节点')", 'edited AI project saved', 30000)
    const accepted = (await waitDoc(project.id, doc => doc.nodes[0].data.rendered?.composition?.layers[2].count === 66)).nodes[0]
    assert.equal(accepted.data.ai_draft, undefined)
    const prompts = JSON.parse(await readFile(path.join(output, 'scripted-ai-calls.json'), 'utf8'))
    assert.equal(prompts.length, 2); assert.ok(prompts[1].prompt.includes('手工星环')); assert.deepEqual(prompts[1].tools, [])
    mark('Scripted AI uses the real production drafting API; invalid output preserves the project and valid drafts can be previewed, adopted, edited and saved')

    await click('.efw-back')
    await evaluate('window.__beforeEffectReload=true'); await browser.reload()
    await waitFor("!window.__beforeEffectReload && !!document.querySelector('.cv-effect-open')", 'custom node survives refresh')
    await click('.cv-effect-open')
    await waitFor("document.querySelector('.efw-save')?.textContent.includes('已保存到节点') && document.querySelector('[aria-label=\"自制特效名称\"]')?.value==='AI 蓝焰星环'", 'custom project, saved atlas and editor survive refresh')
    assert.equal((await call(`/api/projects/${project.id}/canvas`)).doc.nodes[0].data.composition.layers[2].count, 66)
    const instructions = (await call(`/api/projects/${project.id}/canvas/compile`, 'POST')).tasks[0].instructions
    assert.ok(instructions.includes(accepted.data.asset_id) && instructions.includes('金色火花') && instructions.includes('66'))
    assert.ok(!instructions.includes('旧图集'))
    await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
    await settle(); await seek(.8)
    await evaluate("document.querySelector('.efw-stage').scrollIntoView({block:'start'})")
    assert.equal(await evaluate("document.documentElement.scrollWidth <= innerWidth + 1 && document.querySelector('.efw-layout').scrollWidth <= document.querySelector('.efw-layout').clientWidth + 1"), true)
    await screenshot(path.join(output, '09-creation-mobile.png'))
    await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false })
    await click('.efw-back')
    await fill('[aria-label="节点特效制作描述"]', '从节点直接制作蓝焰星环，保留当前效果直到采用')
    await click('.cv-effect-create button:first-child')
    await waitFor("!!document.querySelector('.efw-ai-draft')", 'AI production from the node entry', 15000)
    const fromNode = (await waitDoc(project.id, doc => doc.nodes[0].data.ai_draft?.prompt.startsWith('从节点直接制作'))).nodes[0]
    assert.equal(fromNode.data.composition.layers[2].count, 66)
    assert.equal(fromNode.data.asset_id, accepted.data.asset_id)
    assert.equal(JSON.parse(await readFile(path.join(output, 'scripted-ai-calls.json'), 'utf8')).length, 3)
    await click('.efw-ai-draft button:last-child')
    assert.deepEqual(await call(`/api/projects/${project.id}/canvas/generations`), [])
    assert.deepEqual(await call(`/api/projects/${project.id}/runs`), [])
    assert.deepEqual(browser.errors, []); assert.deepEqual(browser.consoleErrors, [])
    mark('The node AI entry works; finished projects survive refresh, compile into game instructions and fit mobile screens without browser errors')
    assets = await call(`/api/projects/${project.id}/assets`)
  }
  await writeFile(path.join(output, 'report.json'), JSON.stringify({ checks, webgl, ai: creation ? 'scripted fixture through production API; no real model call' : 'not invoked', assets: assets.length, errors: browser.errors }, null, 2))
  console.log('OK: ' + output)
} catch (error) {
  if (browser) {
    await browser.screenshot(path.join(output, 'failure.png')).catch(() => {})
    await writeFile(path.join(output, 'failure-state.txt'), await browser.evaluate('document.body.innerText').catch(() => ''))
    await writeFile(path.join(output, 'browser-errors.json'), JSON.stringify({ errors: browser.errors, consoleErrors: browser.consoleErrors }, null, 2))
  }
  await writeFile(path.join(output, 'server.log'), log)
  throw error
} finally {
  await browser?.close()
  child.kill()
}
