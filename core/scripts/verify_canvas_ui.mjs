// 规则画布的编辑体验：右键菜单、整理布局、对齐分布、拖动吸附、连线插入、缩放菜单与小地图。
// 真实前端与 Core，临时数据目录，不调用模型。
// 用法（core/ 目录下，先在 web/ 运行 npm run build）：node scripts/verify_canvas_ui.mjs [浏览器路径]
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { copyFile, mkdir, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, '.validation', 'canvas-browser-' + Date.now())
await mkdir(output, { recursive: true })
const port = await new Promise(resolve => {
  const server = createServer()
  server.listen(0, '127.0.0.1', () => { const port = server.address().port; server.close(() => resolve(port)) })
})
const base = `http://127.0.0.1:${port}`
const token = 'canvas-acceptance-fixture-credential-0123456789abcdef'
const env = { ...process.env, RUOJING_HOME: path.join(output, 'data'), RUOJING_AUTH_TOKEN: token, RUOJING_CREATOR_ORIGINS: base,
  RUOJING_CORE_URL: base, RUOJING_WEB_DIST: path.join(root, 'web/dist'), PYTHONIOENCODING: 'utf-8' }
delete env.RUOJING_CREATOR_HOSTS
const child = spawn(process.env.RUOJING_PYTHON || 'python', ['-B', '-m', 'uvicorn', 'ruojing.app:app', '--port', String(port)],
  { cwd: path.join(root, 'core'), env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
let log = '', browser
child.stdout.on('data', chunk => { log += chunk.toString() })
child.stderr.on('data', chunk => { log += chunk.toString() })
const checks = []
const mark = text => { checks.push(text); console.log('PASS: ' + text) }
const call = async (method, url, body) => {
  const response = await fetch(base + url, { method, headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
    body: body && JSON.stringify(body) })
  assert.ok(response.ok, `${method} ${url}: ${await response.clone().text()}`)
  return response.json()
}

const node = (id, type, name, x, y, data) => ({ id, type, name, x, y, data, synced: null })
const item = (id, label, value) => ({ id, key: '', label, kind: 'number', value, unit: '', binding: null })
// 故意摆乱：整理后应变成 数值/角色 → 规则 → 游戏 三列。
const fixture = {
  version: 1, viewport: null, removed: [],
  nodes: [
    node('game', 'game', '流星躲避', -300, 700, { summary: '躲避流星', goal: '坚持 60 秒' }),
    node('params', 'params', '基础数值', 900, 40, { items: [item('t', '每局时长', 60)] }),
    node('ship', 'entity', '飞船', 400, 600, { description: '玩家', items: [item('s', '速度', 420)] }),
    node('rule', 'rule', '碰撞', 60, -200, { when: '撞到流星', then: '扣一条命', enabled: true }),
    node('memo', 'note', '想法', 1300, 900, { text: '加一个护盾道具' }),
  ],
  edges: [{ id: 'e1', from: 'params', to: 'rule' }, { id: 'e2', from: 'rule', to: 'game' }, { id: 'e3', from: 'ship', to: 'game' }],
}

try {
  for (let i = 0; i < 100; i++) {
    try { if ((await fetch(base + '/api/health')).ok) break } catch {}
    if (child.exitCode !== null) throw Error(log)
    await sleep(100)
  }
  const project = await call('POST', '/api/projects', { name: '流星躲避', engine: 'web', dimension: '2d' })
  await call('PUT', `/api/projects/${project.id}/canvas`, { doc: fixture, expected_revision: null })
  const saved = async () => (await call('GET', `/api/projects/${project.id}/canvas`)).doc
  const settle = async label => {
    // 自动保存有 700ms 防抖。
    await browser.waitFor(`document.querySelector('.cv-save')?.textContent === '已保存'`, label)
    await sleep(900)
    await browser.waitFor(`document.querySelector('.cv-save')?.textContent === '已保存'`, label)
  }

  browser = await openBrowser({ executable: process.argv[2] || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe', profile: path.join(output, 'edge') })
  const { evaluate, waitFor, send, screenshot } = browser
  const mouse = async (type, x, y, extra = {}) => send('Input.dispatchMouseEvent', { type, x, y, button: 'left', buttons: type === 'mouseReleased' ? 0 : 1, clickCount: 1, ...extra })
  const center = selector => evaluate(`(() => { const r = document.querySelector(${JSON.stringify(selector)}).getBoundingClientRect(); return { x: r.x + r.width / 2, y: r.y + r.height / 2, left: r.x, top: r.y, w: r.width, h: r.height } })()`)
  const rightClick = async (x, y) => {
    await send('Input.dispatchMouseEvent', { type: 'mousePressed', x, y, button: 'right', buttons: 2, clickCount: 1 })
    await send('Input.dispatchMouseEvent', { type: 'mouseReleased', x, y, button: 'right', buttons: 0, clickCount: 1 })
  }
  const menuItem = async label => {
    const selector = `[...document.querySelectorAll('.cv-ctx [role=menuitem]')].find(b => (b.getAttribute('aria-label') || b.textContent).startsWith(${JSON.stringify(label)}))`
    await waitFor(`!!${selector} && !${selector}.disabled`, label)
    const p = await evaluate(`(() => { const r = ${selector}.getBoundingClientRect(); return { x: r.x + r.width / 2, y: r.y + r.height / 2 } })()`)
    await mouse('mousePressed', p.x, p.y); await mouse('mouseReleased', p.x, p.y)
  }
  const drag = async (from, to, steps = 12) => {
    await mouse('mousePressed', from.x, from.y)
    for (let i = 1; i <= steps; i++) await mouse('mouseMoved', from.x + (to.x - from.x) * i / steps, from.y + (to.y - from.y) * i / steps)
  }
  const world = () => evaluate(`document.querySelector('.cv-world').style.transform`)

  await send('Page.addScriptToEvaluateOnNewDocument', { source: `sessionStorage.setItem('ruojing.session:'+location.origin,${JSON.stringify(token)});localStorage.setItem('ruojing.view','canvas');localStorage.setItem('ruojing.canvasCompact','off')` })
  await send('Page.navigate', { url: base })
  await waitFor(`document.querySelectorAll('.cv-node').length === 5`, '画布加载')
  await sleep(400)

  // 1. 空白处右键 → 整理布局
  const stage = await center('.cv-stage')
  await rightClick(stage.left + 30, stage.top + 30)
  await waitFor(`!!document.querySelector('.cv-ctx[aria-label="画布操作"]')`, '画布右键菜单')
  const paneItems = await evaluate(`[...document.querySelectorAll('.cv-ctx [role=menuitem]')].map(b => b.textContent)`)
  assert.ok(['添加节点', '在这里添加便签', '粘贴到这里', '全选', '整理布局', '适配视图'].every(t => paneItems.some(s => s.startsWith(t))), paneItems.join(' / '))
  mark('空白处右键弹出画布菜单（添加节点、便签、粘贴、全选、整理布局、适配视图）')
  await menuItem('整理布局')
  await settle('整理后保存')
  let doc = await saved()
  const at = id => doc.nodes.find(n => n.id === id)
  assert.equal(at('params').x, at('ship').x)
  assert.ok(at('rule').x > at('params').x && at('game').x > at('rule').x)
  assert.ok(at('memo').y > Math.max(at('params').y, at('ship').y, at('rule').y, at('game').y))
  mark('整理布局：数值/角色在左、规则居中、游戏在右，便签放到图下方，并已自动保存')
  await screenshot(path.join(output, 'organized.png'))

  // 2. 撤销恢复原布局，再重做
  await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'z', code: 'KeyZ', modifiers: 2, windowsVirtualKeyCode: 90 })
  await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'z', code: 'KeyZ', modifiers: 2, windowsVirtualKeyCode: 90 })
  await settle('撤销后保存')
  doc = await saved()
  assert.deepEqual([at('params').x, at('params').y], [900, 40])
  await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'o', code: 'KeyO', modifiers: 2, windowsVirtualKeyCode: 79 })
  await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'o', code: 'KeyO', modifiers: 2, windowsVirtualKeyCode: 79 })
  await settle('Ctrl+O 后保存')
  doc = await saved()
  assert.equal(at('params').x, at('ship').x)
  mark('整理是一步可撤销操作，Ctrl+O 快捷键同样生效')

  // 3. 多选 → 右键 → 顶部对齐
  const p1 = await center('.cv-node[data-node=params] .cv-node-head strong')
  const p2 = await center('.cv-node[data-node=rule] .cv-node-head strong')
  await mouse('mousePressed', p1.x, p1.y); await mouse('mouseReleased', p1.x, p1.y)
  await mouse('mousePressed', p2.x, p2.y, { modifiers: 8 }); await mouse('mouseReleased', p2.x, p2.y, { modifiers: 8 })
  await waitFor(`document.querySelectorAll('.cv-node.selected').length === 2`, '多选两个节点')
  await rightClick(p2.x, p2.y)
  await waitFor(`!!document.querySelector('.cv-ctx-align')`, '对齐按钮组')
  assert.equal(await evaluate(`[...document.querySelectorAll('.cv-ctx-align button')].filter(b => b.disabled).length`), 2)
  await menuItem('顶部对齐')
  await settle('对齐后保存')
  doc = await saved()
  assert.equal(at('params').y, at('rule').y)
  mark('多选后右键出现对齐与分布（2 个节点时禁用等距分布），顶部对齐把连线拉直')

  // 4. 拖动吸附：把飞船拖到接近数值表左边缘的位置
  await mouse('mousePressed', stage.left + 20, stage.top + 20); await mouse('mouseReleased', stage.left + 20, stage.top + 20)
  const zoom = Number((await world()).match(/scale\(([\d.]+)\)/)[1])
  const ship = await center('.cv-node[data-node=ship] .cv-node-head strong')
  const before = at('ship'), target = at('params')
  const offset = (target.x + 3 - before.x) * zoom
  await drag(ship, { x: ship.x + offset, y: ship.y + 60 * zoom })
  await waitFor(`document.querySelectorAll('.cv-guides line').length > 0`, '吸附辅助线')
  await mouse('mouseReleased', ship.x + offset, ship.y + 60 * zoom)
  await waitFor(`!document.querySelector('.cv-guides')`, '松开后辅助线消失')
  await settle('拖动后保存')
  doc = await saved()
  assert.equal(at('ship').x, at('params').x)
  mark('拖动节点靠近其他节点边缘时吸附对齐并显示辅助线，松开后辅助线消失')

  // 5. 选中连线 → 中点「+」插入规则
  const edges = doc.edges.length
  // 沿连线找一个没被节点盖住的点点击。
  const hit = await evaluate(`(() => {
    const p = document.querySelector('[data-edge=e3] .cv-edge-hit'), m = p.getScreenCTM(), l = p.getTotalLength()
    for (let i = 1; i < 40; i++) {
      const q = p.getPointAtLength(l * i / 40), x = q.x * m.a + m.e, y = q.y * m.d + m.f
      if (document.elementFromPoint(x, y)?.closest('[data-edge=e3]')) return { x, y }
    }
    throw Error('连线全被遮住')
  })()`)
  await mouse('mousePressed', hit.x, hit.y); await mouse('mouseReleased', hit.x, hit.y)
  await waitFor(`!!document.querySelector('.cv-edge-insert')`, '连线插入按钮')
  const plus = await center('.cv-edge-insert')
  await mouse('mousePressed', plus.x, plus.y); await mouse('mouseReleased', plus.x, plus.y)
  await waitFor(`document.querySelectorAll('.cv-node').length === 6`, '插入新规则')
  await settle('插入后保存')
  doc = await saved()
  const added = doc.nodes.find(n => !fixture.nodes.some(f => f.id === n.id))
  assert.equal(added.type, 'rule')
  assert.equal(doc.edges.length, edges + 1)
  assert.ok(doc.edges.some(e => e.from === 'ship' && e.to === added.id) && doc.edges.some(e => e.from === added.id && e.to === 'game'))
  assert.ok(added.x > at('ship').x + 288 && at('game').x > added.x + 300)
  const overlaps = await evaluate(`(() => {
    const cards = [...document.querySelectorAll('.cv-node')].map(n => [n.dataset.node, n.getBoundingClientRect()])
    const mine = cards.find(([id]) => id === ${JSON.stringify(added.id)})[1]
    return cards.filter(([id, r]) => id !== ${JSON.stringify(added.id)} && r.x < mine.right && mine.x < r.right && r.y < mine.bottom && mine.y < r.bottom).map(([id]) => id)
  })()`)
  assert.deepEqual(overlaps, [])
  mark('选中连线后点击中点「+」，在 飞船 → 游戏 之间插入规则，下游右移让位，且不与已有节点重叠')

  // 6. 缩放菜单
  const zoomButton = await center('.cv-zoom')
  await mouse('mousePressed', zoomButton.x, zoomButton.y); await mouse('mouseReleased', zoomButton.x, zoomButton.y)
  await waitFor(`!!document.querySelector('.cv-zoom-menu')`, '缩放菜单')
  await menuItem('50%')
  await waitFor(`document.querySelector('.cv-zoom').textContent === '50%' && !document.querySelector('.cv-zoom-menu')`, '缩放到 50%')
  await send('Input.dispatchKeyEvent', { type: 'keyDown', key: '!', code: 'Digit1', modifiers: 8, windowsVirtualKeyCode: 49 })
  await send('Input.dispatchKeyEvent', { type: 'keyUp', key: '!', code: 'Digit1', modifiers: 8, windowsVirtualKeyCode: 49 })
  await waitFor(`document.querySelector('.cv-zoom').textContent === '100%'`, 'Shift+1 缩放到 100%')
  mark('缩放菜单提供放大/缩小/适配与 25%–200% 预设，Shift+1 回到 100%')

  // 7. 小地图：点击跳转
  await waitFor(`!!document.querySelector('.cv-minimap svg')`, '小地图')
  assert.equal(await evaluate(`document.querySelectorAll('.cv-mini-node').length`), 6)
  const map = await center('.cv-minimap svg')
  const was = await world()
  await mouse('mousePressed', map.left + 6, map.top + 6); await mouse('mouseReleased', map.left + 6, map.top + 6)
  await waitFor(`document.querySelector('.cv-world').style.transform !== ${JSON.stringify(was)}`, '小地图跳转')
  const toggle = await center('.cv-toolbar button[aria-label=小地图]')
  await mouse('mousePressed', toggle.x, toggle.y); await mouse('mouseReleased', toggle.x, toggle.y)
  await waitFor(`!document.querySelector('.cv-minimap') && localStorage.getItem('ruojing.canvasMinimap') === 'off'`, '隐藏小地图')
  await mouse('mousePressed', toggle.x, toggle.y); await mouse('mouseReleased', toggle.x, toggle.y)
  await waitFor(`!!document.querySelector('.cv-minimap')`, '重新显示小地图')
  mark('小地图显示全部节点与视野框，点击跳转，可在工具栏开关并记住选择')

  // 8. 节点右键：删除整个选区；方向键微移
  await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 })
  await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 })
  // 小地图跳走了视野：Ctrl+1 适配全部，便签回到视野内。
  const jumped = await world()
  await send('Input.dispatchKeyEvent', { type: 'keyDown', key: '1', code: 'Digit1', modifiers: 2, windowsVirtualKeyCode: 49 })
  await send('Input.dispatchKeyEvent', { type: 'keyUp', key: '1', code: 'Digit1', modifiers: 2, windowsVirtualKeyCode: 49 })
  await waitFor(`document.querySelector('.cv-world').style.transform !== ${JSON.stringify(jumped)}`, 'Ctrl+1 适配全部')
  await sleep(200)
  const memoFit = await center('.cv-node[data-node=memo] .cv-node-head strong')
  await mouse('mousePressed', memoFit.x, memoFit.y); await mouse('mouseReleased', memoFit.x, memoFit.y)
  const memoBefore = at('memo')
  for (let i = 0; i < 3; i++) {
    await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'ArrowRight', code: 'ArrowRight', windowsVirtualKeyCode: 39 })
    await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'ArrowRight', code: 'ArrowRight', windowsVirtualKeyCode: 39 })
  }
  await settle('微移后保存')
  doc = await saved()
  assert.equal(at('memo').x, memoBefore.x + 12)
  await rightClick(memoFit.x + 12, memoFit.y)
  await waitFor(`!!document.querySelector('.cv-ctx[aria-label="节点操作"]')`, '节点右键菜单')
  const nodeItems = await evaluate(`[...document.querySelectorAll('.cv-ctx [role=menuitem]')].map(b => b.textContent)`)
  assert.ok(['复制', '创建副本', '折叠', '让 AI 修改', '聚焦所选', '删除'].every(t => nodeItems.some(s => s.startsWith(t))), nodeItems.join(' / '))
  assert.ok(await evaluate(`[...document.querySelectorAll('.cv-ctx [role=menuitem]')].find(b => b.textContent.startsWith('让 AI 修改')).disabled`))
  await menuItem('创建副本')
  await waitFor(`document.querySelectorAll('.cv-node').length === 7`, '创建副本')
  mark('方向键微移选中节点；节点右键菜单提供复制、副本、折叠、AI、聚焦与删除（便签不可交给 AI）')

  // 9. 焦点移到视野外的输入框：容器滚动转成画布平移，工具栏不跟着跑。
  const bar = await center('.cv-toolbar')
  await evaluate(`(() => { document.querySelector('.cv-node[data-node=game] textarea').focus() })()`)
  await evaluate(`(() => { const s = document.querySelector('.cv-stage'); s.scrollLeft = 600; s.scrollTop = 400 })()`)
  await waitFor(`(() => { const s = document.querySelector('.cv-stage'); return s.scrollLeft === 0 && s.scrollTop === 0 })()`, '容器滚动归零')
  const barAfter = await center('.cv-toolbar')
  assert.deepEqual([barAfter.x, barAfter.y], [bar.x, bar.y])
  mark('焦点移到视野外的节点时，容器滚动转为画布平移，工具栏与点阵不错位')
  await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 })
  await evaluate(`document.activeElement.blur()`)
  await screenshot(path.join(output, 'canvas.png'))
  await copyFile(path.join(output, 'canvas.png'), path.join(root, 'docs/evidence/canvas-editing.png'))
  await copyFile(path.join(output, 'organized.png'), path.join(root, 'docs/evidence/canvas-organized.png'))
  assert.deepEqual(browser.errors, [])
  assert.deepEqual(browser.consoleErrors, [])
  mark('全程无页面异常与控制台错误')
  await writeFile(path.join(output, 'result.json'), JSON.stringify({ checks }, null, 2))
  console.log(`\n${checks.length} 项通过，截图与结果：${output}`)
} finally {
  await browser?.close()
  child.kill()
}
