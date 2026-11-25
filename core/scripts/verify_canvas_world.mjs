// Browser acceptance for Office import and world design, using an isolated project.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { randomUUID } from 'node:crypto'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'
import { createNode, emptyDoc } from '../../web/src/canvas.ts'
import { buildMapScene } from '../../web/src/canvas-map-scene.ts'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', 'canvas-world-' + Date.now())
await mkdir(output, { recursive: true })
const port = await new Promise((resolve) => {
  const server = createServer()
  server.listen(0, '127.0.0.1', () => {
    const port = server.address().port
    server.close(() => resolve(port))
  })
})
const base = 'http://127.0.0.1:' + port,
  token = randomUUID()
const env = {
  ...process.env,
  RUOJING_HOME: path.join(output, 'data'),
  RUOJING_AUTH_TOKEN: token,
  RUOJING_WEB_DIST: path.join(root, 'web/dist'),
  RUOJING_CREATOR_ORIGINS: base,
  PYTHONIOENCODING: 'utf-8'
}
delete env.RUOJING_CREATOR_HOSTS
const child = spawn(
  process.env.RUOJING_PYTHON || 'python',
  ['-B', 'scripts/serve_canvas_creation_acceptance.py', '--port', String(port)],
  { cwd: path.join(root, 'core'), env, windowsHide: true, stdio: 'ignore' }
)
const checks = []
let browser
async function call(method, route, body) {
  const r = await fetch(base + route, {
    method,
    headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' },
    body: body && JSON.stringify(body)
  })
  assert.ok(r.ok, route + ' ' + r.status)
  return r.json()
}
try {
  for (let i = 0; i < 100; i++) {
    if (
      await fetch(base + '/api/health').then(
        (r) => r.ok,
        () => false
      )
    )
      break
    await sleep(100)
  }
  const project = await call('POST', '/api/projects', { name: '港口设计验收', engine: 'web', dimension: '2d' })
  const endpoint = '/api/projects/' + project.id
  const portrait = await call('POST', endpoint + '/uploads', {
    name: '港口气氛参考.webp',
    data: (await readFile(path.join(root, 'web/public/star-spirit-night.webp'))).toString('base64')
  })
  const game = createNode('game', 0, 0, '港口调查', { summary: '探索港口并制作工具', goal: '修复灯塔' })
  const level = createNode('level', 350, 0, '港口')
  await call('PUT', endpoint + '/canvas', { doc: { ...emptyDoc(), nodes: [game, level] } })
  browser = await openBrowser({
    executable: process.env.CHROMIUM_PATH || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    profile: path.join(output, 'browser'),
    width: 1440,
    height: 960
  })
  const { evaluate, waitFor, send } = browser
  async function screenshot(file) {
    await evaluate(
      "Promise.all(document.querySelector('.cv-design-dialog').closest('.modal-backdrop').getAnimations({subtree:true}).filter(a=>Number.isFinite(a.effect.getComputedTiming().endTime)).map(a=>a.finished.catch(()=>{})))"
    )
    await browser.screenshot(file)
  }
  await send('Page.addScriptToEvaluateOnNewDocument', {
    source: `if(location.origin===${JSON.stringify(base)}){sessionStorage.setItem('ruojing.session:'+location.origin,${JSON.stringify(token)});localStorage.setItem('ruojing.view','canvas');localStorage.setItem('ruojing.lastProject',${JSON.stringify(project.id)})}`
  })
  await send('Page.navigate', { url: base })
  const saved = async () => (await call('GET', endpoint + '/canvas')).doc
  const until = async (predicate) => {
    for (let i = 0; i < 120; i++) {
      const d = await saved()
      if (predicate(d)) return d
      await sleep(100)
    }
    throw Error('Expected canvas not saved: ' + (await evaluate('document.body.innerText.slice(-1800)')))
  }
  async function button(label, parent = 'document') {
    const find = `[...${parent}.querySelectorAll('button')].find(b=>b.textContent.trim()===${JSON.stringify(label)} || b.getAttribute('aria-label')===${JSON.stringify(label)})`
    await waitFor(`!!(${find}) && !(${find}).disabled`, label)
    await evaluate(`(${find}).click()`)
  }
  const modal = "document.querySelector('.cv-design-dialog')"
  async function openPage(page) {
    await button('设计工作台')
    await waitFor("!!document.querySelector('select[aria-label=设计分区]')")
    await field('设计分区', page)
  }
  async function upload(files, rows) {
    await openPage('documents')
    const { root: dom } = await send('DOM.getDocument')
    const { nodeId } = await send('DOM.querySelector', {
      nodeId: dom.nodeId,
      selector: '.cv-design-dialog input[type=file]'
    })
    await send('DOM.setFileInputFiles', { nodeId, files: files.map(file => path.join(root, 'core/scripts/fixtures', file)) })
    await waitFor(`document.querySelectorAll('.cv-import-row').length===${rows}`, files.join(', '))
  }
  async function dropOfficeFiles(files, rows) {
    await openPage('documents')
    const payload = await Promise.all(files.map(async name => ({
      name,
      data: (await readFile(path.join(root, 'core/scripts/fixtures', name))).toString('base64')
    })))
    await evaluate(`(()=>{const target=document.querySelector('.office-review'),transfer=new DataTransfer();for(const file of ${JSON.stringify(payload)}){const bytes=Uint8Array.from(atob(file.data),value=>value.charCodeAt(0));transfer.items.add(new File([bytes],file.name))}for(const type of ['dragenter','dragover','drop'])target.dispatchEvent(new DragEvent(type,{bubbles:true,cancelable:true,dataTransfer:transfer}))})()`)
    await waitFor(`document.querySelectorAll('.cv-import-row').length===${rows}`, 'dragged Office documents')
  }
  async function field(label, value, scope = modal) {
    const find = `[...${scope}.querySelectorAll('input,select,textarea')].find(e=>e.getAttribute('aria-label')===${JSON.stringify(label)} || e.labels?.[0]?.firstChild.textContent===${JSON.stringify(label)})`
    const tag = await evaluate(
      `(()=>{const e=(${find}); e.focus();if(e.tagName!=='SELECT')e.select();return e.tagName})()`
    )
    if (tag === 'SELECT')
      await evaluate(
        `(()=>{const e=(${find});e.value=${JSON.stringify(value)};e.dispatchEvent(new Event('change',{bubbles:true}))})()`
      )
    else {
      await send('Input.insertText', { text: value })
      await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Tab', windowsVirtualKeyCode: 9 })
      await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Tab', windowsVirtualKeyCode: 9 })
    }
  }
  const row = (i) => `document.querySelectorAll('.cv-import-row')[${i}]`
  async function reload() {
    const before = await evaluate('performance.timeOrigin')
    await send('Page.reload')
    await waitFor(`performance.timeOrigin!==${before} && !!document.querySelector('.cv-node')`)
  }
  await waitFor("!!document.querySelector('.cv-node')")
  await dropOfficeFiles(['harbor-design.docx'], 3)
  assert.ok((await evaluate(`${row(0)}.textContent`)).includes('寻找航线'))
  await button('取消', modal)
  assert.equal((await saved()).nodes.length, 2)
  await upload(['harbor-design.docx', 'harbor-items.xlsx'], 3)
  assert.equal(await evaluate("document.querySelectorAll('.office-files button').length"), 2)
  await evaluate("document.querySelector('.office-passage[data-source=\"1\"]').click()")
  await waitFor(`${row(1)}.dataset.active==='true'`)
  await evaluate("document.querySelector('.office-passage[data-source=\"0\"]').click()")
  await field('身份', '领航员', row(0))
  await evaluate(`${row(2)}.querySelector('[type=checkbox]').click()`)
  await field('设计分区', 'overview')
  await field('设计分区', 'documents')
  assert.equal(await evaluate(`${row(2)}.querySelector('[type=checkbox]').checked`), false)
  await evaluate("document.querySelectorAll('.office-files button')[1].click()")
  await waitFor("document.querySelectorAll('.cv-import-row').length===4")
  assert.ok((await evaluate(`${row(0)}.textContent`)).includes('道具表 · 第 2 行'))
  await field('筛选条目类型', 'params')
  await waitFor("document.querySelectorAll('.cv-import-row').length===1")
  await button('取消选择当前列表', modal)
  assert.equal(await evaluate(`${row(0)}.querySelector('[type=checkbox]').checked`), false)
  await button('选择当前列表', modal)
  await field('筛选条目类型', '')
  await field('售价', '9', row(0))
  await evaluate(`${row(2)}.querySelector('[type=checkbox]').click()`)
  await screenshot(path.join(output, 'office-preview.png'))
  await button('导入所选条目（5）', modal)
  let doc = await until((d) => d.nodes.length === 7)
  await reload()
  doc = await saved()
  assert.ok(doc.nodes.some((n) => n.data.character?.identity === '领航员'))
  assert.equal(doc.nodes.find((n) => n.name === '石块').data.items.find((i) => i.label === '售价').value, 9)
  assert.ok(doc.nodes.some((n) => n.name === '工具耐久' && n.type === 'params' && n.data.items[0].value === 100))
  assert.ok(
    doc.nodes.some((n) => n.name === '重启灯塔' && n.data.quest.lane === 'side' && n.data.then === '点亮灯塔')
  )
  assert.ok(!doc.nodes.some((n) => n.name.startsWith('旧')))
  checks.push('Batch Word/Excel import, linked source, editable fields, per-type selection, cross-page draft, cancel, save and reload')
  await button('设计工作台')
  await screenshot(path.join(output, 'design-overview.png'))
  const character = doc.nodes.find(n => n.data.character)
  const todo = `[...document.querySelectorAll('.design-overview-work li button')].find(b=>b.querySelector('strong')?.textContent===${JSON.stringify(character.name)})`
  await waitFor(`!!(${todo})`, 'imported character in design overview')
  await evaluate(`(${todo}).click()`)
  await waitFor(`document.querySelector('.cv-cast-profile')?.getAttribute('aria-label')===${JSON.stringify(character.name + '的角色档案')}`)
  assert.ok((await evaluate("document.querySelector('.cv-cast-profile').textContent")).includes('领航员'))
  await field('设计分区', 'items')
  await field('搜索物品或属性', '石块')
  await field('售价', '10', "document.querySelector('.design-entry-form')")
  await until(d => d.nodes.find(n => n.name === '石块').data.items.some(i => i.label === '售价' && i.value === 10))
  await reload()
  await openPage('items')
  await field('搜索物品或属性', '石块')
  assert.equal(await evaluate(`document.querySelector('.design-entry-form input[aria-label="售价"]').value`), '10')
  await screenshot(path.join(output, 'item-editor.png'))
  await button('关闭弹窗', modal)
  checks.push('Overview opens the intended imported character dossier and the item editor reloads the updated price')
  const quest = doc.nodes.find((n) => n.name === '重启灯塔')
  await openPage('maps')
  await button('在地图上标注', modal)
  await field('关联任务', quest.id)
  await evaluate(
    "(()=>{const m=document.querySelector('.cv-world-map'),r=m.getBoundingClientRect();m.dispatchEvent(new MouseEvent('click',{bubbles:true,clientX:r.left+r.width*.7,clientY:r.top+r.height*.3}))})()"
  )
  await until((d) => {
    const p = d.nodes.find((n) => n.id === level.id).data.location
    return p?.quest_id === quest.id && Math.abs(p.x - 70) <= 1
  })
  await reload()
  await openPage('maps')
  await screenshot(path.join(output, 'location-map.png'))
  await button('地图标记：港口', modal)
  await button('打开关联任务', modal)
  await waitFor(
    "document.querySelector('[aria-label=设计分区]').value==='quests' && document.querySelector('.design-quest-name input')?.value==='重启灯塔'"
  )
  await button('关闭弹窗', modal)
  checks.push('saved map coordinates and opened the linked quest from its pin after reload')
  await openPage('recipes')
  await field('材料 1', '石块')
  await field('材料 1数量', '3')
  await button('添加材料', modal)
  await field('材料 2', '木材')
  await field('材料 2数量', '2')
  await field('产物名称', '工具')
  await field('产物名称数量', '1')
  await button('保存配方', modal)
  await waitFor("!!document.querySelector('.cv-design-dialog .cv-quest-game input')")
  await evaluate("document.querySelector('.cv-design-dialog .cv-quest-game input').click()")
  doc = await until((d) =>
    d.nodes.some((n) => n.data.recipe && d.edges.some((e) => e.from === n.id && e.to === game.id))
  )
  await reload()
  await openPage('recipes')
  assert.equal(await evaluate('document.querySelector(\'input[aria-label="材料 2数量"]\').value'), '2')
  await screenshot(path.join(output, 'recipe.png'))
  await button('关闭弹窗', modal)
  async function submitGame() {
    await evaluate("document.querySelector('button[aria-label=适配视图]').click()")
    await waitFor("!!document.querySelector('.cv-game')")
    if (!(await evaluate("!!document.querySelector('.cv-game-start')"))) {
      await browser.click('.cv-game .cv-node-head')
      await button('适配视图')
    }
    await waitFor("!!document.querySelector('.cv-game-start')")
    await evaluate(
      "if(!window.testFetch){window.testFetch=window.fetch;window.fetch=async(...args)=>{const r=await window.testFetch(...args);if(String(args[0]).endsWith('/runs') && args[1]?.method==='POST') window.testRun={body:JSON.parse(args[1].body),ok:r.ok};return r}};window.testRun=null;document.querySelector('.cv-game-start').click()"
    )
    await waitFor('!!window.testRun', 'game submitted')
    const r = await evaluate('window.testRun')
    assert.ok(r.ok)
    return r.body
  }
  await openPage('maps')
  await evaluate("document.querySelector('.cv-design-dialog .cv-quest-game input').click()")
  await until((d) => d.edges.some((e) => e.from === level.id && e.to === game.id))
  await field('设计分区', 'concepts')
  await waitFor("document.querySelector('.cv-concept-preview')?.naturalWidth > 0")
  const checkTarget = async (text) =>
    evaluate(
      `[...document.querySelectorAll('.cv-design-dialog label')].find(l=>l.textContent.trim()===${JSON.stringify(text)}).querySelector('input').click()`
    )
  await checkTarget('角色 · 港口信使')
  await checkTarget('场景 · 港口')
  const hero = doc.nodes.find((n) => n.name === '港口信使')
  const linked = (d) => {
    const refs = d.nodes.filter((n) => n.type === 'image' && n.data.asset_id === portrait.id)
    return (
      refs.length === 1 &&
      [level.id, hero.id].every((id) => d.edges.some((e) => e.from === refs[0].id && e.to === id))
    )
  }
  await until(linked)
  await checkTarget('角色 · 港口信使')
  await until((d) => {
    const img = d.nodes.find((n) => n.data.asset_id === portrait.id)
    return (
      !d.edges.some((e) => e.from === img.id && e.to === hero.id) &&
      d.edges.some((e) => e.from === img.id && e.to === level.id)
    )
  })
  await checkTarget('角色 · 港口信使')
  await until(linked)
  await reload()
  await openPage('concepts')
  await waitFor(
    "document.querySelectorAll('.cv-concept-layout input:checked').length===2 && document.querySelector('.cv-concept-preview').naturalWidth>0"
  )
  await screenshot(path.join(output, 'concept-board.png'))
  await button('关闭弹窗', modal)
  await send('Emulation.setDeviceMetricsOverride', {
    width: 390,
    height: 844,
    deviceScaleFactor: 1,
    mobile: false
  })
  await button('更多')
  await openPage('concepts')
  await waitFor("document.querySelector('.cv-concept-preview')?.naturalWidth>0")
  assert.ok(
    await evaluate(
      "document.querySelector('.cv-design-dialog .modal-body').scrollWidth <= document.querySelector('.cv-design-dialog .modal-body').clientWidth + 1"
    )
  )
  await screenshot(path.join(output, 'concept-mobile.png'))
  await button('关闭弹窗', modal)
  await send('Emulation.setDeviceMetricsOverride', {
    width: 1440,
    height: 960,
    deviceScaleFactor: 1,
    mobile: false
  })
  await openPage('maps')
  await button('新建图块地图', modal)
  await waitFor("!!document.querySelector('.cv-tilemap')")
  const cellPoint = (cx, cy) =>
    evaluate(
      `(()=>{const c=document.querySelector('.cv-tilemap');c.scrollIntoView({block:'center'});const r=c.getBoundingClientRect();return {x:r.left+r.width*(${cx}+0.5)/32,y:r.top+r.height*(${cy}+0.5)/20}})()`
    )
  const clickCell = async (cx, cy) => {
    const p = await cellPoint(cx, cy)
    await send('Input.dispatchMouseEvent', { type: 'mousePressed', ...p, button: 'left', clickCount: 1 })
    await send('Input.dispatchMouseEvent', { type: 'mouseReleased', ...p, button: 'left', clickCount: 1 })
  }
  const dragCells = async (a, b) => {
    const from = await cellPoint(...a), to = await cellPoint(...b)
    await send('Input.dispatchMouseEvent', { type: 'mousePressed', ...from, button: 'left', clickCount: 1 })
    for (let i = 1; i <= 10; i++)
      await send('Input.dispatchMouseEvent', {
        type: 'mouseMoved',
        x: from.x + ((to.x - from.x) * i) / 10,
        y: from.y + ((to.y - from.y) * i) / 10,
        button: 'left'
      })
    await send('Input.dispatchMouseEvent', { type: 'mouseReleased', ...to, button: 'left', clickCount: 1 })
  }
  await button('水面', modal)
  await dragCells([2, 5], [20, 5])
  await button('房间', modal)
  await dragCells([8, 10], [14, 14])
  await button('布景', modal)
  await button('树', modal)
  await clickCell(5, 3)
  await button('地点属性', modal)
  await field('地点', level.id)
  await button('放置地点', modal)
  await clickCell(26, 12)
  await button('地图属性', modal)
  await evaluate("document.querySelector('.world-inspector .cv-quest-game input').click()")
  doc = await until((d) => {
    const t = d.nodes.find((n) => n.data.tilemap)?.data.tilemap
    const loc = d.nodes.find((n) => n.id === level.id).data.location
    const mapId = d.nodes.find((n) => n.data.tilemap)?.id
    return (
      t &&
      loc?.x === 82.8 &&
      loc?.y === 62.5 &&
      t.tiles.split('').filter((c) => c === 'w').length === 19 &&
      t.tiles.split('').filter((c) => c === 'x').length === 20 &&
      t.tiles.split('').filter((c) => c === 'f').length === 15 &&
      t.stamps.some((s) => s.kind === 'tree' && s.x === 5 && s.y === 3) &&
      d.edges.some((e) => e.from === mapId && e.to === game.id)
    )
  })
  checks.push('painted water, drew a room, stamped a tree and pinned 港口 at a cell centre')
  // 地名：点一格弹出文字框，回车保存；同一格再写一次即改名。
  await button('地名', modal)
  await clickCell(20, 6)
  await waitFor("document.activeElement?.classList.contains('cv-map-label-input')")
  await send('Input.insertText', { text: '码头' })
  await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13 })
  await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13 })
  doc = await until((d) =>
    d.nodes.find((n) => n.data.tilemap)?.data.tilemap.labels?.some((l) => l.text === '码头' && l.x === 20 && l.y === 6)
  )
  await waitFor("[...document.querySelectorAll('.cv-map-label')].some(e=>e.textContent==='码头')")
  // Esc 只放弃本次输入，不关闭世界设计窗口。
  await clickCell(3, 3)
  await waitFor("document.activeElement?.classList.contains('cv-map-label-input')")
  await send('Input.insertText', { text: '不保存' })
  await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 })
  await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 })
  await waitFor("!document.querySelector('.cv-map-label-input') && !!document.querySelector('.cv-design-dialog')")
  assert.equal((await saved()).nodes.find((n) => n.data.tilemap).data.tilemap.labels.length, 1)
  checks.push('named a cell 码头 on the tile map; Esc discarded a second name without closing the dialog')
  await button('3D 立体', modal)
  await waitFor("document.querySelector('.cv-map-three-host')?.dataset.ready==='true'", 'desktop Three.js map render')
  await button('向右旋转地图', modal)
  await waitFor("document.querySelector('.cv-map-three-host')?.dataset.ready==='true'", 'rotated Three.js map render')
  await button('高程', modal)
  await field('绘制高度', '3')
  const clickInScene = async (map, x, y) => {
    const scene = buildMapScene(map, 1)
    const p = scene.surfacePoint(x + 0.5, y + 0.5)
    const point = await evaluate(`(()=>{const c=document.querySelector('canvas[aria-label="三维图块地图"]');c.scrollIntoView({block:'center'});const r=c.getBoundingClientRect();return {x:r.x+r.width*${p.x / scene.width},y:r.y+r.height*${p.y / scene.height}}})()`)
    await send('Input.dispatchMouseEvent', { type: 'mousePressed', ...point, button: 'left', clickCount: 1 })
    await send('Input.dispatchMouseEvent', { type: 'mouseReleased', ...point, button: 'left', clickCount: 1 })
  }
  const sourceMap = doc.nodes.find(n => n.data.tilemap).data.tilemap
  await clickInScene(sourceMap, 18, 8)
  doc = await until(d => d.nodes.find(n => n.data.tilemap).data.tilemap.elevations?.[8 * 32 + 18] === '3')
  await button('布景', modal)
  await button('松树', modal)
  await clickInScene(doc.nodes.find(n => n.data.tilemap).data.tilemap, 18, 8)
  await until(d => d.nodes.find(n => n.data.tilemap).data.tilemap.stamps.some(s => s.x === 18 && s.y === 8 && s.kind === 'pine'))
  await waitFor("document.querySelector('.cv-map-three-host')?.dataset.ready==='true'", 'updated Three.js map render')
  await screenshot(path.join(output, 'tilemap-3d.png'))
  await button('2D 平面', modal)
  const raised = await cellPoint(18, 8)
  await send('Input.dispatchMouseEvent', { type: 'mouseMoved', ...raised })
  await waitFor("document.querySelector('.cv-map-readout')?.textContent.includes('3 层 · 松树')")
  await reload()
  doc = await saved()
  const tm = doc.nodes.find((n) => n.data.tilemap).data.tilemap
  assert.equal(tm.tiles.split('').filter((c) => c === 'w').length, 19)
  assert.equal(tm.elevations[8 * 32 + 18], '3')
  assert.ok(tm.stamps.some(s => s.kind === 'pine' && s.x === 18 && s.y === 8))
  checks.push('rotated the 3D map and picked a tile, sculpted a hill, planted a pine, verified its 2D position and reloaded the saved elevation')
  assert.equal(doc.nodes.find((n) => n.id === level.id).data.location.x, 82.8)
  await openPage('maps')
  await waitFor("!!document.querySelector('.cv-tilemap')")
  await screenshot(path.join(output, 'tilemap.png'))
  await send('Emulation.setDeviceMetricsOverride', {
    width: 390,
    height: 844,
    deviceScaleFactor: 1,
    mobile: false
  })
  await evaluate("document.documentElement.dataset.theme='dark'")
  await send('Emulation.setTouchEmulationEnabled', { enabled: true })
  await button('地形', modal)
  await button('道路', modal)
  const mobileCell = await cellPoint(4, 17)
  await send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ ...mobileCell, id: 1 }] })
  await send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] })
  await until(d => d.nodes.find(n => n.data.tilemap)?.data.tilemap.tiles[17 * 32 + 4] === 'r')
  await waitFor("!!document.querySelector('.cv-design-dialog .cv-save-saved')")
  assert.ok(await evaluate(`(()=>{const main=document.querySelector('.design-content'),r=document.querySelector('.cv-tilemap').getBoundingClientRect();
    return main.scrollWidth<=main.clientWidth+1 && r.width>300 && r.height>170 && r.left>=0 && r.right<=innerWidth})()`))
  await screenshot(path.join(output, 'tilemap-mobile-dark.png'))
  await button('浏览', modal)
  await browser.click('button[aria-label="地图标记：港口"]', true)
  await waitFor("document.querySelector('select[aria-label=地点]')?.value===" + JSON.stringify(level.id))
  await button('3D 立体', modal)
  await waitFor("document.querySelector('.cv-map-three-host')?.dataset.ready==='true'", 'mobile Three.js map render')
  assert.ok(await evaluate("(()=>{const c=document.querySelector('.cv-map-three-host canvas'),r=c?.getBoundingClientRect();return !!c&&r.width>0&&r.height>0})()"))
  await screenshot(path.join(output, 'tilemap-mobile-dark-3d.png'))
  await button('2D 平面', modal)
  await send('Emulation.setTouchEmulationEnabled', { enabled: false })
  await evaluate("document.documentElement.dataset.theme='light'")
  await send('Emulation.setDeviceMetricsOverride', {
    width: 1440,
    height: 960,
    deviceScaleFactor: 1,
    mobile: false
  })
  checks.push('tile map persisted across reload, accepted touch painting and pin selection in a 390px dark dialog')
  const originalMapId = doc.nodes.find(n => n.data.tilemap).id
  await field('新建地图', 'harbor')
  await waitFor("document.querySelector('select[aria-label=地图] option:checked')?.textContent==='潮汐港镇'")
  await button('地点属性', modal)
  await button('新建地点', modal)
  await field('地点名称', '海崖哨站')
  doc = await until(d => d.nodes.some(n => n.name === '海崖哨站' && n.data.location?.map_id))
  const harborMapId = doc.nodes.find(n => n.name === '潮汐港镇').id
  const outpost = doc.nodes.find(n => n.name === '海崖哨站')
  assert.equal(outpost.data.location.map_id, harborMapId)
  assert.equal(await evaluate("!!document.querySelector('select[aria-label=剧情路线]')"), false)
  await field('关联任务', quest.id)
  await waitFor("!!document.querySelector('.cv-map-route[data-lane=side] polyline')")
  await button('3D 立体', modal)
  await waitFor("document.querySelector('.cv-map-three-host')?.dataset.ready==='true'", 'harbor Three.js map render')
  await evaluate("document.querySelector('.cv-map-head').scrollIntoView({block:'start'})")
  await screenshot(path.join(output, 'harbor-3d.png'))
  await button('2D 平面', modal)
  await screenshot(path.join(output, 'harbor-2d.png'))
  await button('放大地图', modal)
  await waitFor("document.querySelector('.cv-map-scroll').scrollWidth>document.querySelector('.cv-map-scroll').clientWidth")
  await button('缩小地图', modal)
  await field('地图', originalMapId)
  await waitFor("!document.querySelector('button[aria-label=\"地图标记：海崖哨站\"]') && !!document.querySelector('button[aria-label=\"地图标记：港口\"]')")
  await field('地图', harborMapId)
  await waitFor("!!document.querySelector('button[aria-label=\"地图标记：海崖哨站\"]')")
  checks.push('new harbor preset, zoom controls, shared legacy pin and map-specific location visibility across two maps')
  const cardSelector = id => '.cv-node[data-node="' + id + '"]'
  async function locateCard(id) {
    await button('在画布中定位', modal)
    await waitFor("!document.querySelector('.cv-design-dialog') && !!document.querySelector(" + JSON.stringify(cardSelector(id) + '.selected') + ")", 'canvas located ' + id)
  }
  async function reopenCard(id) {
    await browser.click(cardSelector(id) + ' .cv-map-edit')
    await waitFor("document.querySelector('select[aria-label=地图]')?.value===" + JSON.stringify(harborMapId))
  }
  await button('网格', modal)
  await waitFor("!!document.querySelector('button[aria-label=网格][aria-pressed=false]')")
  const preview = await evaluate("document.querySelector('.cv-tilemap').toDataURL()")
  await locateCard(harborMapId)
  const separateCards = await evaluate(`(()=>{
    const map=document.querySelector(${JSON.stringify(cardSelector(harborMapId))}).getBoundingClientRect();
    const place=document.querySelector(${JSON.stringify(cardSelector(outpost.id))}).getBoundingClientRect();
    return map.bottom<=place.top || place.bottom<=map.top || map.right<=place.left || place.right<=map.left
  })()`)
  assert.ok(separateCards, 'the new place leaves the existing map card accessible')
  const thumbnail = 'document.querySelector(' + JSON.stringify(cardSelector(harborMapId) + ' .cv-map-thumbnail') + ')'
  await waitFor(`!!(${thumbnail})`)
  assert.ok(await evaluate(thumbnail + '.toDataURL()') === preview, 'map card matches the edited terrain and scenery')
  await browser.screenshot(path.join(output, 'canvas-map-node.png'))
  await reopenCard(harborMapId)
  assert.equal(await evaluate("document.querySelector('.world-properties input').value"), '潮汐港镇')
  await browser.click('button[aria-label="地图标记：海崖哨站"]')
  await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'ArrowRight', code: 'ArrowRight', windowsVirtualKeyCode: 39 })
  await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'ArrowRight', code: 'ArrowRight', windowsVirtualKeyCode: 39 })
  await until(d => d.nodes.find(n => n.id === outpost.id)?.data.location?.x === 54.7)
  await locateCard(outpost.id)
  await reopenCard(outpost.id)
  assert.equal(await evaluate("document.querySelector('select[aria-label=地点]').value"), outpost.id)
  await field('地点名称', '海崖灯台')
  await until(d => d.nodes.some(n => n.id === outpost.id && n.name === '海崖灯台' && n.data.location?.map_id === harborMapId))
  await locateCard(outpost.id)
  await reload()
  await reopenCard(outpost.id)
  assert.equal(await evaluate("document.querySelector('.world-properties input').value"), '海崖灯台')
  checks.push('canvas and editor round trips target the exact second map and its place, including a name edit after reload')
  await button('关闭弹窗', modal)
  const boardRun = await submitGame()
  assert.ok(boardRun.prompt.includes('图块地图「世界地图」32×20'))
  assert.ok(!boardRun.prompt.includes('潮汐港镇') && !boardRun.prompt.includes('海崖灯台'), 'only the connected map is submitted')
  assert.ok(boardRun.prompt.includes('地名：码头（第 20 列第 6 行）'))
  assert.ok(boardRun.prompt.includes('地形高度（0–4 层）'))
  assert.ok(boardRun.prompt.includes('地图地点：港口（82.8%, 62.5%；第 26 列第 12 行）'))
  assert.ok(boardRun.prompt.includes('合成配方：3 × 石块 + 2 × 木材 → 1 × 工具'))
  checks.push('saved a 3 stone + 2 wood recipe and verified 1 tool in the actual production request')
  assert.deepEqual(
    boardRun.attachments.map((a) => a.ref),
    [portrait.id]
  )
  assert.ok(boardRun.prompt.includes('关联任务：重启灯塔') && boardRun.prompt.includes('港口气氛参考.webp → 港口'))
  checks.push(
    'one project image reused by a character and a location; independent unlink, reload and production attachment passed'
  )
  assert.deepEqual(browser.errors, [])
  await writeFile(path.join(output, 'report.json'), JSON.stringify({ checks, errors: browser.errors }, null, 2))
  console.log('PASS:', checks.join(' | '))
  console.log(output)
} finally {
  await browser?.close()
  child.kill()
}
