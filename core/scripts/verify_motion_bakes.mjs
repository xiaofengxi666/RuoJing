// Real browser + production APIs + real Blender. Every project is an isolated synthetic test.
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
const fixture = path.resolve(process.argv[2] || path.join(root, '.validation/vrma-real-full-v2'))
const baked = path.resolve(process.argv[3] || path.join(root, '.validation/motion-bakes-real-c'))
const output = path.join(root, '.validation', 'motion-bakes-browser-' + Date.now())
await mkdir(output, { recursive: true }); await cp(path.join(root, 'web/dist'), path.join(output, 'web'), { recursive: true })
await build({ entryPoints: [path.join(root, 'web/tests/motion-bake-runtime.ts')], bundle: true, format: 'esm', outfile: path.join(output, 'web/motion-bake-runtime.js') })
const port = await new Promise(resolve => { const server = createServer(); server.listen(0, '127.0.0.1', () => { const p = server.address().port; server.close(() => resolve(p)) }) })
const base = `http://127.0.0.1:${port}`, token = 'isolated-motion-bake-acceptance-0123456789'
const env = { ...process.env, RUOJING_HOME: path.join(output, 'data'), RUOJING_AUTH_TOKEN: token, RUOJING_CREATOR_ORIGINS: base, RUOJING_WEB_DIST: path.join(output, 'web'), PYTHONIOENCODING: 'utf-8' }
delete env.RUOJING_CREATOR_HOSTS; delete env.RUOJING_ORDERS_DIR
const child = spawn(process.env.RUOJING_PYTHON || 'D:/dev/Python3.12.8/python.exe', ['-B', 'scripts/serve_vrma_acceptance.py', '--port', String(port), '--fixture', fixture,
  '--bake-fixtures', baked, '--blender', process.env.RUOJING_BLENDER || 'D:/Blender5/blender.exe', '--node', process.execPath],
  { cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
let browser, log = ''
child.stdout.on('data', value => { log += value }); child.stderr.on('data', value => { log += value })
const checks = [], mark = text => { checks.push(text); console.log('PASS: ' + text) }
const call = async (method, route, body) => {
  const response = await fetch(base + route, { method, headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' }, body: body && JSON.stringify(body) })
  assert.ok(response.ok, route + ': ' + await response.clone().text()); return response.json()
}
const hash = value => createHash('sha256').update(value).digest('hex')
const originalHash = hash(await readFile(path.join(fixture, 'source.blend')))
try {
  for (let i = 0; i < 100; i++) { try { if ((await fetch(base + '/api/health')).ok) break } catch {} if (child.exitCode !== null) throw Error(log); await sleep(100) }
  const project = await call('POST', '/api/projects', { name: '动作保存与回退 · 隔离测试', engine: 'web', dimension: '3d' })
  const seeded = await call('POST', `/api/acceptance/vrma/${project.id}`)
  const runtimeFixtures = await call('POST', `/api/acceptance/motion-bakes/${project.id}`)
  await call('PUT', `/api/projects/${project.id}/canvas`, { doc: { version: 1, nodes: [{ id: 'character', type: 'model3d', name: '动作优化 · 隔离合成样本', x: 100, y: 100,
    data: { prompt: '仅用于验证动作保存功能的合成几何', asset_id: seeded.models.source.id, candidates: [seeded.models.source.id], reference_asset_id: seeded.reference_asset_id } }], edges: [] } })
  browser = await openBrowser({ executable: process.env.RUOJING_BROWSER || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe', profile: path.join(output, 'browser'), width: 1600, height: 1050 })
  const { evaluate, waitFor, click, send, screenshot } = browser
  const clickText = (selector, text) => evaluate(`(()=>{const e=[...document.querySelectorAll(${JSON.stringify(selector)})].find(e=>e.textContent.includes(${JSON.stringify(text)}));if(!e||e.disabled)throw Error('Missing enabled control '+${JSON.stringify(text)});e.click()})()`)
  const field = (selector, value, tag = 'input') => evaluate(`(()=>{const e=document.querySelector(${JSON.stringify(selector)});if(!e)throw Error('Missing field');Object.getOwnPropertyDescriptor(${tag === 'select' ? 'HTMLSelectElement' : 'HTMLInputElement'}.prototype,'value').set.call(e,${JSON.stringify(value)});e.dispatchEvent(new Event(${JSON.stringify(tag === 'select' ? 'change' : 'input')},{bubbles:true}))})()`)
  await send('Page.addScriptToEvaluateOnNewDocument', { source: `sessionStorage.setItem('ruojing.session:'+location.origin,${JSON.stringify(token)});localStorage.setItem('ruojing.view','canvas')` })
  await send('Page.navigate', { url: base })
  await waitFor(`!!document.querySelector('.cv-open-workbench')`, '3D canvas node')
  await click('.cv-open-workbench')
  await waitFor(`!!document.querySelector('.model-viewer-avatar-controls') && !!document.querySelector('.vrm-motion-library')`, 'VRM workbench', 20000)
  const runtime = await evaluate(`import('/motion-bake-runtime.js').then(m=>m.verifyMotionBakes(${JSON.stringify(runtimeFixtures.cases)},${JSON.stringify(token)}))`)
  mark('Browser playback of baked VRM, re-exported VRMA and live corrections matches offline bone, morph and gaze samples on all three fixtures')
  await click('.vrm-motion-library summary')
  await field('select[aria-label="VRMA 动作文件"]', seeded.models.expressions.id, 'select')
  await waitFor(`document.querySelector('.model-motion-status')?.textContent.includes('已匹配')`, 'motion bound')
  await field('input[aria-label="动作朝向"]', '20')
  await field('input[aria-label="烘焙动作名称"]', 'UI_saved_motion')
  await evaluate(`(()=>{const e=[...document.querySelectorAll('.vrm-motion-bake label')].find(e=>e.textContent.includes('同时导出 FBX')).querySelector('input');e.click()})()`)
  const canvasBefore = await call('GET', `/api/projects/${project.id}/canvas`)
  await clickText('.vrm-motion-bake > button', '保存独立动作工程')
  await waitFor(`document.querySelector('.vrm-motion-job[data-status=review]')?.textContent.includes('文件重开检查通过')`, 'independent Blender/GLB/FBX save', 45000)
  const independent = (await call('GET', `/api/projects/${project.id}/avatar-animations/bakes`)).jobs.find(job => job.action_name === 'UI_saved_motion')
  assert.ok(independent && independent.validation.status === 'passed')
  assert.equal(independent.assets.length, 4)
  assert.deepEqual(await call('GET', `/api/projects/${project.id}/canvas`), canvasBefore)
  await evaluate(`document.querySelector('.vrm-motion-bake').scrollIntoView({block:'center'})`)
  await screenshot(path.join(output, '01-independent-motion-save.png'))
  mark('Quick workbench saves new VRM/Blender/GLB/FBX assets with progress and downloads, and leaves the canvas selection unchanged')

  const endpoint = `/api/projects/${project.id}/canvas/character/character-workflow`
  await call('POST', endpoint, { request_id: 'motion-bake-workflow', expected_canvas_revision: canvasBefore.revision, reference_asset_id: seeded.reference_asset_id,
    brief: '明确标注的合成角色动作保存验收', candidate_count: 1, delivery: 'vrm', avatar_meta: { name: 'Synthetic VRMA source', authors: ['Isolated fixture'] } })
  const workflow = () => call('GET', endpoint)
  const change = async (action, stage, fields = {}) => { const state = (await workflow()).workflow; return call('POST', endpoint + '/' + action, { request_id: crypto.randomUUID(), expected_revision: state.revision, version_id: state.active_version_id, stage, ...fields }) }
  for (const spec of (await workflow()).stages) {
    await change('external', spec.id, { result: seeded.results[spec.id] })
    const attempt = (await workflow()).workflow.versions[0].stages.find(stage => stage.id === spec.id).attempts.at(-1)
    if (spec.id === 'avatar') await change('validate', spec.id, { attempt_id: attempt.id })
    await change('approve', spec.id, { attempt_id: attempt.id, checks: spec.checks, selections: spec.id === 'candidates' ? Object.fromEntries(seeded.results.candidates.outputs.map(o => [o.slot, o.asset_id])) : {} })
  }
  const original = (await workflow()).workflow.versions[0]
  await clickText('.mw-mode-tabs button', '角色工作流')
  await waitFor(`!!document.querySelector('.cw-library .vrm-motion-library') && !!document.querySelector('.cw-apply')`, 'confirmed original avatar', 20000)
  await click('.vrm-motion-library summary')
  await field('select[aria-label="VRMA 动作文件"]', seeded.models.expressions.id, 'select')
  await waitFor(`document.querySelector('.model-motion-status')?.textContent.includes('已匹配')`, 'workflow motion preview')
  await field('input[aria-label="烘焙动作名称"]', 'UI_character_bake')
  await clickText('.vrm-motion-bake > button', '保存为新的待验收版本')
  await waitFor(`document.querySelector('.cw-result')?.textContent.includes('已保存动作 UI_character_bake')`, 'new workflow result', 45000)
  let state = (await workflow()).workflow
  const branch = state.versions[1], saved = branch.stages.at(-1).attempts.at(-1)
  assert.deepEqual(state.versions[0], original)
  assert.deepEqual(branch.stages.slice(0, -1), original.stages.slice(0, -1))
  assert.equal(saved.validation.status, 'passed', JSON.stringify(saved.validation))
  assert.equal(branch.stages.at(-1).approval, null); assert.ok(!branch.final_asset_id)
  assert.deepEqual(await call('GET', `/api/projects/${project.id}/canvas`), canvasBefore)
  assert.ok(await evaluate(`document.querySelector('.cw-checks button').disabled`))
  await evaluate(`document.querySelector('.cw-result').scrollIntoView({block:'start'})`)
  await screenshot(path.join(output, '02-motion-version-review.png'))
  mark('Workflow save creates an independent avatar-stage branch, preserves the six earlier approvals and original final version, and requires a new human check')
  await evaluate(`document.querySelectorAll('.cw-checks input[type=checkbox]').forEach(e=>{if(!e.checked)e.click()})`)
  await waitFor(`!document.querySelector('.cw-checks button').disabled`, 'review checklist completed')
  await click('.cw-checks button')
  await waitFor(`!!document.querySelector('.cw-apply')`, 'confirmed new delivery')
  await click('.cw-apply')
  await waitFor(`document.querySelector('.cw-alert[role="status"]')?.textContent.includes('最终模型已保存到画布')`, 'explicit canvas application')
  state = (await workflow()).workflow
  assert.equal((await call('GET', `/api/projects/${project.id}/canvas`)).doc.nodes[0].data.asset_id, state.versions[1].final_asset_id)
  await change('restore', 'avatar', { version_id: original.id })
  state = (await workflow()).workflow
  assert.equal(state.active_version_id, original.id); assert.equal(state.versions[0].final_asset_id, original.final_asset_id)
  assert.ok(state.versions[1].final_asset_id)
  mark('Explicit review and apply publish the selected model; restoring the old version retains both finished deliveries')
  await send('Emulation.setDeviceMetricsOverride', { width: 600, height: 900, deviceScaleFactor: 1, mobile: false }); await sleep(300)
  await evaluate(`document.querySelector('.vrm-motion-library').open=true`)
  await field('select[aria-label="VRMA 动作文件"]', seeded.models.expressions.id, 'select')
  await waitFor(`!!document.querySelector('input[aria-label="烘焙动作名称"]')`, 'narrow motion save form')
  await evaluate(`document.querySelector('.vrm-motion-bake').scrollIntoView({block:'center'})`)
  assert.ok(await evaluate(`document.querySelector('.character-workflow').scrollWidth<=document.querySelector('.model-workbench-modal').clientWidth`))
  assert.ok(await evaluate(`[...document.querySelectorAll('.vrm-motion-bake input,.vrm-motion-bake select,.vrm-motion-bake button')].every(e=>{const r=e.getBoundingClientRect();return r.left>=0&&r.right<=innerWidth})`))
  await screenshot(path.join(output, '03-motion-save-narrow.png'))
  assert.equal(hash(await readFile(path.join(fixture, 'source.blend'))), originalHash)
  assert.deepEqual(browser.errors, []); assert.deepEqual(browser.consoleErrors, [])
  mark('Narrow workbench has no horizontal overflow; source bytes are unchanged and browser reports no unhandled errors')
  const report = { checks, runtime, syntheticFixtures: true, realBlender: true, paidProviderCalls: 0, output }
  await writeFile(path.join(output, 'report.json'), JSON.stringify(report, null, 2)); console.log(JSON.stringify(report, null, 2))
} catch (error) {
  if (browser) { await browser.screenshot(path.join(output, 'failure.png')).catch(() => {}); await writeFile(path.join(output, 'failure-dom.txt'), await browser.evaluate('document.body.innerText').catch(() => '')) }
  console.error('Artifacts:', output); throw error
} finally { if (browser) await browser.close(); child.kill(); await writeFile(path.join(output, 'server.log'), log) }
