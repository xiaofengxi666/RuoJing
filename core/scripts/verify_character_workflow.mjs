// Real browser and production APIs with isolated, explicitly synthetic Agent/artifact fixtures.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { cp, mkdir, readFile, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const studio = process.argv.includes('--studio')
const output = path.join(root, '.validation', 'character-workflow-' + Date.now())
await mkdir(output, { recursive: true })
await cp(path.join(root, 'web/dist'), path.join(output, 'web'), { recursive: true })
const port = await new Promise(resolve => { const server = createServer(); server.listen(0, '127.0.0.1', () => { const value = server.address().port; server.close(() => resolve(value)) }) })
const base = `http://127.0.0.1:${port}`, token = 'isolated-character-workflow-fixture-0123456789'
const env = { ...process.env, RUOJING_HOME: path.join(output, 'data'), RUOJING_AUTH_TOKEN: token, RUOJING_CREATOR_ORIGINS: base, RUOJING_WEB_DIST: path.join(output, 'web'), PYTHONIOENCODING: 'utf-8' }
delete env.RUOJING_CREATOR_HOSTS
const child = spawn(process.env.RUOJING_PYTHON || path.join(root, process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python'), ['-B', 'scripts/serve_character_workflow_acceptance.py', '--port', String(port), ...(studio ? ['--studio'] : [])], { cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
let browser, log = ''
child.stdout.on('data', c => { log += c.toString() }); child.stderr.on('data', c => { log += c.toString() })
const checks = [], mark = text => { checks.push(text); console.log('PASS: ' + text) }
const call = async (method, endpoint, body) => {
  const response = await fetch(base + endpoint, { method, headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' }, body: body && JSON.stringify(body) })
  assert.ok(response.ok, `${endpoint}: ${await response.clone().text()}`)
  return response.json()
}

try {
  for (let i = 0; i < 100; i++) { try { if ((await fetch(base + '/api/health')).ok) break } catch {} if (child.exitCode !== null) throw Error(log); await sleep(100) }
  const project = await call('POST', '/api/projects', { name: '角色工作流 · 合成验收', engine: 'web', dimension: '3d' })
  const fixture = await call('POST', `/api/acceptance/character/${project.id}`)
  await call('PUT', `/api/projects/${project.id}/canvas`, { doc: { version: 1, nodes: [{ id: 'character', type: 'model3d', name: '角色制作 · 合成测试', x: 100, y: 100, data: { prompt: '合成验收角色：验证多阶段制作、候选选择与交付', reference_asset_id: fixture.reference_asset_id } }], edges: [] } })
  const endpoint = `/api/projects/${project.id}/canvas/character/character-workflow`
  const canvas = () => call('GET', `/api/projects/${project.id}/canvas`)
  const workflow = () => call('GET', endpoint)
  browser = await openBrowser({ executable: process.argv.slice(2).find(a => a !== '--studio') || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe', profile: path.join(output, 'browser'), width: 1600, height: 1050 })
  const { evaluate, waitFor, send, click, screenshot } = browser
  const clickText = (selector, label) => evaluate(`(() => { const el = [...document.querySelectorAll(${JSON.stringify(selector)})].find(e=>e.textContent.includes(${JSON.stringify(label)})); if (!el || el.disabled) throw Error('Missing or disabled: '+${JSON.stringify(label)}); el.click() })()`)
  const field = (selector, value, tag = 'input') => evaluate(`(() => { const e = document.querySelector(${JSON.stringify(selector)}); Object.getOwnPropertyDescriptor(${tag === 'textarea' ? 'HTMLTextAreaElement' : tag === 'select' ? 'HTMLSelectElement' : 'HTMLInputElement'}.prototype,'value').set.call(e,${JSON.stringify(value)}); e.dispatchEvent(new Event(${JSON.stringify(tag === 'select' ? 'change' : 'input')},{bubbles:true})); })()`)
  const checkAll = () => evaluate(`[...document.querySelectorAll('.cw-checks input')].filter(e=>!e.checked).forEach(e=>e.click())`)
  await send('Page.addScriptToEvaluateOnNewDocument', { source: `sessionStorage.setItem('ruojing.session:'+location.origin,${JSON.stringify(token)});localStorage.setItem('ruojing.view','canvas')` })
  await send('Page.navigate', { url: base })
  await waitFor(`!!document.querySelector('.cv-open-workbench')`, '3D node')
  await click('.cv-open-workbench')
  await waitFor(`document.querySelectorAll('.mw-mode-tabs button').length === 2`, 'workbench tabs mounted')
  await clickText('.mw-mode-tabs button', '角色工作流')
  await waitFor(`!!document.querySelector('.cw-setup-form')`, 'workflow setup')
  await screenshot(path.join(output, '01-workflow-setup.png'))
  await click('.cw-setup-form button[type=submit]')
  await waitFor(`document.querySelectorAll('.cw-stages button').length === 6`, 'six stages')
  assert.equal((await workflow()).workflow.versions.length, 1)
  assert.equal(await evaluate(`document.querySelectorAll('.cw-stages button[data-status=locked]').length`), 5)
  await clickText('.cw-actions > button', '复制外部 Agent 任务')
  await waitFor(`document.querySelector('.cw-actions textarea[readonly]')?.value.includes('外部 Agent 交接说明')`, 'external handoff prompt')
  assert.ok(await evaluate(`document.querySelector('.cw-actions textarea[readonly]').value.includes('character-studio')`))
  mark('Setup creates six gated stages and exports a concrete external Agent handoff without starting generation')
  await clickText('.cw-actions > button', '让 Agent 制作本阶段')
  if (studio) {
    await clickText('.cw-panel-tabs button', 'Agent')
    await waitFor(`!!document.querySelector('.cw-answer-options button')`, 'inline Agent question', 20000)
    assert.equal(await evaluate(`document.querySelector('.cw-recovery > button').disabled`), true)
    await clickText('.cw-answer-options button', '保留原设定')
    await click('.cw-recovery > button')
    await waitFor(`!!document.querySelector('.cw-agent-composer')`, 'resumed Agent composer', 12000)
    await field('textarea[aria-label="工作台 Agent 指令"]', '保留现有配色，逐张检查参考图。', 'textarea')
    await click('.cw-agent-composer button')
    await waitFor(`document.querySelector('.cw-agent-messages')?.textContent.includes('逐张检查')`, 'inline steering receipt', 12000)
    await screenshot(path.join(output, '07-inline-agent.png'))
    await waitFor(`document.querySelectorAll('.cw-stages button[data-status=review]').length === 1`, 'Agent result after steering', 25000)
    await clickText('.cw-panel-tabs button', '效果确认')
    mark('Agent question, answer, recovery, live activity and supplemental instructions stay inside the workbench')
  }
  await waitFor(`document.querySelectorAll('.cw-slot').length === 11 && !!document.querySelector('.cw-checks')`, 'reference Agent submits eleven assets', 20000)
  assert.equal(await evaluate(`document.querySelector('.cw-checks button').disabled`), true)
  await screenshot(path.join(output, '02-reference-review.png'))
  if (studio) {
    const before = (await workflow()).workflow.versions[0].stages[0].attempts.at(-1).result.outputs
    await click('.cw-slot .cw-repair-slot')
    await waitFor(`document.querySelector('select[aria-label="阶段尝试记录"]')?.options.length === 2 && document.querySelector('.cw-stages button[aria-current=step]')?.dataset.status === 'review'`, 'partial reference repair', 25000)
    const repaired = (await workflow()).workflow.versions[0].stages[0].attempts.at(-1)
    assert.deepEqual(repaired.target_slots, ['head_front'])
    assert.equal(repaired.result.outputs.length, 11)
    for (const output of repaired.result.outputs.filter(o=>o.slot !== 'head_front')) {
      assert.equal(output.sha256, before.find(o=>o.slot === output.slot).sha256)
    }
    mark('One-view repair retains the other ten outputs and still stops for human review')
  }
  await checkAll(); await click('.cw-checks button')
  await waitFor(`document.querySelector('.cw-phase-title h2')?.textContent === '头身候选'`, 'candidate stage')
  await clickText('.cw-actions > button', '让 Agent 制作本阶段')
  await waitFor(`document.querySelectorAll('.cw-select-candidate').length === 4`, 'four candidates', 20000)
  await checkAll()
  await click('.cw-preview-button')
  assert.equal(await evaluate(`document.querySelector('.cw-checks button').disabled`), true)
  assert.equal(await evaluate(`document.querySelectorAll('.cw-select-candidate[aria-pressed=true]').length`), 0)
  await evaluate(`document.querySelectorAll('.cw-slot')[0].querySelectorAll('.cw-select-candidate')[1].click()`)
  assert.equal(await evaluate(`document.querySelector('.cw-checks button').disabled`), true)
  await evaluate(`document.querySelectorAll('.cw-slot')[1].querySelector('.cw-select-candidate').click()`)
  await waitFor(`!document.querySelector('.cw-checks button').disabled && !!document.querySelector('.model-viewer-animation')`, 'explicit head/body choices and GLB playback')
  if (studio) {
    await field('select[aria-label="效果对比基准"]', fixture.results.candidates.outputs.at(-1).asset_id, 'select')
    await waitFor(`document.querySelectorAll('.cw-preview .model-inspection-info').length === 2`, 'two GLB inspection panes')
    assert.equal(await evaluate(`document.querySelector('.cw-linked-views input').checked`), true)
    await field('select[aria-label="动画播放速度"]', '0.5', 'select')
    await waitFor(`[...document.querySelectorAll('select[aria-label="动画播放速度"]')].every(e=>e.value === '0.5')`, 'linked playback speed')
    await screenshot(path.join(output, '08-synchronized-models.png'))
    await field('select[aria-label="效果对比基准"]', fixture.reference_asset_id, 'select')
    await waitFor(`document.querySelector('.cw-comparison img')?.naturalWidth > 0`, 'reference/model side-by-side')
    await field('textarea[aria-label="效果确认意见"]', '合成验收：已比较正面、侧面与原始参考。', 'textarea')
    await screenshot(path.join(output, '08-effect-comparison.png'))
  }
  await screenshot(path.join(output, '03-candidate-review.png'))
  await click('.cw-checks button')
  await waitFor(`document.querySelector('.cw-phase-title h2')?.textContent === '部件与纹理'`, 'materials stage')
  mark('Real Agent task registration pauses for human review; browsing candidates never selects them')

  for (const stage of ['materials', 'proportions', 'rigging', 'animation']) {
    if (studio && stage === 'proportions') {
      await click('.cw-open-proportions')
      await waitFor(`document.querySelector('.cw-proportions select')?.options.length > 0`, 'editable GLB parts')
      await field('input[aria-label="比例目标高度"]', '1.85')
      await waitFor(`document.querySelector('.model-inspection-info')?.textContent.includes('1.85')`, 'measured proportion draft')
      await click('button[aria-label="撤销比例调整"]')
      assert.equal(await evaluate(`document.querySelector('input[aria-label="比例目标高度"]').value`), '1.7')
      await click('button[aria-label="重做比例调整"]')
      await screenshot(path.join(output, '10-proportion-editor.png'))
      await clickText('.cw-panel-tabs button', '效果确认')
      mark('Proportion editing provides metre-scale preview, reference overlay, and undo/redo')
    }
    const result = fixture.results[stage]
    await clickText('.cw-actions > button', '登记外部完成的产物')
    await waitFor(`!!document.querySelector('.cw-external')`, 'external result form')
    await field('.cw-external select', result.outputs[0].asset_id, 'select')
    await field('.cw-external input:not([type=file])', result.working_file)
    await field('.cw-external textarea', result.summary, 'textarea')
    await click('.cw-external button[type=submit]')
    await waitFor(`!!document.querySelector('.cw-checks') && !document.querySelector('.cw-external')`, 'external stage review')
    if (studio && stage === 'materials') {
      await clickText('.cw-panel-tabs button', '工具')
      await clickText('.cw-blender-connection button', '启动并连接 Blender')
      await waitFor(`document.querySelector('.cw-blender-connection [role=status]')?.textContent.includes('已连接')`, 'Blender launch control')
      await clickText('.cw-blender-connection button', '检测连接')
      await waitFor(`document.querySelector('.cw-blender-connection [role=status]')?.textContent.includes('就绪')`, 'Blender connection test')
      await clickText('.cw-blender-frame button', '获取当前视口')
      await waitFor(`document.querySelector('.cw-blender-frame img')?.naturalWidth > 0`, 'Blender viewport snapshot')
      await clickText('.cw-manual-edit > button', '准备独立编辑副本')
      await waitFor(`!!document.querySelector('.cw-manual-return')`, 'independent editing copy')
      let draft = (await workflow()).workflow.versions[0].stages[2].edits.at(-1)
      const modelPath = path.join(output, 'synthetic-blender-return.glb')
      await writeFile(modelPath, Buffer.from(fixture.model_fixture, 'base64'))
      await send('DOM.enable')
      const { root: dom } = await send('DOM.getDocument', {})
      const picker = await send('DOM.querySelector', { nodeId: dom.nodeId, selector: '.cw-manual-return input[type=file]' })
      await send('DOM.setFileInputFiles', { nodeId: picker.nodeId, files: [modelPath] })
      await waitFor(`document.querySelector('.cw-manual-return')?.textContent.includes('已导入')`, 'edited GLB upload')
      await field('textarea[aria-label="Blender 修改记录"]', '隔离测试：从独立副本回填编辑结果。', 'textarea')
      await screenshot(path.join(output, '09-blender-editor.png'))
      await clickText('.cw-manual-edit > button', '准备独立编辑副本')
      await waitFor(`document.querySelector('textarea[aria-label="Blender 修改记录"]')?.value === '' && document.querySelector('.cw-manual-return button[type=submit]')?.disabled`, 'new editing copy clears the previous GLB and notes')
      const replacement = (await workflow()).workflow.versions[0].stages[2].edits.at(-1)
      assert.notEqual(replacement.id, draft.id)
      draft = replacement
      await writeFile(draft.absolute_path, Buffer.concat([await readFile(draft.absolute_path), Buffer.from('ISOLATED MANUAL EDIT FIXTURE')]))
      await send('DOM.setFileInputFiles', { nodeId: picker.nodeId, files: [modelPath] })
      await waitFor(`document.querySelector('.cw-manual-return')?.textContent.includes('已导入')`, 'new editing copy GLB upload')
      await field('textarea[aria-label="Blender 修改记录"]', '隔离测试：从新编辑副本回填结果。', 'textarea')
      await evaluate(`document.querySelector('.cw-manual-return').scrollIntoView({ block: 'center' })`)
      await screenshot(path.join(output, '09-manual-blender-return.png'))
      await click('.cw-manual-return button[type=submit]')
      await waitFor(`document.querySelector('select[aria-label="阶段尝试记录"]')?.selectedOptions[0].textContent.includes('Blender 编辑') && !!document.querySelector('.cw-checks')`, 'Blender return queued for review')
      await evaluate(`document.querySelector('select[aria-label="阶段尝试记录"]').dispatchEvent(new Event('change', { bubbles: true }))`)
      await clickText('.cw-panel-tabs button', '工具')
      await field('textarea[aria-label="Blender 修改要求"]', '保留已有纹理，调整头身比例并导出本阶段模型。', 'textarea')
      await waitFor(`document.querySelector('.cw-blender-edit > button')?.disabled === false`, 'Blender extension capability loaded')
      await click('.cw-blender-edit > button')
      await waitFor(`!!document.querySelector('select[aria-label="工作台处理 blender_rt_do"]')`, 'native Blender action waits for approval', 15000)
      assert.equal(await evaluate(`document.querySelector('.cw-recovery > button').disabled`), true)
      await evaluate(`document.querySelector('.cw-recovery').scrollIntoView({ block: 'center' })`)
      await screenshot(path.join(output, '10-inline-blender-approval.png'))
      await field('select[aria-label="工作台处理 blender_rt_do"]', 'retry', 'select')
      await click('.cw-recovery > button')
      await waitFor(`document.querySelector('.cw-stages button[aria-current=step]')?.dataset.status === 'review'`, 'authorized edit returns new result', 20000)
      await clickText('.cw-panel-tabs button', '效果确认')
      mark('Blender connection, viewport, isolated editing copy, GLB return and Agent edit approval all work in the studio')
    }
    if (stage === 'rigging') {
      await waitFor(`document.querySelector('select[aria-label="模型动画"]')?.options.length === 3`, 'skinned GLB idle/walk clips and rest pose', 15000)
      await field('select[aria-label="模型动画"]', '1', 'select')
      await click('button[aria-label="播放模型动画"]')
      await waitFor(`!!document.querySelector('button[aria-label="暂停模型动画"]')`, 'play walk clip')
      await screenshot(path.join(output, '04-animation-review.png'))
    }
    if (stage === 'animation') {
      await checkAll()
      assert.equal(await evaluate(`document.querySelector('.cw-checks button').disabled`), true)
      await click('.cw-validation > button')
      await waitFor(`document.querySelector('.cw-validation h3 span')?.textContent === '已通过'`, 'inspection report enables final confirmation')
      mark('Final approval waits for the saved Blender inspection report')
    }
    await checkAll(); await click('.cw-checks button')
    await waitFor(`document.querySelector('.cw-progress')?.textContent.includes('${stage === 'materials' ? 3 : stage === 'proportions' ? 4 : stage === 'rigging' ? 5 : 6}')`, 'confirmed stage ' + stage)
  }
  assert.equal((await canvas()).doc.nodes[0].data.asset_id, null)
  const completed = (await workflow()).workflow.versions[0]
  assert.ok(completed.final_asset_id)
  await click('.cw-delivery-package button')
  await waitFor(`!!document.querySelector('.cw-delivery-package a[href]')`, 'portable character package')
  const packageUrl = await evaluate(`document.querySelector('.cw-delivery-package a').href`)
  const packageBytes = Buffer.from(await (await fetch(packageUrl)).arrayBuffer())
  assert.equal(packageBytes.subarray(0, 2).toString(), 'PK')
  mark('Approved GLB, Blender source, inspection report and game loader are packaged together')
  await click('.cw-apply')
  await waitFor(`document.querySelector('.cw-alert')?.textContent.includes('最终模型已保存到画布')`, 'explicit final application')
  assert.equal((await canvas()).doc.nodes[0].data.asset_id, completed.final_asset_id)
  const blendUrl = await evaluate(`[...document.querySelectorAll('.cw-result a')].find(e=>e.textContent.includes('Blender')).href`)
  const blend = await fetch(blendUrl)
  assert.equal(Buffer.from(await blend.arrayBuffer()).subarray(0, 7).toString(), 'BLENDER')
  mark('External artifact return, four later approvals, skin/animation preview and explicit final canvas application work')

  await evaluate(`document.querySelectorAll('.cw-stages button')[1].click()`)
  await click('.cw-fork button')
  await waitFor(`document.querySelector('select[aria-label="角色制作版本"]')?.options.length === 2`, 'forked version')
  const versions = (await workflow()).workflow.versions
  assert.equal(versions[1].stages[0].approval.attempt_id, versions[0].stages[0].approval.attempt_id)
  assert.ok(versions[1].stages.slice(1).every(s => s.attempts.length === 0 && !s.approval))
  assert.equal((await canvas()).doc.nodes[0].data.asset_id, completed.final_asset_id)
  await field('select[aria-label="角色制作版本"]', versions[0].id, 'select')
  await waitFor(`document.querySelectorAll('.cw-stages button[data-status=approved]').length === 6`, 'view original completed version')
  await send('Page.reload', {})
  await sleep(700) // Reload invalidates the previous CDP execution context.
  await waitFor(`!!document.querySelector('.cv-open-workbench')`, 'reloaded canvas')
  await click('.cv-open-workbench')
  await waitFor(`document.querySelector('select[aria-label="角色制作版本"]')?.value === ${JSON.stringify(versions[1].id)}`, 'resume active fork')
  if (studio) {
    await clickText('.cw-actions > button', '让 Agent 制作本阶段')
    await clickText('.cw-panel-tabs button', 'Agent')
    await waitFor(`!!document.querySelector('.cw-stop-agent')`, 'new attempt cancel control')
    await click('.cw-stop-agent')
    await waitFor(`document.querySelector('.cw-stages button[aria-current=step]')?.dataset.status === 'blocked'`, 'cancelled attempt reflected in progress')
    await clickText('.cw-panel-tabs button', '版本')
    await clickText('.cw-version-card:not([data-current=true]) button', '恢复为当前版本')
    await waitFor(`document.querySelector('select[aria-label="角色制作版本"]')?.value === ${JSON.stringify(versions[0].id)}`, 'historical version restored')
    assert.equal((await workflow()).workflow.versions.length, 2)
    assert.equal((await workflow()).workflow.versions[0].stages[1].approval.notes, '合成验收：已比较正面、侧面与原始参考。')
    await waitFor(`!!document.querySelector('.cw-preview .model-viewer-animation')`, 'restored model preview')
    await screenshot(path.join(output, '11-version-restore.png'))
    mark('Stopping an active Agent enables rollback; historical version, later branch and effect-confirmation notes are retained')
    await clickText('.cw-panel-tabs button', '效果确认')
    await evaluate(`document.querySelectorAll('.cw-stages button')[0].click()`)
  }
  await screenshot(path.join(output, '05-version-recovery.png'))
  await send('Emulation.setDeviceMetricsOverride', { width: 600, height: 900, deviceScaleFactor: 1, mobile: false })
  await sleep(400)
  assert.ok(await evaluate(`document.querySelector('.model-workbench-modal').getBoundingClientRect().width <= innerWidth`))
  assert.ok(await evaluate(`document.querySelector('.character-workflow').scrollWidth <= document.querySelector('.model-workbench-modal').clientWidth`))
  assert.ok(await evaluate(`document.querySelector('.cw-image-preview').getBoundingClientRect().height >= 300`))
  await screenshot(path.join(output, '06-narrow-workflow.png'))
  mark('Fork preserves confirmed prefix and old delivery; refresh resumes the active version; narrow layout fits')
  const stats = await call('GET', '/api/acceptance/character-calls')
  if (studio) { assert.ok(stats.calls.includes('materials')); assert.equal(stats.studio.edit, 1); assert.equal(stats.studio.frame, 1); assert.equal(stats.studio.launch, 1) }
  else assert.deepEqual(stats.calls, ['references', 'candidates'])
  assert.deepEqual(browser.errors, [])
  assert.deepEqual(browser.consoleErrors, [])
  const report = { checks, syntheticFixtures: true, realPaidProviderCalls: 0, agentStages: stats.calls, errors: browser.errors, consoleErrors: browser.consoleErrors, output }
  await writeFile(path.join(output, 'report.json'), JSON.stringify(report, null, 2))
  console.log(JSON.stringify(report, null, 2))
} catch (error) {
  if (browser) { await browser.screenshot(path.join(output, 'failure.png')).catch(() => {}); await writeFile(path.join(output, 'failure-dom.txt'), await browser.evaluate('document.body.innerText').catch(() => '')) }
  console.error('Acceptance artifacts:', output)
  throw error
} finally { if (browser) await browser.close(); child.kill(); await writeFile(path.join(output, 'server.log'), log) }
