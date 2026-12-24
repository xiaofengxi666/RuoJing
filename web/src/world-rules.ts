import type { components } from './generated/creator-api'

export type Source = components['schemas']['RuleSource']
export type Slot = Source['slot']
export type RuleKind = 'jump' | 'combat' | 'resource'
export type Platform = { distance: number; width: number; height: number }
export const slots: Record<RuleKind, Slot[]> = {
  jump: ['lift', 'gravity', 'vx'],
  combat: ['hp', 'power', 'armor', 'interval', 'delay'],
  resource: ['stock', 'cost', 'uses'],
}
export const ruleFields: Record<Slot, [string, string, number]> = {
  lift: ['起跳速度', 'px/s', 450], gravity: ['重力加速度', 'px/s²', 700], vx: ['水平速度', 'px/s', 200],
  hp: ['目标生命', '点', 100], power: ['单次伤害', '点', 25], armor: ['固定减伤', '点', 5],
  interval: ['攻击间隔', 'ms', 500], delay: ['首次命中', 'ms', 0],
  stock: ['可用资源', '点', 12], cost: ['单次消耗', '点', 1], uses: ['计划次数', '次', 10],
}
export const defaultPlatforms: Platform[] = [
  { distance: 240, width: 35, height: 0 }, { distance: 280, width: 40, height: 0 },
]
const positive = new Set<Slot>(['lift', 'gravity', 'vx', 'interval'])
const scale = 1_000_000
const fixed = (n: number) => BigInt(Math.round(n * scale))
const plain = (n: bigint) => Number(n) / scale

function validate(n: number, label: string, min = 0) {
  if (!Number.isFinite(n) || n < min || n > scale)
    throw Error(label + '需在 ' + min + ' 到 1000000 之间')
  if (Math.abs(plain(fixed(n)) - n) > Number.EPSILON * Math.abs(n))
    throw Error(label + '最多保留六位小数')
}

export function checkValue(slot: Slot, value: number, source?: Source) {
  const [name] = ruleFields[slot]
  validate(value, name, positive.has(slot) ? 0.000001 : 0)
  if (slot === 'uses' && !Number.isInteger(value)) throw Error('计划次数需为整数')
  if (source?.tuning) {
    const { min, max, step } = source.tuning
    const raw = value / source.factor
    const offset = (raw - min) / step
    // Avoid subtracting large, nearly equal floats for fine-grained tuning tables.
    const onGrid = [min, step].every(n => plain(fixed(n)) === n) && plain(fixed(raw)) === raw
      ? (fixed(raw) - fixed(min)) % fixed(step) === 0n
      : Math.abs(offset - Math.round(offset)) <= 1e-8
    if (raw < min || raw > max || !onGrid)
      throw Error(name + '需符合配表范围和步长')
  }
  return value
}

export function jump({ lift, gravity, vx }: { lift: number; gravity: number; vx: number }, platforms: Platform[]) {
  checkValue('lift', lift); checkValue('gravity', gravity); checkValue('vx', vx)
  const v = fixed(lift), g = fixed(gravity), speed = fixed(vx)
  const landings = platforms.map(({ distance, width, height }) => {
    validate(distance, '平台距离'); validate(width, '平台宽度', 0.000001); validate(height, '平台高度', -scale)
    const d = v * v - 2n * g * fixed(height)
    if (d < 0n) return { state: 'high' as const, x: null, time: null }
    // Compare the descending root with both edges before rounding it for display.
    // An exact tangent or edge contact counts as a hit in this point model.
    const relative = (edge: bigint) => {
      const offset = edge * g - speed * v
      if (offset < 0n) return -1
      const diff = offset * offset - speed * speed * d
      return diff < 0n ? -1 : diff > 0n ? 1 : 0
    }
    const state = relative(fixed(distance)) > 0 ? 'short' as const :
      relative(fixed(distance) + fixed(width)) < 0 ? 'over' as const : 'land' as const
    const time = (lift + Math.sqrt(Number(d)) / scale) / gravity
    return { state, x: vx * time, time }
  })
  const flight = 2 * lift / gravity
  return { kind: 'jump' as const, lift, gravity, vx, flight, range: vx * flight, peak: lift ** 2 / (2 * gravity), landings }
}

export function combat({ hp, power, armor, interval, delay }:
  { hp: number; power: number; armor: number; interval: number; delay: number }) {
  checkValue('hp', hp); checkValue('power', power); checkValue('armor', armor)
  checkValue('interval', interval); checkValue('delay', delay)
  const amount = power > armor ? fixed(power) - fixed(armor) : 0n
  const damage = plain(amount)
  const hits = !hp ? 0 : !amount ? null : Number((fixed(hp) + amount - 1n) / amount)
  const time = hits === null ? null : !hits ? 0 : plain(fixed(delay) + BigInt(hits - 1) * fixed(interval))
  return { kind: 'combat' as const, hp, damage, hits, time, interval, delay, dps: damage * 1000 / interval }
}

export function resource({ stock, cost, uses }: { stock: number; cost: number; uses: number }) {
  checkValue('stock', stock); checkValue('cost', cost); checkValue('uses', uses)
  const needed = fixed(cost) * BigInt(uses)
  const limit = !cost ? null : Number(fixed(stock) / fixed(cost))
  const completed = Math.min(uses, limit ?? uses)
  const spent = fixed(cost) * BigInt(completed)
  return { kind: 'resource' as const, stock, cost, uses, limit, completed, needed: plain(needed),
    spent: plain(spent), balance: plain(fixed(stock) - spent), deficit: Math.max(0, plain(needed - fixed(stock))) }
}

export type Scenario = ReturnType<typeof jump | typeof combat | typeof resource>
export type Values = Record<Slot, number>

export function solve(kind: RuleKind, values: Values, platforms: Platform[]): Scenario {
  if (kind === 'jump') return jump(values, platforms)
  if (kind === 'combat') return combat(values)
  return resource(values)
}

export function testRule(check: components['schemas']['RuleComparison'], value: number) {
  const [left, right] = check.reversed ? [check.limit, value] : [value, check.limit]
  switch (check.operator) {
    case '>': return left > right
    case '>=': return left >= right
    case '<': return left < right
    case '<=': return left <= right
    case '!=': case '!==': return left !== right
    default: return left === right
  }
}

export function preferredRule(sources: Source[], parameter?: string) {
  const options = Object.keys(slots) as RuleKind[]
  const selected = parameter && sources.find(s => s.tuning?.id === parameter)
  const score = (kind: RuleKind) => slots[kind].filter(slot => sources.some(source => source.slot === slot)).length
  return (selected && options.find(k => slots[k].includes(selected.slot))) || options.sort((a, b) => score(b) - score(a))[0]
}

export function suggestedSource(sources: Source[], slot: Slot, parameter?: string) {
  const eligible = sources.filter(source => source.slot === slot)
  const tuning = eligible.filter(source => source.tuning)
  // Keep ambiguous constants manual. A selected tuning node has explicit priority.
  return tuning.find(s => s.tuning?.id === parameter) ?? (tuning.length === 1 ? tuning[0] :
    eligible.length === 1 ? eligible[0] : undefined)
}

export function format(n: number) {
  if (n && (Math.abs(n) < 0.01 || Math.abs(n) >= 1e8)) return String(+n.toPrecision(6))
  return String(+n.toFixed(2))
}
