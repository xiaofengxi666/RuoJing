import type { GameTuningParameter, TuningGuide } from './types'

export type TuningValues = Record<string, number>
type Repair = { parameter: GameTuningParameter; value: number }
type Check = { status: 'unknown' | 'won' | 'unreachable'; actions: string[]; fixes: Repair[]; weakWin?: boolean }

// Match the build-time Cartesian product by ID, even after a creator reorders the sliders.
function choice(parameters: GameTuningParameter[], guide: TuningGuide, values: TuningValues) {
  let index = 0
  for (const id of guide.axes) {
    const p = parameters.find(field => field.id === id)
    if (!p) return
    const value = values[id] ?? p.value
    const offset = (value - p.min) / p.step
    if (!Number.isInteger(offset) || value < p.min || value > p.max) return
    index = index * (1 + (p.max - p.min) / p.step) + offset
  }
  return guide.choices[index]
}

export function checkTuning(parameters: GameTuningParameter[], guide: TuningGuide | null | undefined, values: TuningValues): Check {
  const id = guide && choice(parameters, guide, values)
  if (!guide || id == null || !guide.routes[id]) return { status: 'unknown', actions: [], fixes: [] }
  const actions = guide.routes[id]
  if (actions.length) return { status: 'won', actions, fixes: [], weakWin: guide.weak_wins?.includes(id) }

  // Offer the nearest winning tick for each single slider, keeping every other value intact.
  const fixes: Repair[] = []
  for (const parameter of parameters) {
    const { id, min, max, step } = parameter
    const current = values[id] ?? parameter.value
    for (let distance = step; distance <= max - min; distance += step) {
      const value = [current - distance, current + distance].find(v => {
        if (v < min || v > max) return false
        const candidate = choice(parameters, guide, { ...values, [id]: v })
        return candidate != null && guide.routes[candidate]?.length
      })
      if (value !== undefined) {
        fixes.push({ parameter, value })
        break
      }
    }
  }
  return { status: 'unreachable', actions: [], fixes }
}

const labels: Record<string, string> = {
  left: '左', right: '右', up: '上', down: '下', ahead: '前',
  west: '西渠', middle: '中渠', east: '东渠', 'open-sluice': '开闸',
}
export const actionNames = (steps: string[]) => steps.map(id => labels[id] ?? id).join(' → ')

export function unreachableReason(values: TuningValues, fixes: Repair[] = []) {
  if ('route_length' in values) return `全程最多获得 ${values.route_length * values.gust_yield} 点气流，目标为 ${values.lift_goal} 点。`
  // Both budgets are monotone, so the nearest winning tick is also the minimum.
  const shield = fixes.find(f => f.parameter.id === 'shield_limit')
  if (shield) return `守住三波至少需要 ${shield.value} 点屏障，当前只有 ${values.shield_limit} 点。`
  if ('surge' in values) return '当前的风机配置和来潮强度下，没有一种布置能守住三波。'
  const limit = fixes.find(f => f.parameter.id === 'slide_limit')
  if (limit) return `抵达旗标至少需要 ${limit.value} 步滑行额度，当前只有 ${values.slide_limit} 步。`
  return '没有一条路线能在用完滑行额度前抵达旗标。'
}
