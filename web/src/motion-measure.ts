import type { Ink, Target } from './trajectory'
import type { Refinement } from './motion-refinement'

export type Measurement = { path: Ink[]; error: number; landingError: number }
export type MeasuredPair = { original: Measurement; candidate: Measurement; refinement?: Refinement }
export type MeasureConfig = { axes: [string, string]; key: string; opening: string; hold: number; yUp: boolean }

export function motionSteps(options: MeasureConfig) {
  const { key, opening, hold } = options
  const start = opening ? 500 : 0
  const events = []
  if (opening) events.push({ kind: 'key', code: opening, duration_ms: 90, t: 0 })
  if (key) events.push({ kind: 'key', code: key, duration_ms: hold, t: start })
  return { events, start }
}

// Compare displacement rather than absolute world coordinates. Keep the
// original drawing times for a timed stroke, and interpolate between ticks.
export function measureError(target: Target, raw: Ink[], yUp: boolean): Measurement {
  const length = Math.round(target.seconds * 1000)
  if (!Array.isArray(raw) || raw.length !== Math.ceil(length * 60 / 1000) + 1
    || raw.some((p, i) => !p || ![p.x, p.y, p.t].every(Number.isFinite) || p.t !== Math.min(length, Math.ceil(i * 1000 / 60))))
    throw Error('游戏轨迹采样不完整。')
  const { points, scale, mode } = target
  const first = points[0], last = points.at(-1)!
  const path = raw.map(p => ({ t: p.t, x: first.x + (p.x - raw[0].x) / scale,
    y: first.y + (p.y - raw[0].y) / scale * (yUp ? -1 : 1) }))
  if (path.some(p => ![p.x, p.y].every(v => Number.isFinite(v) && Math.abs(v) < 1e9)))
    throw Error('实测坐标超出可用范围，请检查单位。')
  function distance(p: Ink) {
    const u = mode === 'jump' ? (p.x - first.x) / (last.x - first.x) : (p.t - first.t) / (last.t - first.t)
    const t = u * length
    const i = Math.max(1, path.findIndex(q => q.t >= t))
    const a = path[i - 1], b = path[i], ratio = (t - a.t) / (b.t - a.t)
    return Math.hypot(a.x + (b.x - a.x) * ratio - p.x, a.y + (b.y - a.y) * ratio - p.y)
  }
  return { path, error: Math.sqrt(points.reduce((sum, p) => sum + distance(p) ** 2, 0) / points.length), landingError: distance(last) }
}
