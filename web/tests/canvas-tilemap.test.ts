import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  cellCenter, createTilemap, drawRoom, fillRect, floodFill, lineCells, paintCells, pinCell, resizeTilemap, setMapLabel, setStamp, tilemapSummary,
  tilemapText,
} from '../src/canvas-tilemap.ts'
import { createHarborMap, elevationAt, paintElevation } from '../src/canvas-tilemap.ts'
import { buildMapScene, pickSceneCell } from '../src/canvas-map-scene.ts'

const SMALL_MAP = () => {
  let map = createTilemap(8, 8)
  map = fillRect(map, { x: 5, y: 6 }, { x: 7, y: 7 }, 'w')
  map = drawRoom(map, { x: 1, y: 1 }, { x: 4, y: 3 })
  map = setStamp(map, 6, 1, 'tree')
  return map
}

const SMALL_MAP_TEXT = `图块地图「测试」8×8（每个字符一格，左上角为第 0 列第 0 行）：
图例：. 草地 ~ 水面 = 道路 # 墙 _ 地板 + 门 T 树 P 松树 * 花丛 i 路灯 O 水井 B 船 C 木箱 ! 危险
........
.####.T.
.#__#...
.####...
........
........
.....~~~
.....~~~`

test('createTilemap fills grass and keeps every helper immutable', () => {
  const map = createTilemap(8, 8)
  assert.equal(map.tiles, 'g'.repeat(64))
  assert.deepEqual(map.stamps, [])
  const painted = paintCells(map, [{ x: 0, y: 0 }], 'w')
  assert.equal(painted.tiles[0], 'w')
  assert.equal(map.tiles[0], 'g')
})

test('height edits survive resizing, export, and flatten back to the legacy map', () => {
  const flat = createTilemap(8, 8)
  const raised = paintElevation(flat, [{ x: 4, y: 3 }], 3)
  assert.equal(elevationAt(flat, 4, 3), 0)
  assert.equal(elevationAt(raised, 4, 3), 3)
  assert.match(tilemapText('高地', raised), /地形高度（0–4 层）：\n00000000\n00000000\n00000000\n00003000/)
  assert.equal(elevationAt(resizeTilemap(raised, 12, 10), 4, 3), 3)
  assert.deepEqual(paintElevation(raised, [{ x: 4, y: 3 }], 0), flat)
  assert.ok(!('elevations' in resizeTilemap(raised, 8, 3)))
})

test('the visible faces pick the same editable world cells in all four camera directions', () => {
  let map = createTilemap(12, 8)
  map = paintElevation(map, [{ x: 4, y: 2 }], 4)
  map = setStamp(map, 4, 2, 'pine')
  for (const turn of [0, 1, 2, 3]) {
    const scene = buildMapScene(map, turn)
    for (const cell of [{ x: 4, y: 2 }, { x: 0, y: 7 }, { x: 11, y: 0 }]) {
      const center = scene.surfacePoint(cell.x + 0.5, cell.y + 0.5)
      assert.deepEqual(pickSceneCell(scene, center), cell)
      if (cell.x === 4) assert.deepEqual(pickSceneCell(scene, { x: center.x, y: center.y - 20 }), cell)
    }
    assert.equal(pickSceneCell(scene, { x: 0, y: 0 }), null)
  }
  const harbor = createHarborMap()
  assert.equal(harbor.tiles.length, harbor.cols * harbor.rows)
  assert.ok(harbor.labels?.some(l => l.text === '潮汐码头'))
  assert.ok(harbor.stamps.every(s => s.x < harbor.cols && s.y < harbor.rows))
})

test('lineCells covers a diagonal without gaps', () => {
  const cells = lineCells({ x: 0, y: 0 }, { x: 5, y: 3 })
  assert.deepEqual(cells[0], { x: 0, y: 0 })
  assert.deepEqual(cells.at(-1), { x: 5, y: 3 })
  for (let i = 1; i < cells.length; i++) {
    assert.ok(Math.abs(cells[i].x - cells[i - 1].x) <= 1 && Math.abs(cells[i].y - cells[i - 1].y) <= 1)
    assert.notDeepEqual(cells[i], cells[i - 1])
  }
})

test('drawRoom paints a wall border and floor interior, collapsing thin rooms to walls', () => {
  const map = drawRoom(createTilemap(8, 8), { x: 1, y: 1 }, { x: 4, y: 3 })
  const at = (x: number, y: number) => map.tiles[y * 8 + x]
  assert.equal(at(1, 1), 'x')
  assert.equal(at(4, 3), 'x')
  assert.equal(at(2, 2), 'f')
  assert.equal(at(0, 0), 'g')
  const thin = drawRoom(createTilemap(8, 8), { x: 0, y: 0 }, { x: 1, y: 3 })
  assert.deepEqual([...thin.tiles.slice(0, 8)], ['x', 'x', 'g', 'g', 'g', 'g', 'g', 'g'])
  assert.equal(thin.tiles[3 * 8 + 1], 'x')
})

test('setStamp replaces and removes, keeping at most one stamp per cell', () => {
  let map = setStamp(createTilemap(8, 8), 2, 2, 'tree')
  map = setStamp(map, 2, 2, 'boat')
  map = setStamp(map, 3, 3, 'hazard')
  assert.deepEqual(map.stamps, [{ kind: 'boat', x: 2, y: 2 }, { kind: 'hazard', x: 3, y: 3 }])
  map = setStamp(map, 2, 2, null)
  assert.deepEqual(map.stamps, [{ kind: 'hazard', x: 3, y: 3 }])
  assert.equal(setStamp(map, 9, 9, 'tree'), map)
})

test('resizeTilemap keeps the top-left corner and drops out-of-range stamps', () => {
  let map = fillRect(createTilemap(8, 8), { x: 0, y: 0 }, { x: 3, y: 3 }, 'w')
  map = setStamp(setStamp(map, 1, 1, 'tree'), 7, 7, 'crate')
  const smaller = resizeTilemap(map, 8, 4)
  assert.equal(smaller.rows, 4)
  assert.equal(smaller.tiles.slice(0, 4), 'wwww')
  assert.deepEqual(smaller.stamps, [{ kind: 'tree', x: 1, y: 1 }])
  const bigger = resizeTilemap(smaller, 10, 6)
  assert.equal(bigger.tiles.length, 60)
  assert.equal(bigger.tiles[5 * 10 + 9], 'g')
})

test('tilemapText renders terrain, stamps and the exact legend the backend emits', () => {
  assert.equal(tilemapText('测试', SMALL_MAP()), SMALL_MAP_TEXT)
  assert.equal(tilemapSummary(SMALL_MAP()), '8×8 · 水面 6 格 · 墙 10 格 · 地板 2 格 · 图标 1 个')
})

test('pinCell and cellCenter round-trip a location through the grid', () => {
  const map = createTilemap(32, 20)
  const cell = pinCell(map, { x: 70, y: 30 })
  assert.deepEqual(cell, { x: 22, y: 6 })
  assert.deepEqual(cellCenter(map, cell.x, cell.y), { x: 70.3, y: 32.5 })
  assert.deepEqual(pinCell(map, cellCenter(map, cell.x, cell.y)), cell)
  assert.deepEqual(pinCell(map, { x: 100, y: 100 }), { x: 31, y: 19 })
})

test('floodFill repaints only the connected region of the same terrain', () => {
  const map = SMALL_MAP()
  // 房间内部 2×1 地板被墙围住：油漆桶只换掉地板，不会漏到外面的草地。
  const floor = floodFill(map, { x: 2, y: 2 }, 'r')
  assert.equal(floor.tiles.split('').filter((c) => c === 'r').length, 2)
  assert.equal(floor.tiles.split('').filter((c) => c === 'g').length, map.tiles.split('').filter((c) => c === 'g').length)
  // 外部草地整片相连，一次填充全部换成水面；墙、地板与原有水面不受影响。
  const grass = map.tiles.split('').filter((c) => c === 'g').length
  const sea = floodFill(map, { x: 0, y: 0 }, 'w')
  assert.equal(sea.tiles.split('').filter((c) => c === 'w').length, grass + 6)
  assert.equal(sea.tiles.split('').filter((c) => c === 'x').length, map.tiles.split('').filter((c) => c === 'x').length)
  // 同种地形或越界点击不产生新对象。
  assert.equal(floodFill(map, { x: 0, y: 0 }, 'g'), map)
  assert.equal(floodFill(map, { x: 99, y: 0 }, 'w'), map)
  assert.deepEqual(sea.stamps, map.stamps)
})

test('setMapLabel writes, renames, trims and erases place names one per cell', () => {
  const map = createTilemap(8, 8)
  let named = setMapLabel(map, 2, 3, '  码头  ')
  assert.deepEqual(named.labels, [{ text: '码头', x: 2, y: 3 }])
  assert.equal(map.labels, undefined)
  assert.equal(setMapLabel(named, 2, 3, '码头'), named)
  named = setMapLabel(named, 2, 3, '旧码头')
  assert.deepEqual(named.labels, [{ text: '旧码头', x: 2, y: 3 }])
  assert.equal(setMapLabel(named, 1, 1, '这是一个超过十二个字的很长很长的地名').labels!.at(-1)!.text.length, 12)
  assert.equal(setMapLabel(named, 9, 0, '越界'), named)
  // 清空最后一个地名时去掉 labels 字段，旧地图保持原样。
  assert.ok(!('labels' in setMapLabel(named, 2, 3, ' ')))
  assert.equal(setMapLabel(map, 0, 0, ''), map)
})

test('setMapLabel stops adding at 60 names but still renames existing ones', () => {
  let map = createTilemap(48, 32)
  for (let i = 0; i < 60; i++) map = setMapLabel(map, i % 48, Math.floor(i / 48), '地' + i)
  assert.equal(map.labels!.length, 60)
  assert.equal(setMapLabel(map, 5, 5, '新地名'), map)
  assert.equal(setMapLabel(map, 0, 0, '改名').labels!.find((l) => l.x === 0 && l.y === 0)!.text, '改名')
})

test('place names follow resizing and appear in the summary and the AI text', () => {
  let map = setMapLabel(setMapLabel(SMALL_MAP(), 1, 2, '后厨'), 7, 7, '码头')
  assert.equal(tilemapSummary(map), '8×8 · 水面 6 格 · 墙 10 格 · 地板 2 格 · 图标 1 个 · 地名 2 个')
  assert.equal(tilemapText('测试', map), SMALL_MAP_TEXT + '\n地名：后厨（第 1 列第 2 行）、码头（第 7 列第 7 行）')
  map = resizeTilemap(map, 8, 4)
  assert.deepEqual(map.labels, [{ text: '后厨', x: 1, y: 2 }])
  assert.ok(!('labels' in resizeTilemap(map, 8, 2)))
})
