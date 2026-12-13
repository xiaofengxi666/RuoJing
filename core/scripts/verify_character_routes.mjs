// Real UI and APIs, with synthetic GLBs and a simulated native picker; no paid providers or Blender.
import assert from 'node:assert/strict'
import { execFileSync, spawn } from 'node:child_process'
import { cp, mkdir, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'
import { returnRenderFrames } from './character_render_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const route = process.argv.includes('--free') ? 'free' : 'quick'
const output = path.join(root, '.validation', `character-${route}-${Date.now()}`)
await mkdir(output, { recursive: true })
await cp(path.join(root, 'web/dist'), path.join(output, 'web'), { recursive: true })
const port = await new Promise(resolve => { const s = createServer(); s.listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => resolve(p)) }) })
const base = `http://127.0.0.1:${port}`, token = 'isolated-character-route-fixture-0123456789'
const env = { ...process.env, RUOJING_HOME: path.join(output, 'data'), RUOJING_AUTH_TOKEN: token, RUOJING_CREATOR_ORIGINS: base,
  RUOJING_WEB_DIST: path.join(output, 'web'), PYTHONIOENCODING: 'utf-8' }
delete env.RUOJING_CREATOR_HOSTS
const python = process.env.RUOJING_PYTHON || path.join(root, process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python')
const child = spawn(python,
  ['-B', 'scripts/serve_character_workflow_acceptance.py', '--port', String(port), '--without-blender'],
  { cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
let log = '', browser
child.stdout.on('data', c => { log += c }); child.stderr.on('data', c => { log += c })
const call = async (method, endpoint, body) => {
  const response = await fetch(base + endpoint, { method, headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' }, body: body && JSON.stringify(body) })
  assert.ok(response.ok, `${endpoint}: ${await response.clone().text()}`)
  return response.json()
}
const checks = [], mark = text => { checks.push(text); console.log('PASS: ' + text) }
const measurements = {}
try {
  for (let n = 0; n < 100; n++) { try { if ((await fetch(base + '/api/health')).ok) break } catch {} if (child.exitCode !== null) throw Error(log); await sleep(100) }
  const project = await call('POST', '/api/projects', { name: `无 Blender · ${route} · 合成验收`, engine: 'web', dimension: '3d' })
  const fixture = await call('POST', `/api/acceptance/character/${project.id}`)
  await call('PUT', `/api/projects/${project.id}/canvas`, { doc: { version: 1, nodes: [{ id: 'character', type: 'model3d', name: '无 Blender 角色', x: 100, y: 100,
    data: { prompt: '合成验收：头身分开、外部制作、按产物交付', reference_asset_id: fixture.reference_asset_id } }], edges: [] } })
  const endpoint = `/api/projects/${project.id}/canvas/character/character-workflow`
  const workflow = () => call('GET', endpoint)
  const nativePath = path.join(output, 'synthetic-character.glb')
  await writeFile(nativePath, Buffer.from(fixture.portable_model_fixture, 'base64'))
  const open = process.argv.includes('--playwright') ? (await import('./character_preview_probe.mjs')).openCharacterPreview : openBrowser
  browser = await open({ executable: process.env.RUOJING_BROWSER || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    profile: path.join(output, 'browser'), width: 1600, height: 1050, origin: base })
  const { evaluate, waitFor, click, send, screenshot } = browser
  const clickText = (selector, label) => evaluate(`(() => { const e = [...document.querySelectorAll(${JSON.stringify(selector)})].find(e => e.textContent.includes(${JSON.stringify(label)})); if (!e || e.disabled) throw Error('Missing or disabled '+${JSON.stringify(label)}); e.click() })()`)
  const field = (selector, value, tag = 'input') => evaluate(`(() => { const e = document.querySelector(${JSON.stringify(selector)}); Object.getOwnPropertyDescriptor(${tag === 'select' ? 'HTMLSelectElement' : tag === 'textarea' ? 'HTMLTextAreaElement' : 'HTMLInputElement'}.prototype,'value').set.call(e,${JSON.stringify(value)}); e.dispatchEvent(new Event(${tag === 'select' ? "'change'" : "'input'"},{bubbles:true})); })()`)
  await send('Page.addScriptToEvaluateOnNewDocument', { source: `sessionStorage.setItem('ruojing.session:'+location.origin,${JSON.stringify(token)}); localStorage.setItem('ruojing.view','canvas'); window.ruojing={selectModelFile:async()=>${JSON.stringify(nativePath)}};` })
  await send('Page.navigate', { url: base })
  await waitFor(`!!document.querySelector('.cv-open-workbench')`, '3D node')
  await click('.cv-open-workbench')
  await waitFor(`document.querySelectorAll('.mw-mode-tabs button').length === 2`, 'workbench')
  await clickText('.mw-mode-tabs button', '角色工作流')
  await waitFor(`!!document.querySelector('.cw-setup-form')`, 'setup')
  await field('select[aria-label="角色制作路线"]', route, 'select')
  assert.match(await evaluate(`document.querySelector('select[aria-label="角色交付目标"]').selectedOptions[0].textContent`), /工程可选/)
  await click('.cw-setup-form button[type=submit]')
  await waitFor(`document.querySelectorAll('.cw-stages button').length === 6`, 'six stages')
  assert.equal((await workflow()).capabilities.blender, false)
  mark(`${route} setup retains separate head/body candidates and requires no Blender`)

  for (const [index, stage] of ['references', 'candidates', 'materials', 'proportions', 'rigging', 'animation'].entries()) {
    const webEdit = ['materials', 'proportions'].includes(stage)
    await field('select[aria-label="阶段做法"]', webEdit ? 'manual:web' : 'external:other', 'select')
    if (!webEdit) {
      await clickText('.cw-actions > button', '登记外部完成的产物')
      await waitFor(`!!document.querySelector('.cw-external')`, 'external form ' + stage)
      const result = fixture.results[stage]
      const outputs = stage === 'animation' ? (await workflow()).workflow.versions[0].stages[index - 1].approval.outputs : result.outputs
      for (const [slotIndex, out] of outputs.entries()) {
        const selector = `.cw-import-row:nth-of-type(${slotIndex + 1}) select`
        await waitFor(`Array.from(document.querySelector(${JSON.stringify(selector)})?.options ?? []).some(option => option.value === ${JSON.stringify(out.asset_id)})`, 'asset available ' + stage)
        await field(selector, out.asset_id, 'select')
      }
      if (index >= 2) assert.equal(await evaluate(`document.querySelector('.cw-external input:not([type=file])').required`), false)
      await field('.cw-external textarea', result.summary, 'textarea')
      if (stage === 'rigging' || stage === 'animation') await waitFor(`document.querySelector('.cw-external .cw-import-check')?.dataset.status === 'passed'`, 'valid import ' + stage)
      await click('.cw-external button[type=submit]')
    } else if (stage === 'materials') {
      await field('[aria-label="头部占总高度"]', '.26')
      await field('[aria-label="头部上下偏移"]', '-.025')
      await clickText('.cw-proportions button', '生成头身拼装模型')
      await waitFor(`!!document.querySelector('.cw-checks') && !!document.querySelector('.model-inspection-info')`, 'assembled model loaded')
      const attempt = (await workflow()).workflow.versions[0].stages[index].attempts.at(-1)
      assert.equal(attempt.source, 'assembly')
      assert.equal(attempt.tool, 'web')
      assert.equal(attempt.result.project_file, null)
      assert.deepEqual(attempt.validation.textures.map(image => image.name), ['body', 'head'])
      measurements.assembled = attempt.validation.model.dimensions_m
      assert.ok(Math.abs(measurements.assembled[1] - 1.675) < .00001)
      await clickText('.cw-panel-tabs button', '工具')
      await clickText('.cw-panel-tabs button', '效果确认')
      assert.equal(await evaluate(`Number(document.querySelector('[aria-label="头部占总高度"]').value)`), .26)
      assert.equal(await evaluate(`Number(document.querySelector('[aria-label="头部上下偏移"]').value)`), -.025)
      await screenshot(path.join(output, 'assembly.png'))
      mark('Web assembly retains both selected static parts and their embedded textures')
    } else {
      await click('.cw-open-proportions')
      const options = `Array.from(document.querySelectorAll('select[aria-label="比例编辑部件"] option'))`
      await waitFor(`${options}.some(option => option.text.startsWith('整个头部'))`, 'editable Head group')
      const head = await evaluate(`${options}.find(option => option.text.startsWith('整个头部')).value`)
      const labels = await evaluate(`${options}.map(option => option.text)`)
      assert.ok(labels.some(label => label.startsWith('整个身体')) && labels.filter(label => label.startsWith('Detail')).length > 1)
      await field('[aria-label="比例编辑部件"]', head, 'select')
      await field('[aria-label="部件比例"]', '1.24')
      await field('[aria-label="部件左右偏移"]', '.12')
      await field('[aria-label="比例目标高度"]', String(fixture.edited_height_m))
      const dimensions = `document.querySelector('.model-inspection-info')?.dataset.dimensionsM.split(',').map(Number)`
      await waitFor(`Math.abs((${dimensions})?.[1] - ${fixture.edited_height_m}) < .00001`, 'measured draft height')
      measurements.preview = await evaluate(dimensions)
      await screenshot(path.join(output, 'proportion-preview.png'))
      await clickText('.cw-proportions button', '保存比例到新产物')
      await waitFor(`!!document.querySelector('.cw-checks') && !document.querySelector('.cw-proportions') && Math.abs((${dimensions})?.[1] - ${fixture.edited_height_m}) < .00001`, 'reloaded saved model')
      const version = (await workflow()).workflow.versions[0], attempt = version.stages[index].attempts.at(-1)
      assert.equal(attempt.tool, 'web')
      assert.equal(attempt.result.project_file, null)
      assert.deepEqual(attempt.adjustment, { part_names: [head], scale: 1.24, offset: [.12, 0, 0], height_m: fixture.edited_height_m })
      assert.equal(attempt.validation.status, 'passed')
      assert.equal(attempt.validation.fingerprints.model, attempt.result.outputs[0].sha256)
      assert.notEqual(attempt.result.outputs[0].sha256, version.stages[index - 1].approval.outputs[0].sha256)
      measurements.saved = attempt.validation.model.dimensions_m
      measurements.reloaded = await evaluate(dimensions)
      measurements.height_error_m = Math.abs(measurements.preview[1] - measurements.saved[1])
      for (const size of [measurements.preview, measurements.reloaded])
        assert.ok(size.every((value, axis) => Math.abs(value - measurements.saved[axis]) <= .01), JSON.stringify(measurements))
      assert.ok(Math.abs(attempt.validation.model.min_m[1]) < .00001)
      assert.match(await evaluate(`document.querySelector('.cw-checks').textContent`), /头颈接缝/)
      if (browser.inspectPreview) measurements.pixels = await browser.inspectPreview(output)
      mark(`Web preview and saved GLB agree within 1 cm on all axes; height error ${measurements.height_error_m.toFixed(6)} m`)
    }
    await waitFor(`!!document.querySelector('.cw-checks') && !document.querySelector('.cw-external')`, 'review ' + stage)
    if (stage === 'candidates') await evaluate(`[...document.querySelectorAll('.cw-slot')].forEach(e => e.querySelectorAll('.cw-select-candidate')[1].click())`)
    if (stage === 'rigging') {
      await clickText('.cw-panel-tabs button', '工具')
      await clickText('.cw-blender-panel > button', '准备独立编辑副本')
      await waitFor(`!!document.querySelector('.cw-blender-panel form')`, 'generic editing form')
      const edit = (await workflow()).workflow.versions[0].stages[index].edits.at(-1)
      assert.match(edit.absolute_path, /\.glb$/)
      await clickText('.cw-blender-panel form button', '从本机路径导入模型')
      await waitFor(`document.querySelector('.cw-blender-panel form')?.textContent.includes('已导入')`, 'authenticated path import')
      await field('.cw-blender-panel form textarea', '合成验收：从独立 GLB 编辑副本回填，无来源工程。', 'textarea')
      await waitFor(`document.querySelector('.cw-blender-panel .cw-import-check')?.dataset.status === 'passed'`, 'valid editing copy import')
      await click('.cw-blender-panel form button[type=submit]')
      await waitFor(`!!document.querySelector('.cw-checks') && document.querySelector('select[aria-label="阶段尝试记录"]')?.options.length === 2`, 'generic return registered')
      const updated = (await workflow()).workflow.versions[0].stages[index]
      assert.ok(updated.edits.at(-1).submitted_at)
      assert.equal(updated.attempts.at(-1).result.project_file, null)
      mark('Generic tool roundtrip and simulated native picker import save a new attempt with no .blend')
      // 同一入口再导入一份厘米单位、Z 向上、动作名不标准的文件：先看到原因，再修复为新尝试
      await writeFile(nativePath, Buffer.from(fixture.broken_export_fixture, 'base64'))
      await clickText('.cw-panel-tabs button', '工具')
      await clickText('.cw-blender-panel > button', '准备独立编辑副本')
      await waitFor(`!!document.querySelector('.cw-blender-panel form')`, 'second editing form')
      await clickText('.cw-blender-panel form button', '从本机路径导入模型')
      await waitFor(`document.querySelector('.cw-import-check')?.dataset.status === 'failed' && !!document.querySelector('.cw-import-repair')`, 'import check with repair plan')
      const before = (await workflow()).workflow
      const fixes = await evaluate(`[...document.querySelectorAll('.cw-import-repair li strong')].map(e => e.textContent)`)
      assert.deepEqual(fixes, ['单位', '轴向', '动作名'])
      assert.equal(await evaluate(`document.querySelector('select[aria-label="作为 walk 的动作"]').selectedOptions[0].textContent.startsWith('Walking')`), true)
      assert.equal(await evaluate(`document.querySelector('select[aria-label="作为 idle 的动作"]').value`), '')
      assert.equal(await evaluate(`document.querySelector('.cw-import-repair button').disabled`), true)
      await evaluate(`document.querySelector('.cw-import-check').scrollIntoView({ block: 'center' })`)
      await screenshot(path.join(output, 'import-check.png'))
      await field('select[aria-label="作为 idle 的动作"]', '0', 'select')
      await click('.cw-import-repair button')
      await waitFor(`!!document.querySelector('.cw-checks') && document.querySelector('select[aria-label="阶段尝试记录"]')?.options.length === 3`, 'repaired attempt registered')
      const repaired = (await workflow()).workflow.versions[0].stages[index].attempts
      assert.deepEqual(repaired.slice(0, 2), before.versions[0].stages[index].attempts)
      assert.equal(repaired[2].source, 'repair')
      assert.equal(repaired[2].validation.status, 'passed')
      assert.deepEqual(repaired[2].validation.model.clips.map(clip => clip.name), ['idle', 'walk'])
      assert.deepEqual([...new Set(repaired[2].repair.fixes.map(fix => fix.id))], ['clip_names', 'units', 'up_axis'])
      // 画面里的实际尺寸来自 three.js 对蒙皮模型的加载结果，不是后端报告的回显
      const repairedSize = `document.querySelector('.model-inspection-info')?.dataset.dimensionsM.split(',').map(Number)`
      await waitFor(`Math.abs((${repairedSize})?.[1] - ${fixture.edited_height_m}) < .01`, 'repaired model shown upright at target height')
      measurements.repaired = { python: repaired[2].validation.model.dimensions_m, viewer: await evaluate(repairedSize) }
      assert.ok(measurements.repaired.viewer.every((value, axis) => Math.abs(value - measurements.repaired.python[axis]) <= .01), JSON.stringify(measurements.repaired))
      const repairedClips = `Array.from(document.querySelectorAll('select[aria-label="模型动画"] option')).map(option => option.text)`
      await waitFor(`['idle', 'walk'].every(name => ${repairedClips}.includes(name))`, 'renamed clips playable')
      await screenshot(path.join(output, 'import-repaired.png'))
      mark('Centimetre, Z-up export with non-standard clip names is explained, repaired as a new attempt and shown at target height')
    }
    if (stage === 'animation') {
      assert.match(await evaluate(`document.querySelector('.cw-checks').textContent`), /待机和行走中检查头颈接缝/)
      const clipOptions = `Array.from(document.querySelectorAll('select[aria-label="模型动画"] option'))`
      await waitFor(`${clipOptions}.some(option => option.text === 'walk')`, 'skinned model loaded')
      for (const clip of ['idle', 'walk']) {
        await field('select[aria-label="模型动画"]', await evaluate(`${clipOptions}.find(option => option.text === '${clip}').value`), 'select')
        await click('button[aria-label="播放模型动画"]')
        await waitFor(`Number(document.querySelector('input[aria-label="动画时间"]').value) > .05`, `playing ${clip}`)
        await click('button[aria-label="暂停模型动画"]')
        await waitFor(`document.querySelector('.model-check-toggle')?.textContent === '动作体检'`, `fresh ${clip} check`)
        const paused = await evaluate(`document.querySelector('input[aria-label="动画时间"]').value`)
        await click('.model-check-toggle')
        await waitFor(`document.querySelector('.model-motion-check')?.textContent.includes('条蒙皮边')`, `${clip} skinned motion check`)
        assert.equal(await evaluate(`document.querySelector('input[aria-label="动画时间"]').value`), paused)
      }
      await screenshot(path.join(output, 'motion-check.png'))
      await click('.model-check-toggle')
      mark('Motion checks leave the paused preview intact and reset when changing clips')
      await evaluate(`[...document.querySelectorAll('.cw-checks input')].filter(e=>!e.checked).forEach(e=>e.click())`)
      assert.equal(await evaluate(`document.querySelector('.cw-checks button').disabled`), true)
      await click('.cw-validation > button')
      await waitFor(`document.querySelector('.cw-validation h3 span')?.textContent === '已通过'`, 'actual Python validation')
      const report = (await workflow()).workflow.versions[0].stages[5].attempts.at(-1).validation
      assert.equal(report.layers.measurement.status, 'passed')
      assert.equal(report.layers.visual.status, 'manual')
      assert.equal(report.layers.tool.status, 'not_applicable')
      mark('Final confirmation requires real vertex/skin/clip checks and still records visual review as manual')
      await screenshot(path.join(output, 'validation.png'))
    }
    await evaluate(`[...document.querySelectorAll('.cw-checks input')].filter(e=>!e.checked).forEach(e=>e.click())`)
    await click('.cw-checks button')
    await waitFor(`document.querySelectorAll('.cw-stages button[data-status=approved]').length === ${index + 1}`, 'approval ' + stage)
  }
  const version = (await workflow()).workflow.versions[0]
  assert.ok(version.final_asset_id)
  const repairedOutput = version.stages[4].attempts.at(-1).result.outputs[0]
  assert.equal(version.stages[5].attempts.at(-1).validation.fingerprints.model, repairedOutput.sha256)
  assert.equal(version.stages[5].approval.outputs[0].sha256, repairedOutput.sha256)
  await click('.cw-delivery-package button')
  await waitFor(`!!document.querySelector('.cw-delivery-package a[href]')`, 'ZIP download')
  const url = await evaluate(`document.querySelector('.cw-delivery-package a').href`)
  const archive = Buffer.from(await (await fetch(url)).arrayBuffer())
  assert.equal(archive.subarray(0, 2).toString(), 'PK')
  const zipPath = path.join(output, 'character-delivery.zip')
  await writeFile(zipPath, archive)
  const deliveredRepairSha256 = execFileSync(python, ['-c', 'import hashlib,sys,zipfile; print(hashlib.sha256(zipfile.ZipFile(sys.argv[1]).read("character.glb")).hexdigest())', zipPath], { encoding: 'utf8', windowsHide: true }).trim()
  assert.equal(deliveredRepairSha256, repairedOutput.sha256, 'downloaded ZIP must contain the repaired GLB')
  const proofIndex = process.argv.indexOf('--render-frames')
  if (proofIndex >= 0) assert.ok(process.argv[proofIndex + 1], '--render-frames requires a verified UE capture directory')
  measurements.render = await returnRenderFrames({ browser, workflow, output, modelHash: deliveredRepairSha256, field,
    proofDir: proofIndex >= 0 ? path.resolve(process.argv[proofIndex + 1]) : undefined })
  await click('.cw-delivery-package button')
  await waitFor(`!!document.querySelector('.cw-delivery-package a[href]')`, 'repacked ZIP download')
  const repacked = await evaluate(`document.querySelector('.cw-delivery-package a').href`)
  const packagePath = path.join(output, 'character-with-sprites.zip')
  await writeFile(packagePath, Buffer.from(await (await fetch(repacked)).arrayBuffer()))
  const hashes = JSON.parse(execFileSync(python, ['-c', 'import hashlib,json,sys,zipfile; z=zipfile.ZipFile(sys.argv[1]); s,=json.loads(z.read("character.json"))["spritesheets"]; print(json.dumps([hashlib.sha256(z.read(p)).hexdigest() for p in ("character.glb",s["image"],s["sheet"])]))', packagePath], { encoding: 'utf8', windowsHide: true }))
  assert.deepEqual(hashes, [deliveredRepairSha256, measurements.render.atlasSha256, measurements.render.jsonSha256])
  mark('External PNG frames return in numeric order; preview pixels, frame hashes and all three ZIP members match')
  await click('.cw-apply')
  await waitFor(`document.querySelector('.cw-alert')?.textContent.includes('最终模型已保存到画布')`, 'apply final')
  assert.equal((await call('GET', `/api/projects/${project.id}/canvas`)).doc.nodes[0].data.asset_id, version.final_asset_id)
  assert.deepEqual((await call('GET', '/api/acceptance/character-calls')).calls, [])
  assert.deepEqual(browser.errors, [])
  assert.deepEqual(browser.consoleErrors, [])
  mark('All six UI stages, ZIP export and explicit canvas application complete without generation or Blender')
  await screenshot(path.join(output, 'delivery.png'))
  await writeFile(path.join(output, 'report.json'), JSON.stringify({ route, checks, measurements, deliveredRepairSha256, syntheticFixtures: true, nativePicker: 'simulated', paidCalls: 0, blenderCalls: 0 }, null, 2))
  console.log('Acceptance artifacts: ' + output)
} catch (error) {
  if (browser) { await browser.screenshot(path.join(output, 'failure.png')).catch(() => {}); await writeFile(path.join(output, 'failure-dom.txt'), await browser.evaluate('document.body.innerText').catch(() => '')) }
  console.error('Acceptance artifacts: ' + output)
  throw error
} finally { if (browser) await browser.close(); child.kill(); await writeFile(path.join(output, 'server.log'), log) }
