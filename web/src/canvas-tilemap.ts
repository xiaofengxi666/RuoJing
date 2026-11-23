// 世界设计的图块地图：草地 / 水面 / 道路 / 墙 / 地板 / 门 地形、图标印章与地名标注。
// 不依赖 React，node --test 直接测（tests/canvas-tilemap.test.ts）。
import type { CanvasLocation, CanvasMapLabel, CanvasStampKind, CanvasTerrain, CanvasTilemap } from './types.ts'

export type Cell = { x: number; y: number }

export const TERRAINS: Record<CanvasTerrain, { label: string; char: string; color: string }> = {
  g: { label: '草地', char: '.', color: '#8fcf72' },
  w: { label: '水面', char: '~', color: '#5b9be0' },
  r: { label: '道路', char: '=', color: '#e8d39a' },
  x: { label: '墙', char: '#', color: '#3d3f4f' },
  f: { label: '地板', char: '_', color: '#e9dcc4' },
  d: { label: '门', char: '+', color: '#c9783a' },
}

export const STAMPS: Record<CanvasStampKind, { label: string; char: string }> = {
  tree: { label: '树', char: 'T' },
  pine: { label: '松树', char: 'P' },
  flower: { label: '花丛', char: '*' },
  lamp: { label: '路灯', char: 'i' },
  well: { label: '水井', char: 'O' },
  boat: { label: '船', char: 'B' },
  crate: { label: '木箱', char: 'C' },
  hazard: { label: '危险', char: '!' },
}

export const createTilemap = (cols: number, rows: number): CanvasTilemap => ({ cols, rows, tiles: 'g'.repeat(cols * rows), stamps: [] })

export const elevationAt = (map: CanvasTilemap, x: number, y: number) => Number(map.elevations?.[y * map.cols + x] ?? 0)

export function paintElevation(map: CanvasTilemap, cells: Cell[], height: number): CanvasTilemap {
  if (!Number.isInteger(height) || height < 0 || height > 4) return map
  const previous = map.elevations ?? '0'.repeat(map.tiles.length)
  const digits = previous.split('')
  for (const { x, y } of cells) {
    if (x >= 0 && x < map.cols && y >= 0 && y < map.rows) digits[y * map.cols + x] = String(height)
  }
  const elevations = digits.join('')
  if (elevations === previous) return map
  if (/[1-4]/.test(elevations)) return { ...map, elevations }
  const { elevations: _, ...flat } = map
  return flat
}

/** 海港起始地图。所有地形、地名和布景都能通过普通地图工具继续修改。 */
export function createHarborMap(): CanvasTilemap {
  let map = createTilemap(32, 20)
  for (let y = 0; y < map.rows; y++) {
    const coast = 24 + Math.round(2 * Math.cos(y / 3))
    map = fillRect(map, { x: coast, y }, { x: 31, y }, 'w')
  }
  map = fillRect(map, { x: 0, y: 9 }, { x: 28, y: 10 }, 'r')
  map = fillRect(map, { x: 27, y: 7 }, { x: 28, y: 12 }, 'r')
  map = fillRect(map, { x: 12, y: 0 }, { x: 13, y: 19 }, 'r')
  map = fillRect(map, { x: 10, y: 7 }, { x: 15, y: 12 }, 'r')
  map = drawRoom(map, { x: 4, y: 3 }, { x: 10, y: 7 })
  map = drawRoom(map, { x: 15, y: 12 }, { x: 21, y: 17 })
  map = paintCells(map, [{ x: 7, y: 7 }, { x: 15, y: 13 }], 'd')
  map = paintCells(map, [{ x: 7, y: 8 }, { x: 14, y: 13 }], 'r')
  const hill = Array.from({ length: 21 }, (_, i) => ({ x: 2 + i % 7, y: 14 + Math.floor(i / 7) }))
  map = paintElevation(map, hill, 1)
  map = paintElevation(map, hill.slice(9, 13), 2)
  for (const [kind, x, y] of [
    ['pine', 2, 3], ['tree', 1, 5], ['pine', 6, 15], ['tree', 4, 15], ['pine', 8, 16],
    ['tree', 18, 2], ['pine', 21, 5], ['tree', 19, 7], ['flower', 17, 8],
    ['lamp', 11, 8], ['lamp', 14, 11], ['well', 12, 9], ['crate', 26, 9], ['boat', 30, 7],
    ['boat', 29, 14], ['flower', 10, 17], ['tree', 2, 12], ['tree', 20, 18],
  ] as const) map = setStamp(map, x, y, kind)
  map = setMapLabel(map, 7, 5, '航海工坊')
  map = setMapLabel(map, 18, 14, '港务厅')
  return setMapLabel(map, 27, 8, '潮汐码头')
}

/** 两端之间的完整格子线（含端点），快速拖笔也不会留下空洞。 */
export function lineCells(a: Cell, b: Cell): Cell[] {
  const cells: Cell[] = []
  let { x, y } = a
  const dx = Math.abs(b.x - x), dy = -Math.abs(b.y - y)
  const sx = x < b.x ? 1 : -1, sy = y < b.y ? 1 : -1
  let err = dx + dy
  for (;;) {
    cells.push({ x, y })
    if (x === b.x && y === b.y) return cells
    const e2 = 2 * err
    if (e2 >= dy) { err += dy; x += sx }
    if (e2 <= dx) { err += dx; y += sy }
  }
}

export function paintCells(map: CanvasTilemap, cells: Cell[], terrain: CanvasTerrain): CanvasTilemap {
  const tiles = map.tiles.split('')
  let changed = false
  for (const { x, y } of cells) {
    if (x < 0 || y < 0 || x >= map.cols || y >= map.rows) continue
    const i = y * map.cols + x
    if (tiles[i] !== terrain) { tiles[i] = terrain; changed = true }
  }
  return changed ? { ...map, tiles: tiles.join('') } : map
}

/** 任意角序的矩形填色，越界部分裁掉。 */
export function fillRect(map: CanvasTilemap, a: Cell, b: Cell, terrain: CanvasTerrain): CanvasTilemap {
  const cells: Cell[] = []
  const x1 = Math.max(0, Math.min(a.x, b.x)), x2 = Math.min(map.cols - 1, Math.max(a.x, b.x))
  const y1 = Math.max(0, Math.min(a.y, b.y)), y2 = Math.min(map.rows - 1, Math.max(a.y, b.y))
  for (let y = y1; y <= y2; y++) for (let x = x1; x <= x2; x++) cells.push({ x, y })
  return paintCells(map, cells, terrain)
}

/** 油漆桶：把与起点相连（上下左右）且地形相同的整片区域换成新地形。 */
export function floodFill(map: CanvasTilemap, start: Cell, terrain: CanvasTerrain): CanvasTilemap {
  if (start.x < 0 || start.y < 0 || start.x >= map.cols || start.y >= map.rows) return map
  const from = map.tiles[start.y * map.cols + start.x]
  if (from === terrain) return map
  const seen = new Uint8Array(map.cols * map.rows)
  const cells: Cell[] = []
  const stack: Cell[] = [start]
  while (stack.length) {
    const { x, y } = stack.pop()!
    if (x < 0 || y < 0 || x >= map.cols || y >= map.rows) continue
    const i = y * map.cols + x
    if (seen[i] || map.tiles[i] !== from) continue
    seen[i] = 1
    cells.push({ x, y })
    stack.push({ x: x + 1, y }, { x: x - 1, y }, { x, y: y + 1 }, { x, y: y - 1 })
  }
  return paintCells(map, cells, terrain)
}

/** 房间：边框为墙、内部为地板；任一边不足 3 格时整体填墙。 */
export function drawRoom(map: CanvasTilemap, a: Cell, b: Cell): CanvasTilemap {
  const x1 = Math.max(0, Math.min(a.x, b.x)), x2 = Math.min(map.cols - 1, Math.max(a.x, b.x))
  const y1 = Math.max(0, Math.min(a.y, b.y)), y2 = Math.min(map.rows - 1, Math.max(a.y, b.y))
  if (x1 > x2 || y1 > y2) return map
  const small = x2 - x1 < 2 || y2 - y1 < 2
  const border: Cell[] = [], inner: Cell[] = []
  for (let y = y1; y <= y2; y++) for (let x = x1; x <= x2; x++)
    (small || x === x1 || x === x2 || y === y1 || y === y2 ? border : inner).push({ x, y })
  return paintCells(paintCells(map, inner, 'f'), border, 'x')
}

/** 每格至多一个图标；kind 为 null 时擦除该格。 */
export function setStamp(map: CanvasTilemap, x: number, y: number, kind: CanvasStampKind | null): CanvasTilemap {
  if (x < 0 || y < 0 || x >= map.cols || y >= map.rows) return map
  const current = map.stamps.find(s => s.x === x && s.y === y)
  if ((current?.kind ?? null) === kind || (kind && !current && map.stamps.length >= 400)) return map
  const stamps = map.stamps.filter((s) => s.x !== x || s.y !== y)
  if (kind) stamps.push({ kind, x, y })
  return { ...map, stamps }
}

export const MAP_LABEL_MAX = 12
const MAP_LABEL_LIMIT = 60

/**
 * 地名标注（码头、后厨等）：每格至多一个，文字去空格后截到 12 字；文字为空时擦除该格的标注。
 * 已有 60 个标注时不再新增，只能改写或擦除。
 */
export function setMapLabel(map: CanvasTilemap, x: number, y: number, text: string): CanvasTilemap {
  if (x < 0 || y < 0 || x >= map.cols || y >= map.rows) return map
  const value = text.trim().slice(0, MAP_LABEL_MAX)
  const labels = map.labels ?? []
  const current = labels.find((l) => l.x === x && l.y === y)
  if ((current?.text ?? '') === value) return map
  if (!current && labels.length >= MAP_LABEL_LIMIT) return map
  const rest = labels.filter((l) => l !== current)
  const next: CanvasMapLabel[] = value ? [...rest, { text: value, x, y }] : rest
  if (next.length) return { ...map, labels: next }
  const { labels: _, ...plain } = map
  return plain
}

/** 调整尺寸：保留左上角，新格子为草地，越界图标与地名丢弃。 */
export function resizeTilemap(map: CanvasTilemap, cols: number, rows: number): CanvasTilemap {
  const tiles = Array.from({ length: cols * rows }, (_, i) => {
    const x = i % cols, y = Math.floor(i / cols)
    return x < map.cols && y < map.rows ? map.tiles[y * map.cols + x] : 'g'
  }).join('')
  const resized: CanvasTilemap = { cols, rows, tiles, stamps: map.stamps.filter((s) => s.x < cols && s.y < rows) }
  if (map.elevations) {
    const heights = Array.from({ length: cols * rows }, (_, i) => {
      const x = i % cols, y = Math.floor(i / cols)
      return x < map.cols && y < map.rows ? map.elevations![y * map.cols + x] : '0'
    }).join('')
    if (/[1-4]/.test(heights)) resized.elevations = heights
  }
  const labels = map.labels?.filter((l) => l.x < cols && l.y < rows)
  return labels?.length ? { ...resized, labels } : resized
}

/** 地点标记（百分比）落在哪一格。 */
export const pinCell = (map: CanvasTilemap, location: Pick<CanvasLocation, 'x' | 'y'>): Cell => ({
  x: Math.min(map.cols - 1, Math.floor((location.x / 100) * map.cols)),
  y: Math.min(map.rows - 1, Math.floor((location.y / 100) * map.rows)),
})

/** 格子中心对应的百分比坐标（保留一位小数）。 */
export const cellCenter = (map: CanvasTilemap, col: number, row: number) => ({
  x: Math.round(((col + 0.5) / map.cols) * 1000) / 10,
  y: Math.round(((row + 0.5) / map.rows) * 1000) / 10,
})

export function tilemapSummary(map: CanvasTilemap): string {
  const counts = new Map<string, number>()
  for (const ch of map.tiles) counts.set(ch, (counts.get(ch) ?? 0) + 1)
  const parts = [`${map.cols}×${map.rows}`]
  for (const [terrain, info] of Object.entries(TERRAINS)) {
    const n = counts.get(terrain) ?? 0
    if (n && terrain !== 'g') parts.push(`${info.label} ${n} 格`)
  }
  if (map.stamps.length) parts.push(`图标 ${map.stamps.length} 个`)
  if (map.labels?.length) parts.push(`地名 ${map.labels.length} 个`)
  if (map.elevations && /[1-4]/.test(map.elevations)) parts.push(`最高 ${Math.max(...Array.from(map.elevations, Number))} 层`)
  return parts.join(' · ')
}

/** 给 AI 的整幅地图文本；与后端 _tilemap_text 完全一致。有地名标注时在网格后多一行「地名：」。 */
export function tilemapText(name: string, map: CanvasTilemap): string {
  const legend =
    Object.values(TERRAINS).map((t) => `${t.char} ${t.label}`).join(' ') +
    ' ' +
    Object.values(STAMPS).map((s) => `${s.char} ${s.label}`).join(' ')
  const stampAt = new Map(map.stamps.map((s) => [s.y * map.cols + s.x, STAMPS[s.kind].char]))
  const lines: string[] = []
  for (let y = 0; y < map.rows; y++) {
    let row = ''
    for (let x = 0; x < map.cols; x++) {
      const i = y * map.cols + x
      row += stampAt.get(i) ?? TERRAINS[map.tiles[i] as CanvasTerrain]?.char ?? '?'
    }
    lines.push(row)
  }
  const names = map.labels?.length
    ? '\n地名：' + map.labels.map((l) => `${l.text}（第 ${l.x} 列第 ${l.y} 行）`).join('、')
    : ''
  const heights = map.elevations && /[1-4]/.test(map.elevations)
    ? '\n地形高度（0–4 层）：\n' + Array.from({ length: map.rows }, (_, y) => map.elevations!.slice(y * map.cols, (y + 1) * map.cols)).join('\n')
    : ''
  return `图块地图「${name}」${map.cols}×${map.rows}（每个字符一格，左上角为第 0 列第 0 行）：\n图例：${legend}\n${lines.join('\n')}${names}${heights}`
}
