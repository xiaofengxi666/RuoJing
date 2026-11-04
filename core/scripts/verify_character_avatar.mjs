// Real browser + production workflow APIs; explicitly synthetic Blender fixture, no remote generation.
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
const fixtureDir = path.resolve(process.argv[2] || path.join(root, '.validation/character-avatar-real-textured'))
const output = path.join(root, '.validation', 'character-avatar-browser-'+Date.now())
await mkdir(output, { recursive: true })
await cp(path.join(root, 'web/dist'), path.join(output, 'web'), { recursive: true })
await build({ entryPoints: [path.join(root, 'web/tests/avatar-runtime.ts')], bundle: true, format: 'esm',
  outfile: path.join(output, 'web/avatar-runtime.js') })
const port = await new Promise(resolve => { const server = createServer(); server.listen(0, '127.0.0.1', () => { const port = server.address().port; server.close(() => resolve(port)) }) })
const base = `http://127.0.0.1:${port}`, token = 'isolated-avatar-browser-fixture-0123456789'
const env = { ...process.env, RUOJING_HOME: path.join(output, 'data'), RUOJING_AUTH_TOKEN: token,
  RUOJING_CREATOR_ORIGINS: base, RUOJING_WEB_DIST: path.join(output, 'web'), PYTHONIOENCODING: 'utf-8' }
delete env.RUOJING_CREATOR_HOSTS; delete env.RUOJING_ORDERS_DIR
const child = spawn(process.env.RUOJING_PYTHON || 'D:/dev/Python3.12.8/python.exe', ['-B', 'scripts/serve_character_avatar_acceptance.py',
  '--port', String(port), '--fixture', fixtureDir, '--blender', process.env.RUOJING_BLENDER || 'D:/Blender5/blender.exe'],
  { cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
let browser, log = ''
child.stdout.on('data', data => { log += data }); child.stderr.on('data', data => { log += data })
const checks = [], mark = value => { checks.push(value); console.log('PASS: '+value) }
const call = async (method, endpoint, body) => {
  const response = await fetch(base+endpoint, { method, headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' }, body: body && JSON.stringify(body) })
  assert.ok(response.ok, endpoint+': '+await response.clone().text())
  return response.json()
}
const hash = bytes => createHash('sha256').update(bytes).digest('hex')
const original = hash(await readFile(path.join(fixtureDir, 'synthetic-avatar.blend')))
try {
  for (let i = 0; i < 100; i++) { try { if ((await fetch(base+'/api/health')).ok) break } catch {} if (child.exitCode !== null) throw Error(log); await sleep(100) }
  const project = await call('POST', '/api/projects', { name: 'VRM 工作台 · 隔离测试', engine: 'web', dimension: '3d' })
  const fixture = await call('POST', `/api/acceptance/avatar/${project.id}`)
  const canvas = await call('PUT', `/api/projects/${project.id}/canvas`, { doc: { version: 1, nodes: [{ id: 'character', type: 'model3d', name: 'VRM 测试角色', x: 100, y: 100, data: { prompt: '明确标注的合成测试角色', reference_asset_id: fixture.reference_asset_id } }], edges: [] } })
  const endpoint = `/api/projects/${project.id}/canvas/character/character-workflow`
  const workflow = () => call('GET', endpoint)
  const change = async (action, stage, fields = {}) => {
    const state = (await workflow()).workflow
    return call('POST', endpoint+'/'+action, { request_id: crypto.randomUUID(), expected_revision: state.revision, version_id: state.active_version_id, stage, ...fields })
  }
  await call('POST', endpoint, { request_id: 'create', expected_canvas_revision: canvas.revision, reference_asset_id: fixture.reference_asset_id, brief: 'Synthetic fixture; verify functionality only', candidate_count: 1, height_m: 1.7 })
  const specs = (await workflow()).stages
  for (const spec of specs.filter(spec => spec.id !== 'avatar')) {
    await change('external', spec.id, { result: fixture.results[spec.id] })
    const attempt = (await workflow()).workflow.versions[0].stages.find(stage => stage.id === spec.id).attempts.at(-1)
    if (spec.id === 'animation') await change('validate', spec.id, { attempt_id: attempt.id })
    await change('approve', spec.id, { attempt_id: attempt.id, checks: spec.checks,
      selections: spec.id === 'candidates' ? Object.fromEntries(fixture.results.candidates.outputs.map(output => [output.slot, output.asset_id])) : {} })
  }
  const originalVersion = (await workflow()).workflow.versions[0]
  assert.ok(originalVersion.final_asset_id)
  mark('Six-stage GLB delivery passed real Blender inspection before VRM upgrade')
  browser = await openBrowser({ executable: process.env.RUOJING_BROWSER || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    profile: path.join(output, 'browser'), width: 1600, height: 1050 })
  const { evaluate, waitFor, send, click, screenshot } = browser
  const clickText = (selector, text) => evaluate(`(() => {const el=[...document.querySelectorAll(${JSON.stringify(selector)})].find(e=>e.textContent.includes(${JSON.stringify(text)})); if(!el || el.disabled) throw Error('Missing or disabled: '+${JSON.stringify(text)}); el.click()})()`)
  const field = (selector, value, tag = 'input') => evaluate(`(() => {const el=document.querySelector(${JSON.stringify(selector)}); Object.getOwnPropertyDescriptor(${tag === 'select' ? 'HTMLSelectElement' : 'HTMLInputElement'}.prototype,'value').set.call(el,${JSON.stringify(value)}); el.dispatchEvent(new Event(${JSON.stringify(tag === 'select' ? 'change' : 'input')},{bubbles:true}))})()`)
  await send('Page.addScriptToEvaluateOnNewDocument', { source: `sessionStorage.setItem('ruojing.session:'+location.origin,${JSON.stringify(token)});localStorage.setItem('ruojing.view','canvas')` })
  await send('Page.navigate', { url: base })
  await waitFor(`!!document.querySelector('.cv-open-workbench')`, 'canvas node')
  await click('.cv-open-workbench')
  await waitFor(`document.querySelectorAll('.mw-mode-tabs button').length === 2`, 'workbench')
  await clickText('.mw-mode-tabs button', '角色工作流')
  await waitFor(`!!document.querySelector('.cw-avatar-settings')`, 'upgrade form')
  await field('input[aria-label="VRM 模型名称"]', 'Synthetic clothed humanoid — test fixture')
  await field('input[aria-label="VRM 作者"]', 'RuoJing isolated test')
  await click('.cw-avatar-settings button[type=submit]')
  await waitFor(`document.querySelectorAll('.cw-stages button').length === 7`, 'optional seventh stage')
  let versions = (await workflow()).workflow.versions
  assert.equal(versions.length, 2); assert.equal(versions[0].final_asset_id, originalVersion.final_asset_id)
  assert.equal(versions[1].final_asset_id, undefined)
  assert.deepEqual(versions[1].stages.slice(0, 6), versions[0].stages)
  mark('UI saves author/use conditions and preserves the completed GLB as a separate version')
  await change('external', 'avatar', { result: fixture.results.avatar })
  await waitFor(`!!document.querySelector('.model-viewer-avatar-controls') && !!document.querySelector('.cw-validation')`, 'real VRM viewer and delivery checks', 20000)
  await waitFor(`!document.querySelector('.model-viewer-overlay.error')`, 'no model loading error')
  const response = await workflow()
  const avatarAsset = response.assets.find(asset => asset.id === fixture.results.avatar.outputs[0].asset_id)
  const runtime = await evaluate(`import('/avatar-runtime.js').then(module => module.verifyAvatar(${JSON.stringify(avatarAsset.url)},${JSON.stringify(token)}))`)
  mark('Real three-vrm decoded the embedded texture, applied blink/aa, played walk and distinguished physics ON/OFF')
  await click('.model-viewer-avatar-controls summary')
  await field('select[aria-label="VRM 表情"]', 'blink', 'select')
  await clickText('.model-viewer-avatar-controls button', '物理开启')
  assert.equal(await evaluate(`document.querySelector('.model-viewer-avatar-controls button').getAttribute('aria-pressed')`), 'false')
  await clickText('.model-viewer-avatar-controls button', '物理关闭')
  await clickText('.model-viewer-avatar-controls button', '轻推模型')
  await click('.model-viewer-avatar-controls summary')
  await field('select[aria-label="效果对比基准"]', originalVersion.final_asset_id, 'select')
  await waitFor(`document.querySelectorAll('.cw-preview-panes .model-viewer-animation').length === 2 && !!document.querySelector('.cw-linked-views')`, 'GLB/VRM comparison')
  await field('.cw-preview-pane:first-child select[aria-label="模型动画"]', '1', 'select')
  await field('.cw-preview-pane:first-child select[aria-label="动画播放速度"]', '0.25', 'select')
  await waitFor(`document.querySelectorAll('select[aria-label="动画播放速度"]')[1]?.value === '0.25'`, 'synchronized speed')
  assert.deepEqual(await evaluate(`[...document.querySelectorAll('select[aria-label="模型动画"]')].map(e=>e.selectedOptions[0].textContent)`), ['walk', 'walk'])
  await click('.cw-preview-pane:first-child input[aria-label="显示模型骨架"]')
  assert.equal(await evaluate(`document.querySelectorAll('input[aria-label="显示模型骨架"]')[1].checked`), true)
  await screenshot(path.join(output, '01-vrm-comparison.png'))
  mark('GLB and VRM share clip, slow-playback and skeleton controls in the same comparison view')
  await field('select[aria-label="效果对比基准"]', '', 'select')
  await evaluate(`[...document.querySelectorAll('.cw-checks input')].filter(el=>!el.checked).forEach(el=>el.click())`)
  assert.equal(await evaluate(`document.querySelector('.cw-checks button').disabled`), true)
  await click('.cw-validation button')
  await waitFor(`document.querySelector('.cw-validation h3 span')?.textContent === '已通过'`, 'real final Blender validation', 20000)
  await click('.cw-checks button')
  await waitFor(`!!document.querySelector('.cw-apply')`, 'VRM final approval')
  versions = (await workflow()).workflow.versions
  assert.equal(versions[1].stages[6].approval.validation.status, 'passed')
  const finalAsset = (await workflow()).assets.find(asset => asset.id === versions[1].final_asset_id)
  assert.ok(finalAsset.url.endsWith('.vrm'))
  await click('.cw-apply')
  await waitFor(`document.querySelector('.cw-alert')?.textContent.includes('最终模型已保存到画布')`, 'VRM applied to canvas')
  assert.equal((await call('GET', `/api/projects/${project.id}/canvas`)).doc.nodes[0].data.asset_id, finalAsset.id)
  await screenshot(path.join(output, '02-vrm-delivery.png'))
  mark('Final approval requires actual validation; the frozen VRM is explicitly applied to the canvas')
  await send('Emulation.setDeviceMetricsOverride', { width: 600, height: 900, deviceScaleFactor: 1, mobile: false })
  await sleep(400)
  assert.ok(await evaluate(`document.querySelector('.character-workflow').scrollWidth <= document.querySelector('.model-workbench-modal').clientWidth`))
  await evaluate(`document.querySelector('.cw-preview').scrollIntoView({block:'start'})`)
  await screenshot(path.join(output, '03-vrm-narrow.png'))
  await send('Emulation.setDeviceMetricsOverride', { width: 1600, height: 1050, deviceScaleFactor: 1, mobile: false })
  await clickText('.cw-panel-tabs button', '版本')
  await clickText('.cw-version-card:not([data-current=true]) button', '恢复为当前版本')
  await waitFor(`document.querySelectorAll('.cw-stages button').length === 6`, 'restore original GLB version')
  const restored = (await workflow()).workflow
  assert.equal(restored.active_version_id, originalVersion.id); assert.equal(restored.versions.length, 2)
  assert.equal(restored.versions[1].final_asset_id, finalAsset.id)
  assert.equal(hash(await readFile(path.join(fixtureDir, 'synthetic-avatar.blend'))), original)
  assert.deepEqual(browser.errors, []); assert.deepEqual(browser.consoleErrors, [])
  mark('Narrow layout fits; rollback retains both final models and the original Blender source')
  const report = { checks, runtime, syntheticFixture: true, realBlender: true, paidProviderCalls: 0, sourcePreserved: true, output }
  await writeFile(path.join(output, 'report.json'), JSON.stringify(report, null, 2))
  console.log(JSON.stringify(report, null, 2))
} catch (error) {
  if (browser) { await browser.screenshot(path.join(output, 'failure.png')).catch(() => {}); await writeFile(path.join(output, 'failure-dom.txt'), await browser.evaluate('document.body.innerText').catch(() => '')) }
  console.error('Acceptance artifacts:', output)
  throw error
} finally { if (browser) await browser.close(); child.kill(); await writeFile(path.join(output, 'server.log'), log) }
