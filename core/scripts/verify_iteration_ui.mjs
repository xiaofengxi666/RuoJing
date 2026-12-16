// Production UI and authenticated API; held tasks never request a model.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', 'iteration-browser-' + Date.now())
await mkdir(output, { recursive: true })
const port = await new Promise(resolve => { const server = createServer(); server.listen(0, '127.0.0.1', () => {
  const value = server.address().port; server.close(() => resolve(value))
}) })
const base = 'http://127.0.0.1:' + port
const token = 'iteration-local-ui-fixture-only-0123456789abcdef'
const env = { ...process.env, RUOJING_AUTH_TOKEN: token, RUOJING_CREATOR_ORIGINS: base,
  RUOJING_WEB_DIST: path.join(root, 'web/dist'), PYTHONIOENCODING: 'utf-8', PYTHONDONTWRITEBYTECODE: '1' }
delete env.RUOJING_CREATOR_HOSTS
const server = spawn(process.env.RUOJING_PYTHON || 'python', ['-B', 'scripts/serve_iteration_acceptance.py',
  '--output', path.join(output, 'data'), '--port', String(port)], { cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
let serverLog = '', browser
server.stdout.on('data', chunk => { serverLog += chunk.toString() })
server.stderr.on('data', chunk => { serverLog += chunk.toString() })
const checks = []
const mark = label => { checks.push(label); console.log('PASS: ' + label) }
const json = async (url, method = 'GET', body) => {
  const response = await fetch(base + url, { method, headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' }, body: body ? JSON.stringify(body) : undefined })
  assert.ok(response.ok, await response.clone().text())
  return response.json()
}
try {
  let ready = false
  for (let i = 0; i < 100; i++) {
    try { ready = (await fetch(base + '/api/health')).ok } catch {}
    if (ready) break
    if (server.exitCode !== null) throw Error(serverLog)
    await sleep(150)
  }
  assert.ok(ready, serverLog)
  const manifest = JSON.parse(await readFile(path.join(output, 'data/manifest.json'), 'utf8'))
  const grid = await json('/api/projects/' + manifest.project_id)
  const { project: windgate } = await json('/api/templates/tpl_00000000100d/remix', 'POST', { name: '风渠观察表验收夹具' })
  browser = await openBrowser({ executable: process.env.RUOJING_BROWSER, profile: path.join(output, 'chrome'), width: 1440, height: 1080 })
  const { send, evaluate, waitFor, click } = browser
  const openCreatedProject = async () => {
    await waitFor('!!document.querySelector(".cv-conversation-drawer .run-card")')
    await click('[aria-label="关闭项目对话"]')
    await click('.cv-open-project')
    await waitFor('!!document.querySelector(".project-page")')
  }
  const openPlay = async project => {
    await click('.sidebar .project-item[title=' + JSON.stringify(project.description || project.name) + ']')
    await waitFor('!!document.querySelector("#project-tab-play")')
    await click(await evaluate('!!document.querySelector(".chat-play")') ? '.chat-play' : '#project-tab-play')
    await waitFor('!!document.querySelector(".play-frame") && document.querySelector(".iteration-panel fieldset")?.disabled === false')
  }
  const fill = (selector, value) => evaluate('(() => { const el=document.querySelector(' + JSON.stringify(selector) + '); if(!el) throw Error("Missing field"); Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), "value").set.call(el,' + JSON.stringify(value) + '); el.dispatchEvent(new Event("input",{bubbles:true})); el.dispatchEvent(new Event("change",{bubbles:true})); })()')
  const deliverySelected = `document.querySelector('.moon-tools button[title=创作阶段]')?.getAttribute('aria-label') === '创作阶段：准备交付'`
  await send('Page.navigate', { url: base })
  await waitFor('document.readyState === "complete"')
  await evaluate('sessionStorage.setItem(' + JSON.stringify('ruojing.session:' + base) + ',' + JSON.stringify(token) + '); localStorage.setItem("ruojing.view","home")')
  // The polish stage belongs to the team workflow. Original single-agent games use autonomous delivery.
  await evaluate('localStorage.setItem("ruojing.homeMode","team"); localStorage.setItem("ruojing.homeEngine","web")')
  await send('Page.reload')
  await waitFor('!!document.querySelector("textarea[aria-label=游戏创意]")')
  await waitFor(deliverySelected, 'HTML5 home defaults to delivery', 35000)
  await fill('textarea[aria-label=游戏创意]', '制作星图航行小游戏')
  await waitFor('!document.querySelector("button[aria-label=开始制作]").disabled')
  await click('button[aria-label=开始制作]')
  await openCreatedProject()
  const deliveryProject = (await json('/api/projects')).find(p => p.name.includes('星图航行'))
  assert.ok(deliveryProject)
  const delivery = (await json('/api/projects/' + deliveryProject.id + '/runs'))[0]
  assert.equal(deliveryProject.creation_stage, 'deliver')
  assert.equal(delivery.creation_stage, 'deliver')
  assert.equal(delivery.production.polish, true)
  await json('/api/runs/' + delivery.id + '/cancel', 'POST')
  mark('new browser game defaults to delivery with high-quality polish')

  await click('.rail-logo')
  await waitFor(deliverySelected, 'return to the HTML5 home form', 35000)
  await click('.moon-tools button[title=创作阶段]')
  await click('.creation-select-panel[aria-label=创作阶段] [role=menuitemradio]:first-child')
  assert.equal(await evaluate('document.querySelector(".moon-tools button[title=创作阶段]").getAttribute("aria-label")'), '创作阶段：验证玩法')
  if (await evaluate('document.querySelector("#home-advanced-options")?.hidden')) await click('.creation-options-toggle')
  await fill('textarea[aria-label=游戏创意]', '验证资源不足时玩家的选择')
  await click('.validation-brief-editor input[type=checkbox]')
  await fill('input[aria-label=本轮要验证的问题]', '玩家是否愿意尝试不同策略')
  await fill('input[aria-label="必要功能 1"]', '收集与消耗资源')
  await fill('textarea[aria-label=本轮暂不制作]', '商店与装备')
  await fill('textarea[aria-label=支持继续的信号]', '主动重玩并改变选择')
  await fill('textarea[aria-label=需要调整的信号]', '始终重复相同选择')
  await fill('input[aria-label="本轮 Token 上限"]', '12000')
  await waitFor('!document.querySelector("button[aria-label=开始制作]").disabled')
  await browser.screenshot(path.join(output, 'creation-desktop.png'))
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  assert.equal(await evaluate('document.documentElement.scrollWidth <= window.innerWidth'), true)
  await evaluate('document.querySelector(".validation-brief-editor").scrollIntoView({block:"start"})')
  await browser.screenshot(path.join(output, 'creation-mobile.png'))
  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1080, deviceScaleFactor: 1, mobile: false })
  await click('button[aria-label=开始制作]')
  await openCreatedProject()
  const created = (await json('/api/projects')).find(p => p.name.includes('验证资源'))
  assert.ok(created)
  const initial = (await json('/api/projects/' + created.id + '/runs'))[0]
  assert.equal(initial.creation_stage, 'prototype')
  assert.equal(initial.validation_brief.question, '玩家是否愿意尝试不同策略')
  assert.equal(initial.runtime_settings.max_run_tokens, 12000)
  assert.equal(initial.production.polish, false)
  await json('/api/runs/' + initial.id + '/cancel', 'POST')
  mark('home stage and validation card reach a frozen, budgeted run')

  await openPlay(grid)
  assert.equal(await evaluate('document.querySelector(".play-layout").getBoundingClientRect().width > 0'), true)
  assert.equal(await evaluate('document.querySelector(".playtest-sidebar").getBoundingClientRect().left > document.querySelector(".play-preview-column").getBoundingClientRect().right'), true)
  await click('.iteration-panel > summary')
  assert.equal(await evaluate('document.querySelector(".play-layout").classList.contains("records-collapsed")'), true)
  await click('.playtest-expand')
  assert.equal(await evaluate('document.querySelector(".iteration-panel")?.open'), true)
  assert.equal(await evaluate('!!document.querySelector("#windgate-first-play")'), false)

  const url = '/api/projects/' + windgate.id
  await openPlay(windgate)
  await waitFor('!!document.querySelector("#windgate-first-play") && !document.querySelector(".iteration-panel fieldset").disabled')
  const guide = await evaluate('document.querySelector("#windgate-first-play").innerText')
  assert.match(guide, /你觉得这次开闸后会发生什么？你是怎么判断的？/)
  assert.doesNotMatch(guide, /西渠|中渠|东渠|换防|漏怪|守住/)
  assert.equal(await evaluate('document.querySelector(".iteration-panel [name=observations]").value'), '')
  const observation = '玩家原话（模拟）「我想先试一下。」\n实际部署：见验收夹具\n提示：开闸前无额外提示\n结果：夹具中途结束'
  await fill('.iteration-panel [name=observations]', observation)
  const revision = (await json(url + '/iterations')).current_revision
  const draftKey = JSON.stringify([base, windgate.id, 'playtest', revision])
  await waitFor(`new Promise(resolve => {
    const request = indexedDB.open('ruojing.drafts.v1', 1)
    request.onsuccess = () => {
      const db = request.result
      const read = db.transaction('drafts').objectStore('drafts').get(${JSON.stringify(draftKey)})
      read.onsuccess = () => { db.close(); resolve(read.result?.value.observations === ${JSON.stringify(observation)}) }
    }
  })`, 'multiline observation persisted for this revision')
  await send('Page.reload')
  await waitFor('document.querySelector(".iteration-panel [name=observations]")?.value === ' + JSON.stringify(observation))
  assert.equal(await evaluate('document.querySelector(".iteration-panel [name=confirmed]").checked'), false)
  assert.deepEqual((await json(url + '/iterations')).items, [])
  mark('Windgate first-play prompt is neutral and a recovered draft leaves the record count at zero')

  await fill('.iteration-panel [name=reviewer]', '浏览器验收记录员')
  await fill('.iteration-panel [name=player]', 'other')
  await fill('.iteration-panel [name=reason]', '模拟决定，用于验收保存与版本绑定')
  await fill('.iteration-panel [name=next_change]', '复核第二次开闸前的提示时机')
  await evaluate('document.querySelector(".iteration-panel [name=confirmed]").focus()')
  for (const type of ['keyDown', 'keyUp']) {
    await send('Input.dispatchKeyEvent', { type, code: 'Space', key: ' ', windowsVirtualKeyCode: 32 })
  }
  await waitFor('!document.querySelector(".iteration-panel button[type=submit]").disabled')
  await click('.iteration-panel button[type=submit]')
  await waitFor('document.querySelectorAll(".iteration-record").length === 1')
  const feedback = await json(url + '/iterations')
  const record = feedback.items[0]
  assert.equal(record.observations, observation)
  assert.equal(record.revision, feedback.current_revision)
  assert.equal(record.reviewer, '浏览器验收记录员')
  assert.equal(record.decision, 'adjust')
  assert.equal((await json(url + '/runs')).length, 0)
  await click('.iteration-record > summary')
  await evaluate('document.querySelector(".iteration-panel").scrollIntoView({block:"start"})')
  await browser.screenshot(path.join(output, 'feedback-desktop.png'))
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  assert.equal(await evaluate('document.documentElement.scrollWidth <= window.innerWidth'), true)
  assert.equal(await evaluate('document.querySelector(".playtest-sidebar").getBoundingClientRect().top >= document.querySelector(".play-preview-column").getBoundingClientRect().bottom'), true)
  assert.ok(await evaluate('document.querySelector(".iteration-confirm input").getBoundingClientRect().width < 25'))
  await evaluate('document.querySelector(".iteration-record").scrollIntoView({block:"center"})')
  await browser.screenshot(path.join(output, 'feedback-mobile.png'))
  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1080, deviceScaleFactor: 1, mobile: false })
  mark('real UI feedback persists, records a decision and remains within the mobile viewport')
  await click('.iteration-record button.secondary')
  await waitFor('document.querySelector("textarea[aria-label=给专家团的需求]")?.value.includes("复核第二次开闸前的提示时机")')
  assert.match(await evaluate('document.querySelector(".iteration-source").innerText'), new RegExp(record.id))
  assert.equal((await json(url + '/runs')).length, 0)
  await click('button[aria-label=发送给专家团]')
  await waitFor('!!document.querySelector(".validation-brief-summary")')
  const next = (await json(url + '/runs'))[0]
  assert.equal(next.feedback_id, record.id)
  assert.equal(next.iteration_feedback.revision, record.revision)
  assert.equal(next.iteration_feedback.observations, record.observations)
  await json('/api/runs/' + next.id + '/cancel', 'POST')
  mark('feedback creates an editable draft and submission preserves its exact source')
  await click('.conversation-bar .project-more')
  await click('#project-tab-history')
  await waitFor('!!document.querySelector(".version-card")')
  await click('.version-card')
  await waitFor('!!document.querySelector(".version-detail .iteration-record")')
  assert.match(await evaluate('document.querySelector(".version-detail .iteration-record").innerText'), /调整后再测/)
  await send('Page.reload')
  await waitFor('!!document.querySelector(".version-card")')
  await click('.version-card')
  await waitFor('!!document.querySelector(".version-detail .iteration-record")')
  mark('version history retains the feedback after reload')
  assert.deepEqual(browser.errors, [])
  await writeFile(path.join(output, 'result.json'), JSON.stringify({ checks, errors: browser.errors, scope: 'production UI and real local persistence; held tasks, no live model or real-player fun verdict' }, null, 2))
  console.log('OUTPUT: ' + output)
} catch (error) {
  if (browser) await browser.screenshot(path.join(output, 'failure.png')).catch(() => {})
  throw error
} finally {
  if (browser) await browser.close()
  server.kill()
  await writeFile(path.join(output, 'server.log'), serverLog)
}
