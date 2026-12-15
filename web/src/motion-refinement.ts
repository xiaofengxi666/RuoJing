import type { Measurement } from './motion-measure'
import type { GameTuningParameter } from './types'

type Values = Record<string, number>
type Trial = { values: Values; result: Measurement }
type Knob = Pick<GameTuningParameter, 'id' | 'min' | 'max' | 'step'>
type RunBatch = (values: Values[]) => Promise<Measurement[]>
export type Refinement = { tested: number; best?: Trial; selected?: boolean }

// The analytic fit ignores collision, drag and the game's update order. Probe
// the actual game on its declared parameter grid before offering an alternative.
export async function refineMotion(
  parameters: Knob[], initial: Values, original: Measurement, fitted: Measurement, run: RunBatch,
): Promise<Refinement> {
  const controls = parameters.filter(p => Object.hasOwn(initial, p.id))
  if (!controls.length || controls.length > 4 || Object.keys(initial).length !== controls.length)
    throw Error('参数映射已变化，请重新测量。')
  const signature = (values: Values) => JSON.stringify(controls.map(p => values[p.id]))
  const trials = new Map<string, Trial>()
  trials.set(signature(initial), { values: initial, result: fitted })

  function move(values: Values, p: Knob, count: number): Values {
    const maxSteps = Math.floor((p.max - p.min) / p.step + 1e-8)
    const index = Math.round((values[p.id] - p.min) / p.step) + count
    const next = p.min + Math.min(maxSteps, Math.max(0, index)) * p.step
    return { ...values, [p.id]: +next.toFixed(10) }
  }
  async function sample(batch: Values[]) {
    const unique = new Map(batch.map(v => [signature(v), v]))
    const todo = [...unique.values()].filter(v => !trials.has(signature(v)))
    if (!todo.length) return
    const results = await run(todo)
    if (results.length !== todo.length) throw Error('实测微调缺少部分样本，请重试。')
    todo.forEach((values, i) => trials.set(signature(values), { values, result: results[i] }))
  }
  function choose() {
    // A trajectory that lands farther away cannot replace the drawn target.
    return [...trials.values()].filter(({ result }) =>
      result.error + .05 < Math.min(fitted.error, original.error) &&
      result.landingError <= fitted.landingError + 1e-6)
      .sort((a, b) => a.result.error - b.result.error || a.result.landingError - b.result.landingError)[0]
  }
  function loss(values: Values) {
    return trials.get(signature(values))!.result.error ** 2
  }

  const probes = controls.map(p => {
    const radius = Math.max(1, Math.round(.04 * Math.abs(initial[p.id]) / p.step))
    return { p, radius, low: move(initial, p, -radius), high: move(initial, p, radius) }
  })
  await sample(probes.flatMap(({ low, high }) => [low, high]))
  let estimated = initial, combined = initial
  for (const { p, radius, low, high } of probes) {
    // Fit a one-dimensional parabola only for a symmetric, convex bracket.
    // At a boundary simply try the better of the actual neighbors.
    const a = loss(low), b = loss(initial), c = loss(high)
    const curvature = a + c - 2 * b
    const best = a < b && a <= c ? low : c < b ? high : initial
    const symmetric = Math.abs(high[p.id] - low[p.id] - 2 * radius * p.step) <= 1e-7
    const offset = symmetric && curvature > 1e-8
      ? Math.round(radius * Math.min(2, Math.max(-2, (a - c) / (2 * curvature))))
      : Math.round((best[p.id] - initial[p.id]) / p.step)
    estimated = move(estimated, p, offset)
    combined = { ...combined, [p.id]: best[p.id] }
  }
  // Every estimate, including simultaneous changes, must be played.
  await sample([estimated, combined])
  const center = choose()?.values ?? initial
  await sample(controls.flatMap(p => [move(center, p, -1), move(center, p, 1)]))
  const best = choose()
  const tested = trials.size - 1
  if (!best) return { tested }
  const again = await run([{}, initial, best.values])
  if (again.length !== 3 || [original, fitted, best.result].some((expected, i) =>
      JSON.stringify(expected.path) !== JSON.stringify(again[i].path))) {
    throw Error('微调复跑时轨迹发生变化。请核对种子、加载时机和坐标，未使用微调值。')
  }
  return { tested, best }
}
