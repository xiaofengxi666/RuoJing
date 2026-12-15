import type { GameTuningParameter } from './types'

export type Point = { x: number; y: number }
export type Ink = Point & { t: number }
export type MotionKind = 'jump' | 'drift' | 'follow'
export type Axis = 'vx' | 'lift' | 'gravity' | 'ax' | 'rate'
export type Motion = Partial<Record<Axis, number>>
export type Fit = { params: Motion; path: Point[]; error: number; landingError: number; end: Point; peak: number }
export type Target = { mode: MotionKind; seconds: number; scale: number; points: Ink[]; focus: Point }
export const labels: Record<Axis, string> = { vx: '水平初速度', lift: '向上初速度', gravity: '向下加速度', ax: '水平加速度', rate: '跟随速率' }
export const units: Record<Axis, string> = { vx: '单位/s', lift: '单位/s', gravity: '单位/s²', ax: '单位/s²', rate: '1/s' }

export function demoInk(mode: MotionKind): Ink[] {
  return Array.from({ length: 49 }, (_, index) => {
    const t = index / 48, follow = 1 - Math.exp(-3.2 * t)
    if (mode === 'follow') return { x: 60 + 500 * follow, y: 250 - 180 * follow, t }
    return { x: 60 + (mode === 'drift' ? 160 * t + 350 * t * t : 510 * t), y: 245 - 720 * t * (1 - t), t }
  })
}

// Solve y(u) - y(0) = b*u + c*u² with normalized time, so frame rate
// and the user's choice of animation length do not condition the matrix.
function solve(u: number[], values: number[], linear: boolean) {
  let aa = 0, ab = 0, bb = 0, ay = 0, by = 0
  for (const [i, a] of u.entries()) {
    const b = a * a, y = values[i] - values[0]
    aa += b; ab += a * b; bb += b * b; ay += a * y; by += b * y
  }
  const det = aa * bb - ab * ab
  if (aa <= 0 || det < 1e-6 * aa * bb) throw Error('采样时刻过于集中，请放慢速度重画。')
  return linear ? [ay / aa, 0] : [(ay * bb - by * ab) / det, (by * aa - ay * ab) / det]
}

export function fitTrajectory(target: Target, overrides: Motion = {}): Fit {
  const { mode, points, seconds, scale, focus } = target
  if (!(seconds >= 0.1 && seconds <= 20 && scale >= 0.01 && scale <= 1000)) throw Error('请设置有效的时长和比例。')
  if (points.length < 5 || points.length > 512 || points.some(p => ![p.x, p.y, p.t].every(Number.isFinite)))
    throw Error('请在画板上拖出一段连续轨迹。')
  const start = points[0], last = points.at(-1)!
  const delta = last.x - start.x, duration = last.t - start.t
  if (mode === 'jump' && Math.abs(delta) < 8) throw Error('需要一定的水平跨度。垂直运动可选「按时间加速」。')
  if (mode !== 'jump' && duration <= 0) throw Error('请保留不同采样时刻。')
  const u = points.map(p => mode === 'jump' ? (p.x - start.x) / delta : (p.t - start.t) / duration)
  if (u.some((v, i) => v < 0 || v > 1 || i && v < u[i - 1] - (mode === 'jump' ? 0.01 : 0)))
    throw Error('轨迹有折返，试试「按时间加速」。')
  const params: Motion = {}
  function at(t: number): Point {
    if (mode === 'follow') {
      const s = 1 - Math.exp(-params.rate! * t)
      return { x: start.x + (focus.x - start.x) * s, y: start.y + (focus.y - start.y) * s }
    }
    return { x: start.x + (params.vx! * t + (params.ax ?? 0) * t * t / 2) / scale,
      y: start.y + (-params.lift! * t + params.gravity! * t * t / 2) / scale }
  }
  function loss() {
    return points.reduce((sum, p, i) => {
      const sim = at(u[i] * seconds)
      return sum + (p.x - sim.x) ** 2 + (p.y - sim.y) ** 2
    }, 0) / points.length
  }
  if (mode === 'follow') {
    if (!(Math.hypot(focus.x - start.x, focus.y - start.y) >= 8)) throw Error('请把跟随目标放在起点以外。')
    const score = (k: number) => { params.rate = k; return loss() }
    let lo = 0, hi = 50 / seconds
    for (let i = 0; i < 60; i++) {
      const a = (2 * lo + hi) / 3, b = (lo + 2 * hi) / 3
      if (score(a) < score(b)) hi = b
      else lo = a
    }
    params.rate = (lo + hi) / 2
    if (params.rate * seconds < .01 || params.rate * seconds > 49.99) throw Error('跟随参数落在搜索边界，请检查目标点和时间。')
  } else {
    const [vx, ax] = solve(u, points.map(p => p.x), mode === 'jump')
    const [vy, gravity] = solve(u, points.map(p => p.y), false)
    params.vx = vx * scale / seconds
    params.lift = -vy * scale / seconds
    params.gravity = 2 * gravity * scale / seconds ** 2
    if (mode === 'drift') params.ax = 2 * ax * scale / seconds ** 2
    if (mode === 'jump' && (params.lift <= 0 || params.gravity <= 0 || params.lift >= params.gravity * seconds))
      throw Error('没有检测到完整的起跳与下落，请画带最高点的弧线。')
  }
  Object.assign(params, overrides)
  const steps = Math.ceil(seconds * 60)
  const path = Array.from({ length: steps + 1 }, (_, i) => at(Math.min(seconds, i / 60)))
  const end = path.at(-1)!
  return { params, path, error: Math.sqrt(loss()), end, landingError: Math.hypot(end.x - last.x, end.y - last.y),
    peak: (start.y - Math.min(...path.map(p => p.y))) * scale }
}

const ids: Record<Axis, string[]> = {
  vx: ['speed', 'move_speed', 'run_speed', 'velocity_x', 'horizontal_speed'],
  lift: ['jump_speed', 'jump_velocity', 'jump_force', 'lift'], gravity: ['gravity', 'gravity_y', 'fall_acceleration'],
  ax: ['acceleration', 'acceleration_x'], rate: ['follow_rate', 'camera_rate', 'follow_speed'],
}

export type Mapping = Partial<Record<Axis, string>>
export function suggestedMapping(parameters: GameTuningParameter[]) {
  return Object.fromEntries(Object.entries(ids).map(([axis, names]) => [axis, parameters.find(p => names.includes(p.id))?.id ?? ''])) as Mapping
}

export function mapTrajectory(fit: Fit, parameters: GameTuningParameter[], mapping: Mapping, invert: boolean,
    refined?: Record<string, number>) {
  const values: Record<string, number> = {}, overrides: Motion = {}, original: Motion = {}
  const rows = (Object.keys(fit.params) as Axis[]).map(axis => {
    const param = parameters.find(p => p.id === mapping[axis])
    const sign = axis === 'lift' && invert ? -1 : 1
    const desired = param && refined && Object.hasOwn(refined, param.id) ? refined[param.id] : fit.params[axis]! * sign
    if (!param) return { axis, desired }
    if (Object.hasOwn(values, param.id)) throw Error('一个游戏参数只能对应一个物理量。')
    if (desired < param.min - 1e-7 || desired > param.max + 1e-7) throw Error(labels[axis] + '超出「' + param.name + '」范围，请调整比例、时长或取消映射。')
    const value = +(param.min + Math.round((desired - param.min) / param.step + 1e-9) * param.step).toFixed(10)
    values[param.id] = value
    overrides[axis] = value * sign
    original[axis] = param.value * sign
    return { axis, desired, param, value }
  })
  return { rows, values, overrides, original, changed: rows.some(r => r.param && r.value !== r.param.value) }
}
