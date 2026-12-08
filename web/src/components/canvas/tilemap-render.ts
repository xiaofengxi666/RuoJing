import { elevationAt, TERRAINS } from '../../canvas-tilemap'
import type { CanvasStampKind, CanvasTerrain, CanvasTilemap } from '../../types'

export const TILE_PX = 16

function drawStamp(ctx: CanvasRenderingContext2D, kind: CanvasStampKind, x: number, y: number) {
  const X = x * TILE_PX, Y = y * TILE_PX
  if (kind === 'tree') {
    ctx.fillStyle = '#7a5230'; ctx.fillRect(X + 7, Y + 10, 2, 5)
    ctx.fillStyle = '#3f9142'; ctx.beginPath(); ctx.arc(X + 8, Y + 6, 5, 0, Math.PI * 2); ctx.fill()
    ctx.fillStyle = '#5cb35f'; ctx.beginPath(); ctx.arc(X + 6, Y + 4, 2, 0, Math.PI * 2); ctx.fill()
  } else if (kind === 'pine') {
    ctx.fillStyle = '#7a5230'; ctx.fillRect(X + 7, Y + 12, 2, 3)
    ctx.fillStyle = '#2e7d4f'; ctx.beginPath(); ctx.moveTo(X + 8, Y + 1); ctx.lineTo(X + 3, Y + 13); ctx.lineTo(X + 13, Y + 13); ctx.closePath(); ctx.fill()
  } else if (kind === 'flower') {
    ctx.fillStyle = '#2e7d4f'; ctx.fillRect(X + 4, Y + 9, 2, 5); ctx.fillRect(X + 10, Y + 8, 2, 6)
    for (const [dx, dy, c] of [[4, 6, '#e26a9a'], [10, 5, '#f2d13d'], [7, 9, '#e26a9a']] as const) {
      ctx.fillStyle = c; ctx.fillRect(X + dx, Y + dy, 3, 3)
    }
  } else if (kind === 'lamp') {
    ctx.fillStyle = '#3d3f4f'; ctx.fillRect(X + 7, Y + 5, 2, 10); ctx.fillRect(X + 5, Y + 13, 6, 2)
    ctx.fillStyle = '#f7d354'; ctx.fillRect(X + 5, Y + 1, 6, 4)
  } else if (kind === 'well') {
    ctx.fillStyle = '#7a5230'; ctx.fillRect(X + 3, Y + 2, 10, 3)
    ctx.fillStyle = '#8d8d99'; ctx.beginPath(); ctx.arc(X + 8, Y + 10, 5, 0, Math.PI * 2); ctx.fill()
    ctx.fillStyle = '#3d3f4f'; ctx.beginPath(); ctx.arc(X + 8, Y + 10, 3, 0, Math.PI * 2); ctx.fill()
  } else if (kind === 'boat') {
    ctx.fillStyle = '#fff'; ctx.beginPath(); ctx.moveTo(X + 9, Y + 2); ctx.lineTo(X + 9, Y + 9); ctx.lineTo(X + 3, Y + 9); ctx.closePath(); ctx.fill()
    ctx.fillStyle = '#a05a2c'; ctx.beginPath(); ctx.moveTo(X + 2, Y + 10); ctx.lineTo(X + 14, Y + 10); ctx.lineTo(X + 11, Y + 14); ctx.lineTo(X + 5, Y + 14); ctx.closePath(); ctx.fill()
  } else if (kind === 'crate') {
    ctx.fillStyle = '#b07842'; ctx.fillRect(X + 3, Y + 3, 10, 10)
    ctx.strokeStyle = '#6e4520'; ctx.strokeRect(X + 3.5, Y + 3.5, 9, 9)
    ctx.beginPath(); ctx.moveTo(X + 4, Y + 4); ctx.lineTo(X + 12, Y + 12); ctx.moveTo(X + 12, Y + 4); ctx.lineTo(X + 4, Y + 12); ctx.stroke()
  } else {
    ctx.fillStyle = '#e8c33a'; ctx.beginPath(); ctx.moveTo(X + 8, Y + 2); ctx.lineTo(X + 14, Y + 13); ctx.lineTo(X + 2, Y + 13); ctx.closePath(); ctx.fill()
    ctx.fillStyle = '#c03434'; ctx.fillRect(X + 7, Y + 6, 2, 4); ctx.fillRect(X + 7, Y + 11, 2, 2)
  }
}

export function drawTilemap(ctx: CanvasRenderingContext2D, map: CanvasTilemap, grid: boolean) {
  for (let y = 0; y < map.rows; y++) for (let x = 0; x < map.cols; x++) {
    const t = map.tiles[y * map.cols + x] as CanvasTerrain
    ctx.fillStyle = TERRAINS[t]?.color ?? '#888'
    ctx.fillRect(x * TILE_PX, y * TILE_PX, TILE_PX, TILE_PX)
    if ((t === 'g' || t === 'f' || t === 'w') && (x * 11 + y * 7) % 5 < 2) {
      ctx.fillStyle = 'rgba(29,63,47,0.045)'; ctx.fillRect(x * TILE_PX, y * TILE_PX, TILE_PX, TILE_PX)
    }
    const h = elevationAt(map, x, y)
    if (h) {
      ctx.fillStyle = `rgba(255,246,192,${h * 0.085})`
      ctx.fillRect(x * TILE_PX, y * TILE_PX, TILE_PX, TILE_PX)
      ctx.fillStyle = 'rgba(61,77,50,.44)'
      if (y + 1 === map.rows || elevationAt(map, x, y + 1) < h) ctx.fillRect(x * TILE_PX, (y + 1) * TILE_PX - 2, TILE_PX, 2)
      if (x + 1 === map.cols || elevationAt(map, x + 1, y) < h) ctx.fillRect((x + 1) * TILE_PX - 1, y * TILE_PX, 1, TILE_PX)
    }
    if (t === 'w' && (x * 7 + y * 13) % 5 === 0) {
      ctx.strokeStyle = 'rgba(255,255,255,0.55)'; ctx.lineWidth = 1
      ctx.beginPath()
      ctx.moveTo(x * TILE_PX + 3, y * TILE_PX + 9); ctx.quadraticCurveTo(x * TILE_PX + 6, y * TILE_PX + 6, x * TILE_PX + 8, y * TILE_PX + 9)
      ctx.moveTo(x * TILE_PX + 8, y * TILE_PX + 9); ctx.quadraticCurveTo(x * TILE_PX + 11, y * TILE_PX + 12, x * TILE_PX + 13, y * TILE_PX + 9)
      ctx.stroke()
    }
    if (t === 'x') { ctx.fillStyle = 'rgba(255,255,255,0.12)'; ctx.fillRect(x * TILE_PX, y * TILE_PX, TILE_PX, 3) }
  }
  ctx.strokeStyle = 'rgba(0,0,0,0.06)'; ctx.lineWidth = 1; ctx.beginPath()
  for (let x = 1; x < map.cols; x++) { ctx.moveTo(x * TILE_PX + 0.5, 0); ctx.lineTo(x * TILE_PX + 0.5, map.rows * TILE_PX) }
  for (let y = 1; y < map.rows; y++) { ctx.moveTo(0, y * TILE_PX + 0.5); ctx.lineTo(map.cols * TILE_PX, y * TILE_PX + 0.5) }
  if (grid) ctx.stroke()
  for (const s of map.stamps) drawStamp(ctx, s.kind, s.x, s.y)
}
