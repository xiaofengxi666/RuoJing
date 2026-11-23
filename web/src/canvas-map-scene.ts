import type { CanvasStampKind, CanvasTerrain, CanvasTilemap } from './types.ts'
import { elevationAt, type Cell } from './canvas-tilemap.ts'

type Point = { x: number; y: number }
type Face = { points: Point[]; color: string; grid?: boolean }
type Solid = { cell: Cell; faces: Face[]; top: Point[]; center: Point }
export type MapScene = ReturnType<typeof buildMapScene>

// The same projected faces are used for drawing and hit testing, including raised
// walls and props that cover a different cell on the ground plane.
const HALF_WIDTH = 18
const HALF_HEIGHT = 9
const Z_SCALE = 22
const TOP_MARGIN = 84
const PALETTE: Record<CanvasTerrain, [string, string, string]> = {
  g: ['#99bd79', '#78965b', '#607c4e'], w: ['#72b4c7', '#548b9c', '#4c8193'],
  r: ['#e3c58c', '#bd996d', '#a38665'], x: ['#73787a', '#626469', '#50555c'],
  f: ['#e8d5b5', '#bfaa8c', '#aa9379'], d: ['#b97d4f', '#985e3f', '#855439'],
}
const heightOf = (map: CanvasTilemap, x: number, y: number) => {
  const terrain = map.tiles[y * map.cols + x]
  const base = terrain === 'x' ? 0.98 : terrain === 'd' ? 0.42 : terrain === 'w' ? 0.12 : 0.27
  return base + elevationAt(map, x, y) * 0.42
}

// Model the scenery in local (u, v, z) space. Each primitive has a lit top
// and two visible sides under this orthographic camera.
function scenery(kind: CanvasStampKind, p: (u: number, v: number, z: number) => Point, faces: Face[]) {
  const box = (size: number, bottom: number, top: number, colors: [string, string, string], depth = size) => {
    const x1 = 0.5 - size / 2, x2 = 0.5 + size / 2, y1 = 0.5 - depth / 2, y2 = 0.5 + depth / 2
    const far = p(x1, y1, top), right = p(x2, y1, top), front = p(x2, y2, top), left = p(x1, y2, top)
    faces.push({ points: [left, front, p(x2, y2, bottom), p(x1, y2, bottom)], color: colors[1] },
      { points: [front, right, p(x2, y1, bottom), p(x2, y2, bottom)], color: colors[2] },
      { points: [far, right, front, left], color: colors[0] })
  }
  const peak = (size: number, bottom: number, top: number, colors: [string, string]) => {
    const lo = 0.5 - size / 2, hi = 0.5 + size / 2, tip = p(0.5, 0.5, top)
    faces.push({ points: [p(lo, hi, bottom), p(hi, hi, bottom), tip], color: colors[0] },
      { points: [p(hi, hi, bottom), p(hi, lo, bottom), tip], color: colors[1] })
  }
  const wood: [string, string, string] = ['#b68c59', '#906842', '#765438']
  switch (kind) {
    case 'tree':
    case 'pine':
      box(0.13, 0, 0.5, wood)
      if (kind === 'pine') {
        peak(0.82, 0.28, 1.14, ['#478260', '#346d53'])
        peak(0.6, 0.66, 1.36, ['#599470', '#407d5c'])
      } else {
        box(0.64, 0.4, 0.85, ['#71ab71', '#5c985e', '#518751'])
        peak(0.64, 0.85, 1.14, ['#83b578', '#76a870'])
      }
      break
    case 'lamp':
      box(0.11, 0, 0.75, ['#586063', '#454f53', '#384346'])
      box(0.28, 0.72, 0.97, ['#ffe79a', '#e7c271', '#d3ab59'])
      peak(0.35, 0.97, 1.13, ['#5d6464', '#515858'])
      break
    case 'well':
      box(0.56, 0, 0.38, ['#557e91', '#8b9695', '#778382'])
      box(0.09, 0.38, 0.94, wood)
      peak(0.8, 0.83, 1.17, ['#c3774e', '#a65b3d'])
      break
    case 'boat':
      box(0.73, 0.01, 0.16, wood, 0.32)
      faces.push({ points: [p(0.49, 0.5, 0.95), p(0.49, 0.5, 0.19), p(0.89, 0.5, 0.21)], color: '#fff5df' })
      break
    case 'crate': box(0.62, 0, 0.48, wood); break
    case 'hazard':
      box(0.09, 0, 0.52, wood)
      peak(0.58, 0.45, 0.95, ['#ffce56', '#d99843'])
      break
    case 'flower':
      for (const [u, v, color] of [[0.3, 0.48, '#f4c64e'], [0.62, 0.35, '#e69ca7'], [0.65, 0.68, '#f7db99']] as const) {
        faces.push({ points: [p(u - 0.16, v, 0.12), p(u, v - 0.13, 0.17), p(u + 0.16, v, 0.12), p(u, v + 0.13, 0.17)], color })
      }
  }
}

export function buildMapScene(map: CanvasTilemap, turn: number) {
  const vLength = turn % 2 ? map.cols : map.rows
  const orient = (x: number, y: number): [number, number] => {
    if (turn === 1) return [map.rows - y, x]
    if (turn === 2) return [map.cols - x, map.rows - y]
    if (turn === 3) return [y, map.cols - x]
    return [x, y]
  }
  const project = (u: number, v: number, z: number): Point => ({
    x: 12 + (u - v + vLength) * HALF_WIDTH, y: TOP_MARGIN + (u + v) * HALF_HEIGHT - z * Z_SCALE,
  })
  const cells = Array.from({ length: map.tiles.length }, (_, i) => {
    const cell = { x: i % map.cols, y: Math.floor(i / map.cols) }
    const [u, v] = orient(cell.x + 0.5, cell.y + 0.5)
    return { cell, u: u - 0.5, v: v - 0.5, depth: u + v }
  }).sort((a, b) => a.depth - b.depth)
  const stamps = new Map(map.stamps.map(s => [s.y * map.cols + s.x, s.kind]))
  const solids: Solid[] = cells.map(({ cell, u, v }) => {
    const i = cell.y * map.cols + cell.x
    const z = heightOf(map, cell.x, cell.y)
    const terrain = map.tiles[i] as CanvasTerrain
    const [color, light, dark] = PALETTE[terrain]
    const a = project(u, v, z), b = project(u + 1, v, z), c = project(u + 1, v + 1, z), d = project(u, v + 1, z)
    const top = [a, b, c, d]
    const tint = (cell.x * 17 + cell.y * 23) % 7 < 2
    const faces: Face[] = [
      { points: [d, c, project(u + 1, v + 1, 0), project(u, v + 1, 0)], color: light },
      { points: [c, b, project(u + 1, v, 0), project(u + 1, v + 1, 0)], color: dark },
      { points: top, color: tint && terrain === 'g' ? '#92b673' : tint && terrain === 'w' ? '#7ebacb' : color, grid: true },
    ]
    const kind = stamps.get(i)
    if (kind) scenery(kind, (x, y, h) => project(u + x, v + y, z + h), faces)
    return { cell, top, faces, center: project(u + 0.5, v + 0.5, z) }
  })
  const width = (map.cols + map.rows) * HALF_WIDTH + 24
  const height = (map.cols + map.rows) * HALF_HEIGHT + TOP_MARGIN + 12
  const surfacePoint = (x: number, y: number) => {
    const cx = Math.max(0, Math.min(map.cols - 1, Math.floor(x)))
    const cy = Math.max(0, Math.min(map.rows - 1, Math.floor(y)))
    return project(...orient(x, y), heightOf(map, cx, cy))
  }
  return { solids, width, height, surfacePoint }
}

function inside(points: Point[], point: Point) {
  let hit = false
  for (let i = 0, j = points.length - 1; i < points.length; j = i++) {
    const a = points[i], b = points[j]
    if ((a.y > point.y) !== (b.y > point.y) && point.x < (b.x - a.x) * (point.y - a.y) / (b.y - a.y) + a.x) hit = !hit
  }
  return hit
}

export function pickSceneCell(scene: MapScene, point: Point): Cell | null {
  for (let i = scene.solids.length - 1; i >= 0; i--) {
    const solid = scene.solids[i]
    if (Math.abs(solid.center.x - point.x) <= HALF_WIDTH && solid.faces.some(face => inside(face.points, point))) return solid.cell
  }
  return null
}

export function drawMapScene(ctx: CanvasRenderingContext2D, scene: MapScene, grid: boolean) {
  ctx.clearRect(0, 0, scene.width, scene.height)
  for (const solid of scene.solids) for (const face of solid.faces) {
    ctx.beginPath()
    ctx.moveTo(face.points[0].x, face.points[0].y)
    for (const point of face.points.slice(1)) ctx.lineTo(point.x, point.y)
    ctx.closePath()
    ctx.fillStyle = face.color
    ctx.fill()
    ctx.strokeStyle = grid && face.grid ? 'rgba(44,64,49,.22)' : face.color
    ctx.lineWidth = grid && face.grid ? 0.8 : 0.48
    ctx.stroke()
  }
}
