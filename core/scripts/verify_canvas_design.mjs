// Verify canvas design and production in a real browser using the built UI and isolated storage.
// Run after `npm --prefix web run build`: node core/scripts/verify_canvas_design.mjs [Chromium path]
import { createNode, emptyDoc } from '../../web/src/canvas.ts'
import assert from 'node:assert/strict'
import { spawn, spawnSync } from 'node:child_process'
import { access, cp, mkdir, readFile, writeFile } from 'node:fs/promises'
import { randomUUID } from 'node:crypto'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', 'canvas-design-' + Date.now())
await mkdir(output, { recursive: true })
// Keep lazy-loaded chunks stable even if another workspace task rebuilds web/dist.
const webDist = path.join(output, 'web')
await cp(path.join(root, 'web/dist'), webDist, { recursive: true })
const port = await new Promise((resolve) => {
  const server = createServer()
  server.listen(0, '127.0.0.1', () => {
    const value = server.address().port
    server.close(() => resolve(value))
  })
})
const base = `http://127.0.0.1:${port}`
const token = randomUUID()
const live = !!process.env.RUOJING_DESIGN_ACCEPTANCE_KEY
if (live && (!process.env.RUOJING_DESIGN_ACCEPTANCE_URL || !process.env.RUOJING_DESIGN_ACCEPTANCE_MODEL))
  throw Error('Live acceptance requires both the provider URL and model.')
const env = {
  ...process.env,
  RUOJING_HOME: path.join(output, 'data'),
  RUOJING_AUTH_TOKEN: token,
  RUOJING_CREATOR_ORIGINS: base,
  RUOJING_WEB_DIST: webDist,
  PYTHONIOENCODING: 'utf-8'
}
delete env.RUOJING_CREATOR_HOSTS
delete env.RUOJING_DESIGN_ACCEPTANCE_KEY
const child = spawn(
  process.env.RUOJING_PYTHON || 'python',
  live
    ? ['-B', '-m', 'uvicorn', 'ruojing.app:app', '--host', '127.0.0.1', '--port', String(port)]
    : ['-B', 'scripts/serve_canvas_creation_acceptance.py', '--port', String(port)],
  { cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] }
)
let log = '',
  browser
child.stdout.on('data', (chunk) => {
  log += chunk.toString()
})
child.stderr.on('data', (chunk) => {
  log += chunk.toString()
})
const call = async (method, endpoint, body) => {
  const response = await fetch(base + endpoint, {
    method,
    headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
    body: body && JSON.stringify(body)
  })
  if (!response.ok)
    throw Error(`${method} ${endpoint}: ${endpoint === '/api/settings' ? response.status : await response.text()}`)
  return response.json()
}
try {
  for (let i = 0; i < 100; i++) {
    try {
      if ((await fetch(base + '/api/health')).ok) break
    } catch {}
    if (child.exitCode !== null) throw Error(log)
    await sleep(100)
  }
  browser = await openBrowser({
    executable: process.argv[2] || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    profile: path.join(output, 'browser'),
    width: 1600,
    height: 1050
  })
  const { evaluate, waitFor, send, screenshot, click } = browser
  if (live)
    await call('PUT', '/api/settings', {
      llm: {
        base_url: process.env.RUOJING_DESIGN_ACCEPTANCE_URL,
        model: process.env.RUOJING_DESIGN_ACCEPTANCE_MODEL,
        api_key: process.env.RUOJING_DESIGN_ACCEPTANCE_KEY,
        reasoning_effort: 'max'
      },
      creation: { mode: 'expert', quality: 'low' }
    })
  await call('PUT', '/api/settings', { appearance: { theme: 'system' } })
  const project = await call('POST', '/api/projects', { name: '港口的来信', engine: 'web', dimension: '2d' })
  const endpoint = '/api/projects/' + project.id
  const art = (await readFile(path.join(root, 'web/public/mascot.webp'))).toString('base64')
  const portrait = await call('POST', endpoint + '/uploads', { name: '领航员立绘.webp', data: art })
  const scene = await call('POST', endpoint + '/uploads', {
    name: '港口场景.webp',
    data: (await readFile(path.join(root, 'web/public/star-spirit-night.webp'))).toString('base64')
  })
  const make = (type, name, x, y, data = {}) => {
    const n = createNode(type, x, y, name)
    Object.assign(n.data, data)
    return n
  }
  const a = make('image', '立绘', 0, 0, { asset_id: portrait.id }),
    b = make('image', '场景图', 0, 520, { asset_id: scene.id })
  const hero = make('entity', '领航员', 440, 0),
    level = make('level', '港口', 440, 520, { location: { x: 50, y: 50, quest_id: null } })
  const game = make('game', '港口调查', 850, 200, {
    summary:
      '制作可在浏览器交互的中文港口调查小样，index.html 作入口。玩家用界面收信（按钮 id=letter），访问港口，反复拾取一把钥匙（按钮 id=key，每次加一），进入灯塔密室（按钮 id=vault，钥匙不足时禁用或隐藏）。展示连入的港口场景和信使立绘。采用任务线定义的触发条件。',
    goal: '成功打开灯塔密室后显示「密室已开启」并获胜。'
  })
  await call('PUT', endpoint + '/canvas', {
    doc: { ...emptyDoc(), nodes: [a, b, hero, level, game], viewport: { x: 140, y: 85, zoom: 0.76 } }
  })
  await send('Page.addScriptToEvaluateOnNewDocument', {
    source: `if (location.origin === ${JSON.stringify(base)}) { sessionStorage.setItem('ruojing.session:'+location.origin,${JSON.stringify(token)});localStorage.setItem('ruojing.view','canvas');localStorage.setItem('ruojing.lastProject',${JSON.stringify(project.id)}) }`
  })
  await send('Page.navigate', { url: base })
  const ready = () => waitFor("document.querySelectorAll('.cv-node').length >= 5")
  await ready()
  async function reloadReady() {
    const before = await evaluate('performance.timeOrigin')
    await send('Page.reload')
    await waitFor(`performance.timeOrigin !== ${before} && !!document.querySelector('.cv-game')`)
    await ready()
  }
  const point = (selector) =>
    evaluate(
      `(()=>{const r=document.querySelector(${JSON.stringify(selector)}).getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2}})()`
    )
  async function connect(from, to) {
    const start = await point('[data-port-out="' + from.id + '"] .cv-dot'),
      end = await point('[data-port-in="' + to.id + '"] .cv-dot')
    await send('Input.dispatchMouseEvent', {
      type: 'mousePressed',
      button: 'left',
      buttons: 1,
      clickCount: 1,
      ...start
    })
    await send('Input.dispatchMouseEvent', { type: 'mouseMoved', buttons: 1, ...end })
    await send('Input.dispatchMouseEvent', { type: 'mouseReleased', button: 'left', ...end })
  }
  await connect(a, hero)
  await connect(b, level)
  await connect(hero, game)
  await connect(level, game)
  const saved = async () => (await call('GET', endpoint + '/canvas')).doc
  for (let i = 0; i < 60 && (await saved()).edges.length < 4; i++) await sleep(100)
  assert.deepEqual(
    (await saved()).edges.map((e) => [e.from, e.to]),
    [
      [a.id, hero.id],
      [b.id, level.id],
      [hero.id, game.id],
      [level.id, game.id]
    ]
  )
  await reloadReady()
  const openDialog = async (title) => {
    await waitFor(
      `[...document.querySelectorAll('.cv-workspace-actions button')].some(b=>b.textContent.trim()===${JSON.stringify(title)})`
    )
    await evaluate(
      `[...document.querySelectorAll('.cv-workspace-actions button')].find(b=>b.textContent.trim()===${JSON.stringify(title)}).click()`
    )
    await waitFor(`document.querySelector('.modal-title')?.textContent===${JSON.stringify(title)}`)
  }
  const byText = (text) =>
    evaluate(
      `[...document.querySelectorAll('.cv-design-dialog button')].find(b=>b.textContent.trim()===${JSON.stringify(text)}).click()`
    )
  async function field(label, value) {
    const selector = `[...document.querySelectorAll('.cv-design-dialog input,.cv-design-dialog select,.cv-design-dialog textarea')].find(e=>e.getAttribute('aria-label')===${JSON.stringify(label)} || e.labels?.[0]?.firstChild.textContent===${JSON.stringify(label)})`
    const tag = await evaluate(
      `(()=>{const e=${selector};e.focus();if(e.tagName!=='SELECT')e.select();return e.tagName})()`
    )
    if (tag === 'SELECT')
      await evaluate(
        `(()=>{const e=${selector};e.value=${JSON.stringify(value)};e.dispatchEvent(new Event('change',{bubbles:true}))})()`
      )
    else {
      await send('Input.insertText', { text: value })
      await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Tab', code: 'Tab', windowsVirtualKeyCode: 9 })
      await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Tab', code: 'Tab', windowsVirtualKeyCode: 9 })
    }
  }
  const closeDialog = () => evaluate("document.querySelector('.cv-design-dialog [aria-label=关闭弹窗]').click()")
  const openCharacter = (name) => evaluate(`[...document.querySelectorAll('.cv-cast-card')].find(b=>b.getAttribute('aria-label')===${JSON.stringify('查看角色档案：' + name)}).click()`)
  const untilSaved = async (predicate) => {
    for (let i = 0; i < 100; i++) {
      const d = await saved()
      if (predicate(d)) return d
      await sleep(100)
    }
    throw Error('canvas design edit did not persist')
  }
  await openDialog('角色与关系')
  await field('从画布添加角色', hero.id)
  await field('身份', '信使')
  await field('动机', '寻找灯塔的钥匙')
  await byText('返回卡册')
  await byText('新建角色')
  await field('角色名称', '守塔人')
  await field('定位', 'deuteragonist')
  await byText('查看角色关系')
  await field('关系对象', hero.id)
  await field('关系名称', '盟友')
  await byText('添加关系')
  await field('关系网中心角色', hero.id)
  await field('关系对象', level.id)
  await field('关系名称', '故乡')
  await byText('添加关系')
  await byText('查看档案')
  await byText('编辑档案')
  await field('角色名称', '港口信使')
  await byText('查看角色关系')
  await waitFor("document.querySelector('.cv-cast-links')?.textContent.includes('港口信使') && document.querySelector('.cv-cast-links')?.textContent.includes('盟友')")
  await untilSaved((d) => d.nodes.some((n) => n.name === '港口信使' && n.data.character?.portrait === a.id))
  await closeDialog()
  await reloadReady()
  await openDialog('角色与关系')
  await waitFor("document.querySelector('.cv-cast-card img')?.naturalWidth>0")
  await screenshot(path.join(output, 'character-gallery.png'))
  await field('搜索角色设定', '钥匙')
  assert.equal(await evaluate("document.querySelectorAll('.cv-cast-card').length"), 1)
  await openCharacter('港口信使')
  assert.ok(await evaluate("document.querySelector('.cv-cast-profile dl')?.textContent.includes('寻找灯塔的钥匙')"))
  await screenshot(path.join(output, 'character-cards.png'))
  await byText('查看角色关系')
  await waitFor("document.querySelector('.cv-cast-links')?.textContent.includes('守塔人')")
  await evaluate("document.querySelector('[aria-label=\"打开地图地点：港口\"]').click()")
  await waitFor("document.querySelector('.modal-title')?.textContent==='世界设计' && [...document.querySelectorAll('.design-content input')].some(el=>el.value==='港口')")
  await evaluate("document.querySelectorAll('.design-sidebar nav button').forEach(b=>{if(b.textContent==='关系网')b.click()})")
  await field('关系网中心角色', hero.id)
  await evaluate("document.querySelector('[aria-label=\"修改关系：盟友\"]').click()")
  await field('新的关系名称', '搭档')
  await byText('保存')
  await untilSaved(d => d.nodes.some(n => n.name === '守塔人' && n.data.character?.relations.some(r => r.target === hero.id && r.label === '搭档')))
  await screenshot(path.join(output, 'character-relations.png'))
  await closeDialog()
  console.log(
    'PASS: two character cards share names with their relationship graph; portrait, motivation and ally persist across reload'
  )
  await openDialog('剧情任务线')
  async function addQuest(lane, name, when, then) {
    await evaluate(`document.querySelector('[aria-label="新建${lane}任务"]').click()`)
    await field('任务名称', name)
    await field('触发条件', when)
    await field('任务结果', then)
  }
  await addQuest('主线', '收到来信', '玩家点击收信', '开放两条支线')
  await addQuest('支线', '收集钥匙', '拿到来信', '取得一把钥匙')
  await addQuest('支线', '访问港口', '拿到来信', '看到航线')
  await addQuest('隐藏', '灯塔密室', '持有一把钥匙', '打开密室')
  const story = await untilSaved((d) => d.nodes.some((n) => n.data.when === '持有一把钥匙'))
  const taskId = (name) => story.nodes.find((n) => n.name === name).id
  const selectQuest = (name) =>
    evaluate(
      `[...document.querySelectorAll('.cv-quest-lanes .cv-design-card')].find(b=>b.firstChild.textContent===${JSON.stringify(name)}).click()`
    )
  async function next(name) {
    await field('后续任务', taskId(name))
    await byText('连接后续任务')
  }
  await selectQuest('收到来信')
  await next('收集钥匙')
  await next('访问港口')
  await evaluate("document.querySelector('.cv-quest-game input').click()")
  await selectQuest('收集钥匙')
  await next('灯塔密室')
  await untilSaved((d) => d.nodes.find((n) => n.name === '收集钥匙')?.data.quest.next.length === 1)
  await closeDialog()
  await reloadReady()
  await openDialog('剧情任务线')
  assert.equal(await evaluate("document.querySelectorAll('.cv-quest-lanes .cv-design-card').length"), 4)
  await field('搜索任务或地点', '灯塔密室')
  await waitFor("document.querySelector('.design-quest-results')?.textContent.includes('匹配 1 个任务')")
  await field('筛选制作进度', 'implemented')
  await waitFor("document.querySelector('.design-quest-results')?.textContent.includes('没有匹配的任务')")
  await byText('清除筛选')
  await waitFor("!document.querySelector('.design-quest-results')")
  await selectQuest('收到来信')
  assert.equal(await evaluate("document.querySelectorAll('.cv-design-link').length"), 2)
  await selectQuest('灯塔密室')
  assert.equal(
    await evaluate("document.querySelector('.cv-design-dialog label:has(textarea) textarea').value"),
    '持有一把钥匙'
  )
  await evaluate("Promise.all(document.querySelector('.cv-design-dialog').getAnimations().map(a=>a.finished))")
  await screenshot(path.join(output, 'quest-lines.png'))
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value: 'dark' }] })
  await waitFor(
    "document.documentElement.dataset.theme==='dark' && document.querySelector('.cv-design-dialog').getBoundingClientRect().width<=innerWidth"
  )
  assert.ok(
    await evaluate(
      "document.querySelector('.cv-design-dialog .modal-body').scrollWidth<=document.querySelector('.cv-design-dialog .modal-body').clientWidth+1"
    )
  )
  await evaluate("Promise.all(document.querySelector('.cv-design-dialog').getAnimations({subtree:true}).filter(a=>a.effect.getTiming().iterations!==Infinity).map(a=>a.finished.catch(()=>{})))")
  await screenshot(path.join(output, 'quest-mobile-dark.png'))
  await send('Emulation.setDeviceMetricsOverride', {
    width: 1600,
    height: 1050,
    deviceScaleFactor: 1,
    mobile: false
  })
  await send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value: 'light' }] })

  await closeDialog()
  console.log('PASS: main, side and hidden story lanes, two forks and unlock condition survived reload')
  // 从卡片连接点拖线：落在泳道空白处新建后续任务，落在另一张卡片上接为后续任务。
  await openDialog('剧情任务线')
  const rectOf = (selector) =>
    evaluate(`(()=>{const r=document.querySelector(${JSON.stringify(selector)}).getBoundingClientRect();return {x:r.left+r.width/2,y:r.top+r.height/2,left:r.left,top:r.top}})()`)
  const dragMouse = async (from, to) => {
    await send('Input.dispatchMouseEvent', { type: 'mousePressed', x: from.x, y: from.y, button: 'left', clickCount: 1 })
    for (let i = 1; i <= 12; i++)
      await send('Input.dispatchMouseEvent', {
        type: 'mouseMoved',
        x: from.x + ((to.x - from.x) * i) / 12,
        y: from.y + ((to.y - from.y) * i) / 12,
        button: 'left'
      })
    await send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: to.x, y: to.y, button: 'left', clickCount: 1 })
  }
  const portOf = (name) => `[aria-label="为「${name}」新建后续任务"]`
  const hiddenLane = await rectOf('.cv-quest-lane[data-lane="hidden"]')
  const board = await rectOf('.cv-quest-board')
  await dragMouse(await rectOf(portOf('访问港口')), { x: board.left + 118 + 90, y: hiddenLane.y })
  let dragged = await untilSaved((d) => {
    const created = d.nodes.find((n) => n.name === '新隐藏任务')
    return created?.data.quest?.lane === 'hidden' && d.nodes.find((n) => n.name === '访问港口').data.quest.next.includes(created.id)
  })
  assert.equal(await evaluate("document.querySelector('.cv-quest-card[aria-pressed=true] strong').textContent"), '新隐藏任务')
  const visitId = dragged.nodes.find((n) => n.name === '访问港口').id
  await waitFor(`!!document.querySelector(${JSON.stringify(portOf('收集钥匙'))})`)
  const visitCard = await evaluate(
    `(()=>{const b=[...document.querySelectorAll('.cv-quest-card')].find(b=>b.firstChild.textContent==='访问港口').getBoundingClientRect();return {x:b.left+b.width/2,y:b.top+b.height/2}})()`
  )
  await dragMouse(await rectOf(portOf('收集钥匙')), visitCard)
  dragged = await untilSaved((d) => d.nodes.find((n) => n.name === '收集钥匙').data.quest.next.includes(visitId))
  assert.deepEqual(
    dragged.nodes.find((n) => n.name === '收集钥匙').data.quest.next.length,
    2,
    'dragging onto an existing card adds exactly one successor'
  )
  await screenshot(path.join(output, 'quest-drag.png'))
  await closeDialog()
  console.log('PASS: dragged a quest port onto an empty lane to create a hidden successor and onto a card to link it')
  await openDialog('剧情任务线')
  await selectQuest('灯塔密室')
  await byText('请 AI 修改')
  async function requestDesignEdit(instruction, before, after) {
    await waitFor("!!document.querySelector('.cv-instruction')")
    await evaluate(
      "document.querySelector('.cv-instruction').focus();document.querySelector('.cv-instruction').select()"
    )
    await send('Input.insertText', { text: instruction })
    await evaluate(
      "[...document.querySelectorAll('.cv-side button')].find(b=>b.textContent.trim()==='生成修改建议').click()"
    )
    await waitFor(
      "!!document.querySelector('.cv-proposal ins') || !!document.querySelector('.cv-ai-failures')",
      'AI response',
      200000
    )
    const changes = await evaluate(
      "document.querySelector('.cv-proposal .cv-diff')?.textContent ?? document.querySelector('.cv-ai-failures')?.textContent"
    )
    assert.ok(changes.includes(before) && changes.includes(after), changes)
  }
  const proposedCondition = '持有两把钥匙'
  for (const accept of [false, true]) {
    await requestDesignEdit(
      '只把所选任务的触发条件 when 精确改为「持有两把钥匙」。保留任务名称、结果与其他字段。',
      '持有一把钥匙',
      proposedCondition
    )
    assert.equal((await saved()).nodes.find((n) => n.name === '灯塔密室').data.when, '持有一把钥匙')
    if (accept) await screenshot(path.join(output, 'ai-design-diff.png'))
    await evaluate(
      `[...document.querySelectorAll('.cv-proposal-actions button')].find(b=>b.textContent.includes('${accept ? '采纳到画布' : '放弃剩余建议'}')).click()`
    )
    await waitFor("!document.querySelector('.cv-proposal')")
  }
  await untilSaved((d) => d.nodes.find((n) => n.name === '灯塔密室')?.data.when === proposedCondition)

  await openDialog('角色与关系')
  await openCharacter('港口信使')
  await byText('请 AI 修改')
  await requestDesignEdit('只将角色身份改为「领航员」，保留立绘、动机与关系。', '信使', '领航员')
  await evaluate("document.querySelector('.cv-proposal-actions .primary').click()")
  await untilSaved((d) =>
    d.nodes.some(
      (n) => n.id === hero.id && n.data.character.identity === '领航员' && n.data.character.portrait === a.id
    )
  )
  console.log('PASS: role identity changed through the design assistant while the portrait remained bound')
  // Fit the game node back into view after opening the AI sidebar on a quest node.
  await evaluate("document.querySelector('button[aria-label=适配视图]').click()")
  await waitFor("!!document.querySelector('.cv-game-start')")
  const downloads = path.join(output, 'downloads')
  await mkdir(downloads)
  await send('Browser.setDownloadBehavior', { behavior: 'allow', downloadPath: downloads })
  await evaluate("document.querySelector('.cv-design-download').click()")
  const archive = path.join(downloads, game.name + '-设计包.zip')
  for (let i = 0; i < 100; i++) {
    try {
      await access(archive)
      break
    } catch {
      await sleep(100)
    }
  }
  await access(archive)
  await evaluate(
    `(()=>{const original=window.fetch;window.fetch=async(...args)=>{const response=await original(...args);if(String(args[0]).endsWith('/runs') && args[1]?.method==='POST')window.gameSubmission={body:JSON.parse(args[1].body),status:response.status,id:(await response.clone().json()).id};return response}})()`
  )
  await evaluate("document.querySelector('.cv-game-start').click()")
  await waitFor('!!window.gameSubmission', 'game-node submission')
  const { body, status } = await evaluate('window.gameSubmission')
  assert.ok(status >= 200 && status < 300, 'production API accepted canvas request: ' + status)
  for (const detail of ['[隐藏] 灯塔密室', '持有两把钥匙', '后续：收集钥匙、访问港口'])
    assert.ok(body.prompt.includes(detail), detail)
  assert.deepEqual(body.attachments.map((x) => x.ref).sort(), [portrait.id, scene.id].sort())
  for (const use of ['立绘 → 港口信使', '场景图 → 港口', '港口信使 → 港口调查', '港口 → 港口调查'])
    assert.ok(body.prompt.includes(use), use)
  console.log('PASS: dragged both material routes, reloaded and submitted both assets and design purposes')
  const manifestPath = path.join(output, 'submitted-prompt.txt')
  await writeFile(manifestPath, body.prompt, 'utf8')
  const check = spawnSync(
    process.env.RUOJING_PYTHON || 'python',
    [
      '-c',
      [
        'import json, sys, zipfile',
        'from pathlib import Path',
        'archive, prompt, portrait, scene = sys.argv[1:]',
        'with zipfile.ZipFile(archive) as z:',
        '    assert z.read("设计说明.md").decode() == Path(prompt).read_text(encoding="utf8")',
        '    design = json.loads(z.read("design.json"))',
        '    assert {a["id"] for a in design["assets"]} == {portrait,scene}',
        '    assert all(z.read(a["file"])[8:12]==b"WEBP" for a in design["assets"])',
        '    assert any(n["name"]=="灯塔密室" and n["data"]["when"]=="持有两把钥匙" for n in design["nodes"])'
      ].join('\n'),
      archive,
      manifestPath,
      portrait.id,
      scene.id
    ],
    { encoding: 'utf8', windowsHide: true }
  )
  assert.equal(check.status, 0, check.stderr)
  console.log(
    'PASS: declined and accepted AI edits, then opened a ZIP containing the production prompt and both image files'
  )
  console.log(output)
  if (live) {
    const deadline = Date.now() + 60 * 60_000
    const rid = await evaluate('window.gameSubmission.id')
    console.log('Live run:', rid)
    let run,
      resumes = 0
    do {
      await sleep(2000)
      run = await call('GET', '/api/runs/' + rid)
      if (run.status === 'interrupted' && resumes < 2) {
        const pending = run.pending_calls ?? []
        const retryReview = pending.length > 0 && pending.every((p) => p.tool === 'review_playtest')
        if ((run.pause_reason === 'model_connection' && !pending.length) || retryReview) {
          // A visual review reads captured frames and can be repeated after a provider timeout.
          const resolutions = pending.map(({ session_id, key }) => ({ session_id, key, decision: 'retry' }))
          await call('POST', '/api/runs/' + rid + '/resume', { resolutions })
          resumes++
          continue
        }
      }
      if (
        ['completed', 'failed', 'incomplete', 'interrupted', 'cancelled', 'awaiting_approval'].includes(run.status)
      )
        break
    } while (Date.now() < deadline)
    console.log('Live production status:', run.status)
    const preview = await call('GET', endpoint + '/preview')
    await send('Page.navigate', { url: preview.url })
    await waitFor("document.querySelector('#letter')?.disabled === false", 'playable game controls')
    await click('#letter')
    await waitFor("document.querySelector('#key')?.disabled === false", 'key collection opened by the letter')
    await click('#key')
    const locked = () =>
      evaluate(
        "document.querySelector('#vault').disabled || document.querySelector('#vault').hidden || !document.querySelector('#vault').getClientRects().length"
      )
    assert.equal(await locked(), true, 'one key still leaves the vault locked')
    await click('#key')
    await waitFor(
      "document.querySelector('#vault') && !document.querySelector('#vault').disabled && document.querySelector('#vault').getClientRects().length>0"
    )
    await click('#vault')
    await waitFor(
      "document.body.innerText.includes('密室已开启')",
      'accepted two-key condition triggers in the produced game'
    )
    await screenshot(path.join(output, 'played-game.png'))
    console.log('PASS: real model game, one key locked, two keys unlock the hidden vault; run ' + rid)
    assert.equal(run.status, 'completed', run.error || run.pause_reason || run.status)
  }
} finally {
  try {
    if (live) await call('PUT', '/api/settings', { llm: { api_key: '' } })
  } finally {
    await browser?.close()
    child.kill()
  }
}
