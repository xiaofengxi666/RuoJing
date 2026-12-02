import assert from 'node:assert/strict'
import test from 'node:test'
import { connectionError, createNode, diffData, nodeSummary } from '../src/canvas.ts'
import {
  clampRect, createSlot, exportConflicts, layoutOf, paramValue, rescaleSlots, resizeRect, slotFit, slotKeys, slotLayout, snapMove,
} from '../src/page-assembly.ts'
import type { InstalledGameComponent } from '../src/types.ts'

const screen = { preset: 'phone-portrait', width: 375, height: 667 }
const lobby = {
  id: 'rpg-lobby-ui', name: 'RPG Lobby', version: '1.1.0', engines: ['web'], category: 'ui', license: 'MIT', description: '', tags: [],
  features: [], dependencies: [], interfaces: [], canvas_summary: '', agent_instructions: '', files: [], manifest_path: '', effect_asset_ids: [],
  installed_at: '', preview: { entry: 'rpg-lobby.js', mount: 'mountRpgLobby', stylesheets: [], width: 1280, height: 720,
    params: [{ key: 'title', label: '标题', kind: 'text', default: '冒险', hint: '' }] },
} as InstalledGameComponent

test('a new slot keeps the component aspect ratio and fits the screen', () => {
  const slot = createSlot(lobby, screen)
  assert.equal(slot.width, 375)
  assert.ok(Math.abs(slot.height - 375 * 720 / 1280) < 0.01)
  assert.ok(slot.y > 0 && slot.y + slot.height <= screen.height)
})

test('moving snaps to screen centre and other slots, or the grid otherwise', () => {
  const centred = snapMove({ x: 85, y: 300, width: 200, height: 50 }, [], screen)
  assert.equal(centred.rect.x + 100, 187.5)
  assert.deepEqual(centred.guides.x, [187.5])
  const besideOther = snapMove({ x: 13, y: 103, width: 50, height: 50 }, [{ x: 10, y: 400, width: 80, height: 40 }], screen)
  assert.equal(besideOther.rect.x, 10)
  assert.equal(besideOther.rect.y, 104)
  assert.deepEqual(clampRect({ x: -20, y: 900, width: 50, height: 50 }, screen), { x: 0, y: 617, width: 50, height: 50 })
})

test('resizing moves only the dragged edges and keeps a minimum size', () => {
  const start = { x: 100, y: 100, width: 100, height: 100 }
  const se = resizeRect(start, 'se', 41, 0, [], screen, false)
  assert.deepEqual(se.rect, { x: 100, y: 100, width: 141, height: 100 })
  const w = resizeRect(start, 'w', 500, 0, [], screen, false)
  assert.equal(w.rect.x + w.rect.width, 200)
  assert.equal(w.rect.width, 16)
})

test('changing the screen rescales slots proportionally', () => {
  const [slot] = rescaleSlots([{ ...createSlot(lobby, screen), x: 0, y: 0, width: 375, height: 100 }], screen, { preset: 'x', width: 750, height: 1334 })
  assert.deepEqual([slot.width, slot.height], [750, 200])
})

test('slot keys match the generated page and stay unique', () => {
  assert.deepEqual(slotKeys([{ name: 'Start Button' }, { name: '开始' }, { name: 'start button' }]), ['start-button', 'slot-2', 'start-button-2'])
})

test('parameters fall back to component defaults; explicit null clears them', () => {
  const param = lobby.preview!.params![0]
  assert.equal(paramValue(param, {}), '冒险')
  assert.equal(paramValue(param, { title: null }), null)
})

test('page node wiring, summary and sync diff', () => {
  const comp = createNode('component', 0, 0), page = createNode('page', 400, 0), rule = createNode('rule', 0, 300)
  assert.equal(connectionError([comp, page], [], comp.id, page.id, 'influence'), null)
  assert.match(connectionError([rule, page], [], rule.id, page.id, 'influence') ?? '', /游戏组件/)
  if (page.type !== 'page') return
  const data = { ...page.data, slots: [{ ...createSlot(lobby, screen), name: '大厅' }] }
  assert.match(nodeSummary({ ...page, data }), /大厅\(rpg-lobby-ui\)/)
  assert.deepEqual(diffData(page.data, data).map(diff => diff.kind === 'text' && diff.field), ['slots'])
  assert.deepEqual(Object.keys(layoutOf(data)).sort(), ['background', 'screen', 'slots', 'slug', 'title'])
})

test('export conflicts are read from the 409 detail', () => {
  assert.deepEqual(exportConflicts({ status: 409, message: JSON.stringify({ message: 'x', conflicts: ['ruojing-pages/main/page.js'] }) }), ['ruojing-pages/main/page.js'])
  assert.equal(exportConflicts({ status: 409, message: '组件源码不存在' }), null)
  assert.equal(exportConflicts({ status: 422, message: '{}' }), null)
})

test('slot layout scales from the design size and never scales up', () => {
  const preview = { width: 1280, height: 720 }
  const small = slotLayout({ width: 375, height: 211 }, preview)
  assert.ok(Math.abs(small.scale - 375 / 1280) < 1e-9)
  assert.deepEqual([small.width, small.height], [1280, 720])
  assert.deepEqual(slotLayout({ width: 2000, height: 1200, fit: 'scale' }, preview), { width: 2000, height: 1200, scale: 1 })
  assert.deepEqual(slotLayout({ width: 375, height: 211, fit: 'stretch' }, preview), { width: 375, height: 211, scale: 1 })
  assert.equal(createSlot(lobby, screen).fit, undefined)
})

test('slot fit follows the component default unless the slot overrides it', () => {
  const adaptive = { width: 375, height: 667, fit: 'stretch' as const }
  assert.equal(slotFit({}, adaptive), 'stretch')
  assert.equal(slotFit({ fit: 'scale' }, adaptive), 'scale')
  assert.equal(slotFit({}, { width: 1280, height: 720 }), 'scale')
  assert.deepEqual(slotLayout({ width: 375, height: 400 }, adaptive), { width: 375, height: 400, scale: 1 })
})
