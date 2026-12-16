// Run after the web build. Modes: matrix (presets), edges (other winning routes), ui, all (matrix + ui).
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import { once } from 'node:events'
import { mkdir, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const args = new Map()
for (let i = 2; i < process.argv.length; i += 2) args.set(process.argv[i], process.argv[i + 1])
const executable = args.get('--browser') || process.env.RUOJING_BROWSER
assert.ok(executable, 'Pass --browser or set RUOJING_BROWSER')
const python = args.get('--python') || process.env.RUOJING_PYTHON || 'python'
const output = path.resolve(args.get('--output') || path.join(root, '.validation', 'starter-tuning-' + Date.now()))
const parent = path.dirname(output)
if (parent !== path.parse(output).root) await mkdir(parent, { recursive: true })
await mkdir(output)
const port = await new Promise(resolve => {
  const socket = createServer().listen(0, '127.0.0.1', () => {
    const { port } = socket.address()
    socket.close(() => resolve(port))
  })
})
const base = 'http://127.0.0.1:' + port
const token = randomBytes(24).toString('hex')
const core = spawn(python, ['-B', '-m', 'uvicorn', 'ruojing.app:app', '--host', '127.0.0.1', '--port', String(port)], {
  cwd: path.join(root, 'core'), windowsHide: true, stdio: ['ignore', 'ignore', 'pipe'],
  env: { ...process.env, RUOJING_HOME: path.join(output, 'data'), RUOJING_WEB_DIST: path.resolve(args.get('--web-dist') || path.join(root, 'web', 'dist')),
    RUOJING_AUTH_TOKEN: token, RUOJING_CREATOR_ORIGINS: base, RUOJING_CREATOR_HOSTS: '127.0.0.1,localhost',
    RUOJING_BROWSER: executable, PYTHONIOENCODING: 'utf-8', PYTHONDONTWRITEBYTECODE: '1' },
})
let log = '', browser
core.stderr.on('data', chunk => { log += chunk })
const request = (url, method = 'GET', body) => fetch(base + url, {
  method, headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' },
  body: body === undefined ? undefined : JSON.stringify(body),
})
async function api(...args) {
  const response = await request(...args)
  assert.ok(response.ok, args[0] + ' → ' + response.status + ' ' + await response.clone().text())
  return response.json()
}


const mode = args.get('--mode') || 'all'
const ids = ['tpl_000000001003', 'tpl_00000000100d', 'tpl_00000000100e']
// These additional settings cover every winning input sequence missing from the presets.
const boundaries = {
  '1003': [{ route_length: 4 }],
  '100d': [
    { fan_limit: 1, shield_limit: 6 }, { fan_limit: 1, surge: -1 }, { fan_limit: 1, shield_limit: 8 },
    { fan_limit: 1, shield_limit: 8, surge: -1 }, { fan_limit: 3, surge: 1 },
  ],
  '100e': [{ glide_range: 1, slide_limit: 24 }, { glide_range: 3 }],
}
const rows = []
async function matrix() {
  for (const id of ids) {
    const { tuning } = await api('/api/templates/' + id + '/preview')
    const { guide, parameters } = tuning
    const defaults = Object.fromEntries(parameters.map(p => [p.id, p.value]))
    const edges = boundaries[id.slice(-4)].map((overrides, i) =>
      ({ name: '边界 ' + (i + 1), values: { ...defaults, ...overrides } }))
    const uncovered = new Set(guide.routes.filter(route => route.length).map(route => route.join(' ')))
    for (const { values } of [...guide.presets, ...edges]) {
      let index = 0
      for (const key of guide.axes) {
        const p = parameters.find(item => item.id === key)
        index = index * (1 + (p.max - p.min) / p.step) + (values[key] - p.min) / p.step
      }
      const actions = guide.routes[guide.choices[index]]
      assert.ok(actions.length)
      uncovered.delete(actions.join(' '))
    }
    assert.deepEqual([...uncovered], [], 'Missing a case for ' + id)
    for (const preset of mode === 'edges' ? edges : guide.presets) {
      const theme = id.endsWith('100e') && preset.name === '挑战' ? 'aurora' : undefined
      const { project, prompt } = await api('/api/templates/' + id + '/remix', 'POST', {
        name: id.slice(-4) + ' · ' + preset.name, tuning: preset.values, theme, source_revision: tuning.source_revision,
      })
      assert.equal(prompt, '')
      const endpoint = '/api/projects/' + project.id
      const state = await api(endpoint + '/game-tuning')
      assert.deepEqual(Object.fromEntries(state.parameters.map(p => [p.id, p.value])), preset.values)
      const { report } = await api(endpoint + '/playtest-regression', 'POST', { expected_revision: state.current_revision })
      assert.equal(report.revision, state.current_revision)
      assert.equal(report.results.length, 6)
      for (const result of report.results) {
        const { name, device, status, detail, evidence } = result
        rows.push({ id, preset: preset.name, values: preset.values, revision: report.revision,
          theme, name, device, status, detail, report: evidence?.report_url })
        console.log(id.slice(-4), preset.name, name, device, status, detail)
      }
      await writeFile(path.join(output, 'regressions.json'), JSON.stringify(rows, null, 2))
      assert.deepEqual(await api(endpoint + '/runs'), [])
    }
  }
  assert.equal(rows.length, mode === 'edges' ? 48 : 54)
  assert.deepEqual(rows.filter(row => row.status !== 'passed'), [])
}

async function openGameFrame(frame) {
  const { send, evaluate, waitFor } = browser
  await waitFor(`!!document.querySelector('${frame}')`)
  const frameUrl = await evaluate(`document.querySelector('${frame}').src`)
  assert.notEqual(new URL(frameUrl).origin, base)
  const gameFrame = candidate => candidate.url === frameUrl || candidate.url.split('#')[0] === frameUrl.split('#')[0]
  for (let attempt = 0; attempt < 80; attempt++) {
    const { frameTree } = await send('Page.getFrameTree')
    let found = frameTree.childFrames?.find(({ frame }) => gameFrame(frame))?.frame
    let session
    if (!found) {
      const { targetInfos } = await send('Target.getTargets')
      const target = targetInfos.find(info => info.type === 'iframe' && gameFrame(info))
      if (target) {
        session = (await send('Target.attachToTarget', { targetId: target.targetId, flatten: true })).sessionId
        found = (await send('Page.getFrameTree', {}, session)).frameTree.frame
      }
    }
    if (found) {
      const { executionContextId } = await send('Page.createIsolatedWorld',
        { frameId: found.id, worldName: 'game-tuning-acceptance' }, session)
      const inspect = async expression => {
        const reply = await send('Runtime.evaluate', { expression, contextId: executionContextId, returnByValue: true }, session)
        assert.equal(reply.exceptionDetails, undefined, JSON.stringify(reply.exceptionDetails))
        return reply.result.value
      }
      for (let trial = 0; trial < 80; trial++) {
        if (await inspect('!!document.querySelector("#start, #right")')) return inspect
        await sleep(100)
      }
      throw Error('Game controls did not render')
    }
    await sleep(100)
  }
  throw Error('Game iframe did not load')
}

async function pressGame(frame, inspect, selector, touch = false) {
  const { send, evaluate } = browser
  const outer = await evaluate(`(() => { const el = document.querySelector('${frame}');
    el.scrollIntoView({ block: 'center', behavior: 'instant' }); const r = el.getBoundingClientRect();
    return { x: r.left + el.clientLeft, y: r.top + el.clientTop }; })()`)
  const inner = await inspect(`(() => { const el = document.querySelector('${selector}');
    if (!el) return null; el.scrollIntoView({ block: 'nearest', behavior: 'instant' }); const r = el.getBoundingClientRect();
    return { x: r.x + r.width / 2, y: r.y + r.height / 2 }; })()`)
  assert.ok(inner, 'Missing game control ' + selector)
  const point = { x: outer.x + inner.x, y: outer.y + inner.y, button: 'left', clickCount: 1 }
  if (touch) {
    await send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x: point.x, y: point.y, id: 1 }] })
    await send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] })
    await sleep(80)
    return
  }
  for (const type of ['mousePressed', 'mouseReleased']) await send('Input.dispatchMouseEvent', { type, ...point })
}

async function interactive() {
  assert.ok((await fetch(base)).ok, 'Build web first, or pass --web-dist pointing to a complete build')
  browser = await openBrowser({ executable, profile: path.join(output, 'edge'), height: 1000 })
  const { send, evaluate, waitFor, click } = browser
  const q = selector => 'document.querySelector(' + JSON.stringify(selector) + ')'
  const visible = selector => waitFor('!!' + q(selector) + '?.getClientRects().length', selector)
  const edit = (selector, value) => evaluate(`(() => {
    const el = ${q(selector)}
    const setter = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), 'value').set
    setter.call(el, ${JSON.stringify(value)})
    el.dispatchEvent(new Event(el.tagName === 'SELECT' ? 'change' : 'input', { bubbles:true }))
  })()`)
  const shot = async name => {
    await sleep(350)
    await browser.screenshot(path.join(output, name + '.png'))
  }
  const metrics = (mobile, width, height) => send('Emulation.setDeviceMetricsOverride', { mobile, width, height, deviceScaleFactor: 1 })
  const frame = '.template-preview iframe'
  const ready = '.live-template-options[aria-busy="false"]'
  const save = '.save-template-copy'
  const slider = id => '[data-tuning-id="' + id + '"]'
  const change = async (id, value) => {
    await edit(slider(id), value)
    await waitFor(q(slider(id)) + '?.valueAsNumber === ' + value)
    await visible(ready)
  }
  const repair = async (id, value, mobile = false) => {
    await visible('.tuning-check[data-status="unreachable"]')
    assert.ok(await evaluate(q(save) + '.disabled'))
    await click('[data-fix="' + id + '"]', mobile)
    await waitFor(q(slider(id)) + '?.valueAsNumber === ' + value)
    await visible(save + ':enabled')
    await visible('.tuning-check[data-status="won"]')
  }
  const checkWidth = async () => assert.ok(await evaluate(
    '[...document.querySelectorAll(".live-template,.live-template .modal-body,.live-template-options")].every(el => el.scrollWidth <= el.clientWidth + 1)'),
    'Horizontal overflow in the template dialog')
  const checkControls = async (inspect, size) => {
    await checkWidth()
    const bounds = await inspect(`(() => {
      const buttons = [...document.querySelectorAll('button')].filter(b => b.getClientRects().length)
      return { width: innerWidth, height: innerHeight, count: buttons.length,
        bottom: Math.ceil(Math.max(...buttons.map(b => b.getBoundingClientRect().bottom)) + scrollY),
        right: Math.ceil(Math.max(...buttons.map(b => b.getBoundingClientRect().right)) + scrollX) }
    })()`)
    console.log(size, bounds)
    assert.ok(bounds.count > 0 && bounds.bottom <= bounds.height && bounds.right <= bounds.width,
      size + ' needs a scroll to reach a control ' + JSON.stringify(bounds))
  }
  await send('Page.addScriptToEvaluateOnNewDocument', { source: `
    window.addEventListener('message', event => {
      if (window.dropTuningReply && event.data?.type === 'ruojing.tuning.result' &&
          event.data.id === 'gust_yield' && event.data.value === 2) {
        event.stopImmediatePropagation()
        window.droppedTuningReply = true
      }
    }, true)
  ` })
  await send('Page.navigate', { url: base + '/#/' })
  await waitFor('document.readyState === "complete"')
  await evaluate(`sessionStorage.setItem(${JSON.stringify('ruojing.session:' + base)}, ${JSON.stringify(token)});
    localStorage.setItem('ruojing.view','home');localStorage.setItem('ruojing.homeEngine','web');
    localStorage.setItem('ruojing.homeDimension','2d');localStorage.setItem('ruojing.homeQuality','high');`)
  await browser.reload()
  await visible('#home-idea')
  const before = (await api('/api/projects')).length
  const tower = '制作一个二次元风格的塔防游戏'
  const kits = '[aria-label="匹配的游戏组件"]'
  const tideline = 'button[aria-label="预览推荐《潮痕防线》"]'
  await edit('#home-idea', tower)
  await visible(kits)
  await visible(tideline)
  assert.ok(await evaluate(q(kits) + '.textContent.includes("队员档案")'))
  await shot('home-tideline-crew')
  const demo = '.game-component-demo-stage[data-status="ready"]'
  await click('button[aria-label="试用队员档案"]')
  await visible(demo + ' iframe[title="队员档案交互试用"]')
  await shot('home-crew-demo')
  await click('.game-component-demo [aria-label="关闭弹窗"]')
  await click('.skip-components')
  await visible('.restore-components')
  await visible(tideline)
  assert.equal(await evaluate(q('#home-idea') + '.value'), tower + '\n不使用内置组件。')
  assert.equal(await evaluate('!!' + q(kits)), false)
  await click('.restore-components')
  await visible(kits)
  assert.equal(await evaluate(q('#home-idea') + '.value'), tower)
  const harbor = '做一款星鲸冒险游戏，包含角色档案、技能栏和祝福三选一'
  const plans = 'performance.getEntriesByType("resource").filter(r => r.name.endsWith("/api/templates/creation-plan")).length'
  const requested = await evaluate(plans)
  await edit('#home-idea', harbor)
  await waitFor(plans + ' > ' + requested)
  await shot('home-free-creation')
  assert.equal(await evaluate('!!' + q(kits)), false)
  for (const extra of ['，需要规则仿真', '，桌面手机 A/B 路线']) {
    await edit('#home-idea', harbor + extra)
    await waitFor(q(kits) + '?.querySelectorAll("strong").length === 3')
  }
  await evaluate("localStorage.setItem('ruojing.homeQuality', 'medium')")
  await browser.reload()
  await visible('#home-idea')
  await edit('#home-idea', harbor)
  await waitFor(q(kits) + '?.querySelectorAll("strong").length === 3')
  assert.deepEqual(await evaluate('Array.from(' + q(kits) + '.querySelectorAll("strong"), el => el.textContent)'),
    ['角色档案与养成', '战斗状态与技能栏', '祝福与遗物三选一'])
  await shot('home-harbor-components')
  await click('button[aria-label="试用角色档案与养成"]')
  for (const title of ['角色档案与养成', '战斗状态与技能栏', '祝福与遗物三选一']) {
    await visible(demo + ' iframe[title="' + title + '交互试用"]')
    if (title !== '祝福与遗物三选一') await click('button[aria-label="下一个组件"]')
  }
  await shot('home-harbor-demo')
  await click('.game-component-demo [aria-label="关闭弹窗"]')
  assert.equal((await api('/api/projects')).length, before)
  const suggestion = '驾驶纸飞机在四条航道间左右切换，避开树木，吃上升气流。'
  await edit('#home-idea', suggestion)
  await visible('.choose-template')
  await click('.choose-template')
  await visible('.use-original')
  assert.ok((await evaluate(q('#home-idea') + '.value')).includes(ids[0]))
  await shot('home-choice')
  await click('button[aria-label="预览推荐《纸翼穿林》"]')
  await visible(save + ':enabled')
  await click('.live-template .template-editor summary')
  const draftInput = '.live-template .template-editor textarea'
  assert.equal(await evaluate(q(draftInput) + '.value'), '')
  await click('.use-home-request')
  assert.equal(await evaluate(q(draftInput) + '.value'), suggestion)
  assert.equal(await evaluate('!!' + q('.use-home-request')), false)
  await click('.live-template [aria-label="关闭弹窗"]')
  await click('.use-original')
  await waitFor(q('#home-idea') + '.value.startsWith("从零")')
  await click('.restore-request')
  assert.equal(await evaluate(q('#home-idea') + '.value'), suggestion)
  await edit('#home-idea', '不要用《冰湖滑行》')
  await sleep(450)
  assert.equal(await evaluate('!!' + q('.template-suggestions')), false)
  await edit('#home-idea', '请基于内置模板《风渠守护》换成太空主题，保留原有操作和胜负规则。')
  await visible('.use-original')
  await click('button[aria-label="预览推荐《风渠守护》"]')
  await visible(ready)
  await checkWidth()
  await change('surge', 1)
  assert.ok(await evaluate(q('.tuning-check') + '.textContent.includes("至少需要 6 点屏障")'))
  await shot('wind-unreachable')
  assert.ok(await evaluate(`(() => {
    const { left, top, width, height } = document.querySelector('.live-template').getBoundingClientRect()
    return [.25, .5, .75].every(x => [.25, .5, .75].every(y =>
      document.elementFromPoint(left + width*x, top + height*y)?.closest('.live-template')))
  })()`), 'Home cards must stay behind the template preview')
  await repair('shield_limit', 6)
  assert.equal(await evaluate(q(slider('surge')) + '.valueAsNumber'), 1)
  await change('shield_limit', 8)
  await change('surge', -1)
  await visible('.tuning-weak-win')
  await visible(save + ':enabled')
  await metrics(false, 1366, 768)
  const wind = await openGameFrame(frame)
  await pressGame(frame, wind, '#start')
  await checkControls(wind, 'wind laptop')
  for (let wave = 0; wave < 3; wave++) await pressGame(frame, wind, '#open-sluice')
  assert.equal(await wind('document.querySelector("main").dataset.phase'), 'won')
  await shot('wind-no-fans')
  await metrics(false, 1440, 1000)
  await click('.live-template [aria-label="关闭弹窗"]')
  await send('Page.navigate', { url: base + '/#/templates' })
  const play = name => 'button[aria-label="试玩模板「' + name + '」"]'
  await visible(play('纸翼穿林'))
  await click(play('花房管线'))
  await visible(frame)
  assert.equal(await evaluate('!!' + q('.live-template-options')), false)
  await click('.template-modal .modal-footer .primary')
  await visible('.template-remix')
  assert.equal(await evaluate(q('.template-remix input') + '.value'), '花房管线 · 新作品')
  await click('.template-modal [aria-label="关闭弹窗"]')
  await click('.tunable-filter')
  await waitFor('document.querySelectorAll(".templates-page-grid .template-card").length === 3')
  await shot('tunable-library')
  await click(play('纸翼穿林'))
  await visible(ready)
  await change('route_length', 4)
  await change('lift_goal', 6)
  await repair('lift_goal', 4)
  // Simulate one missing reply. The editor must not save settings the game did not confirm.
  await evaluate('window.dropTuningReply = true')
  await edit(slider('gust_yield'), 2)
  await waitFor('window.droppedTuningReply === true')
  await visible('.live-template .tuning-error')
  assert.ok(await evaluate(q(save) + '.disabled'))
  await evaluate('window.dropTuningReply = false')
  await click('.live-template .template-action-row button')
  await visible(save + ':enabled')
  assert.equal(await evaluate(q(slider('gust_yield')) + '.valueAsNumber'), 1)
  assert.equal(await evaluate(q(slider('route_length')) + '.valueAsNumber'), 4)
  assert.equal(await evaluate('!!' + q('.live-template .tuning-error')), false)
  await metrics(false, 1366, 768)
  const paper = await openGameFrame(frame)
  await pressGame(frame, paper, '#start')
  await checkControls(paper, 'paper laptop')
  await click('.live-template [aria-label="关闭弹窗"]')
  await metrics(true, 390, 844)
  await send('Emulation.setTouchEmulationEnabled', { enabled: true, maxTouchPoints: 5 })
  await sleep(220)
  await click(play('冰湖滑行'), true)
  await visible(ready)
  await checkWidth()
  await click('.tuning-presets button:nth-child(3)', true)
  await waitFor(q(slider('slide_limit')) + '.valueAsNumber === 4')
  await visible(ready)
  await change('slide_limit', 3)
  assert.ok(await evaluate(q('.tuning-check') + '.textContent.includes("至少需要 4 步滑行额度")'))
  await repair('slide_limit', 4, true)
  const checkTheme = async theme => {
    const firstUrl = await evaluate(q(frame) + '.src')
    await edit('.live-themes select', theme)
    await waitFor(q(frame) + '?.src !== ' + JSON.stringify(firstUrl))
    await visible(save + ':enabled')
    const inspect = await openGameFrame(frame)
    assert.equal(await evaluate(q(slider('slide_limit')) + '.valueAsNumber'), 4)
    assert.ok((await inspect('document.querySelector("#hud").textContent')).includes('/ 4'))
    assert.equal(await inspect('getComputedStyle(document.body).backgroundColor'), theme ? 'rgb(17, 21, 47)' : 'rgb(220, 234, 240)')
    return inspect
  }
  await checkTheme('aurora')
  await checkTheme('')
  const inspect = await checkTheme('aurora')
  await shot('ice-mobile-settings')
  await pressGame(frame, inspect, '#start', true)
  for (const id of ['right', 'down', 'right', 'up']) await pressGame(frame, inspect, '#' + id, true)
  assert.equal(await inspect('document.querySelector("main").dataset.phase'), 'won')
  await pressGame(frame, inspect, '#restart', true)
  assert.equal(await inspect('document.querySelector("main").dataset.phase'), 'playing')
  await checkControls(inspect, 'ice mobile')
  await shot('ice-mobile-play')
  await send('Emulation.setTouchEmulationEnabled', { enabled: false })
  await metrics(false, 1366, 768)
  await checkControls(inspect, 'ice laptop')
  await shot('ice-laptop')
  await metrics(false, 1440, 1000)
  await checkControls(inspect, 'ice desktop')
  await shot('ice-aurora')
  await edit('.live-template .template-editor input', '极光版 · 试玩验收')
  assert.equal((await api('/api/projects')).length, before)
  await click(save + ':enabled')
  await visible('iframe.play-frame')
  const projects = await api('/api/projects')
  assert.equal(projects.length, before + 1)
  const project = projects.find(p => p.name === '极光版 · 试玩验收')
  assert.ok(project)
  assert.ok(!project.description.includes('14 步'))
  const endpoint = '/api/projects/' + project.id
  const saved = await api(endpoint + '/game-tuning')
  assert.equal(saved.parameters.find(p => p.id === 'slide_limit').value, 4)
  assert.equal(saved.parameters.find(p => p.id === 'wall_cost').value, 1)
  assert.deepEqual(await api(endpoint + '/runs'), [])
  const source = await api('/api/templates/' + ids[2] + '/preview')
  assert.equal(source.tuning.parameters[0].value, 14)
  const playFrame = await openGameFrame('iframe.play-frame')
  assert.equal(await playFrame('getComputedStyle(document.body).backgroundColor'), 'rgb(17, 21, 47)')
  await pressGame('iframe.play-frame', playFrame, '#start')
  await pressGame('iframe.play-frame', playFrame, '#right')
  assert.ok(await playFrame('document.querySelector(".skater").naturalWidth > 0'))
  await shot('ice-saved')
  await click('.panel-toolbar button[aria-expanded]')
  await visible('.game-tuning-panel ' + slider('slide_limit') + ':enabled')
  await edit(slider('slide_limit'), 3)
  await visible('.game-tuning-panel[aria-busy="false"] [data-status="unreachable"]')
  assert.ok(await evaluate(q('.game-tuning-panel button.primary') + '.disabled'))
  await shot('project-guard')
  await click('[data-fix="slide_limit"]')
  await visible('.game-tuning-panel[aria-busy="false"] [data-status="won"]')
  await send('Page.navigate', { url: base + '/#/templates' })
  await visible(play('纸翼穿林'))
  await click(play('纸翼穿林'))
  await visible(save + ':enabled')
  await click('.tuning-presets button:nth-child(1)')
  await visible(save + ':enabled')
  await edit('.live-template .template-editor input', '纸翼 · 草稿验收')
  await click('.live-template .template-editor summary')
  const changes = '在第二关增加黄昏的天空，保留第一关的航线。'
  await edit('.live-template .template-editor textarea', changes)
  await click(save + ':enabled')
  await waitFor(`[...document.querySelectorAll('textarea')].some(t => t.value.includes(${JSON.stringify(changes)})) && !document.querySelector('.live-template')`)
  const draft = (await api('/api/projects')).find(p => p.name === '纸翼 · 草稿验收')
  assert.ok(draft)
  assert.deepEqual(await api('/api/projects/' + draft.id + '/runs'), [])
  assert.equal((await api('/api/projects/' + draft.id + '/game-tuning')).parameters.find(p => p.id === 'route_length').value, 5)
  await shot('paper-draft')
  assert.deepEqual(browser.errors, [])
  await writeFile(path.join(output, 'ui.json'), JSON.stringify({
    passed: true, project: project.id, draft_project: draft.id, model_tasks: 0, preset: '挑战', theme: 'aurora',
    sizes: ['390×844', '1366×768', '1440×1000'], acknowledgement_recovery: true, weak_wind_won: true,
  }, null, 2))
  console.log('Home suggestions, ordinary preview, repairs, touch, theme, independent copy, project guard and unsent draft passed')
}

try {
  let ready
  for (let attempt = 0; attempt < 200; attempt++) {
    try { if ((await fetch(base + '/api/health')).ok) { ready = true; break } } catch { /* wait for bind */ }
    if (core.exitCode !== null) break
    await sleep(150)
  }
  assert.ok(ready, log)
  console.log('Acceptance output', output)
  assert.ok(['matrix', 'edges', 'ui', 'all'].includes(mode))
  if (mode !== 'ui') await matrix()
  if (mode === 'all' || mode === 'ui') await interactive()
} catch (error) {
  if (browser) await browser.screenshot(path.join(output, 'failure.png')).catch(() => {})
  throw error
} finally {
  await browser?.close()
  if (core.exitCode === null && core.signalCode === null) {
    const exited = once(core, 'exit')
    core.kill()
    await exited
  }
}
