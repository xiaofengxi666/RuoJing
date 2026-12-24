import { useId } from 'react'
import { format, type Platform, type Scenario } from '../../world-rules'

type Pair<T extends Scenario['kind']> = { before: Extract<Scenario, { kind: T }>; after: Extract<Scenario, { kind: T }> }
const X = 64, Y = 16, W = 474, H = 174

function tick(value: number) {
  const n = +value.toPrecision(3)
  return String(n).length <= 5 ? String(n) : n.toExponential(0).replace('+', '')
}

function Axes({ xMax, yMax, yMin = 0, unit }: { xMax: number; yMax: number; yMin?: number; unit: string }) {
  return <g className="rule-axes">
    {[0, 1, 2, 3, 4].map(i => {
      const x = X + W * i / 4, y = Y + H * i / 4
      return <g key={i}>
        <line x1={x} x2={x} y1={Y} y2={Y + H}/>
        <line x1={X} x2={X + W} y1={y} y2={y}/>
        <text x={x} y={Y + H + 25} textAnchor={i === 4 ? 'end' : 'middle'}>{tick(xMax * i / 4)}{i === 4 && ' ' + unit}</text>
        <text x={X - 9} y={y + 4} textAnchor="end">{tick(i === 4 ? yMin : yMax - (yMax - yMin) * i / 4)}</text>
      </g>
    })}
  </g>
}

function JumpPlot({ before, after, platforms }: Pair<'jump'> & { platforms: Platform[] }) {
  const id = useId()
  const arcs = [before, after].map(s => ({ ...s, end: Math.max(s.flight, ...s.landings.map(l => l.time ?? 0)) }))
  const xMax = Math.max(...arcs.map(a => a.end * a.vx), ...platforms.map(p => p.distance + p.width)) * 1.04
  const yMax = Math.max(...arcs.map(a => a.peak), ...platforms.map(p => p.height)) * 1.16
  const yMin = Math.min(0, ...platforms.map(p => p.height)) * 1.12
  const x = (value: number) => X + W * value / xMax
  const y = (value: number) => Y + H * (yMax - value) / (yMax - yMin)
  return <svg viewBox="0 0 558 228" role="img" aria-label="以起跳点为原点的基准和试算轨迹，横轴为距离，纵轴为高度，单位像素">
    <defs><linearGradient id={id} x1="0" x2="0" y1="0" y2="1">
      <stop offset="0" stopColor="var(--brand-strong)" stopOpacity=".22"/>
      <stop offset="1" stopColor="var(--brand-strong)" stopOpacity=".015"/>
    </linearGradient></defs>
    <Axes xMax={xMax} yMax={yMax} yMin={yMin} unit="px"/>
    <path className="rule-horizon" d={`M${X} ${y(0)}h${W}`}/>
    {arcs.map((a, index) => {
      const end = a.vx * a.end, height = a.lift * a.end - a.gravity * a.end ** 2 / 2
      const curve = `M${X} ${y(0)} Q${x(end / 2)} ${y(a.lift * a.end / 2)} ${x(end)} ${y(height)}`
      return <g key={index} className={index ? 'rule-next' : 'rule-base'}>
        {!!index && <path d={curve + ' V' + y(0) + ' Z'} fill={`url(#${id})`}/>}
        <path className="rule-curve" d={curve}/>
        <circle cx={x(a.range / 2)} cy={y(a.peak)} r={4}/>
        <circle cx={x(a.range)} cy={y(0)} r={4}/>
      </g>
    })}
    {platforms.map((p, i) => <g key={i} className="rule-platform" data-hit={after.landings[i].state === 'land'}>
      <title>平台 {i + 1} · {p.distance} – {format(p.distance + p.width)} px</title>
      <rect x={x(p.distance)} y={y(p.height)} width={Math.max(1, W * p.width / xMax)} height="6" rx="2"/>
      {W * p.width / xMax >= 23 && <text x={x(p.distance + p.width / 2)} y={y(p.height) - 9} textAnchor="middle">P{i + 1}</text>}
    </g>)}
  </svg>
}

function CombatPlot({ before, after }: Pair<'combat'>) {
  const series = [before, after]
  const maxHp = Math.max(1, before.hp, after.hp)
  const end = (s: typeof after) => s.time === null ? 0 : Math.min(s.time, s.delay + 31 * s.interval)
  const maxMs = Math.max(1, ...series.map(end)) * 1.06
  const y = (value: number) => Y + H * (1 - value / maxHp)
  const clipped = series.some(s => s.hits && s.hits > 32)
  return <>
    <svg viewBox="0 0 558 228" role="img" aria-label="目标剩余生命随时间变化，横轴为毫秒，纵轴为生命值">
      <Axes xMax={maxMs} yMax={maxHp} unit="ms"/>
      {series.map((s, i) => {
        let path = `M${X} ${y(s.hp)}`
        for (let hit = 0; hit < Math.min(32, s.hits ?? 0); hit++) {
          const x = X + W * (s.delay + hit * s.interval) / maxMs
          path += ` H${x} V${y(Math.max(0, s.hp - (hit + 1) * s.damage))}`
        }
        if (!s.hits || s.hits <= 32) path += ' H' + (X + W)
        return <g key={i} className={i ? 'rule-next' : 'rule-base'}>
          <path className="rule-curve" d={path}/>
          {s.time !== null && s.time <= end(s) && <circle cx={X + W * s.time / maxMs} cy={Y + H} r="4"/>}
        </g>
      })}
    </svg>
    {clipped && <small>曲线最多画出每组前 32 次命中，数值按完整战斗计算。</small>}
  </>
}

function ResourcePlot({ before, after }: Pair<'resource'>) {
  const max = Math.max(before.stock, after.stock, before.needed, after.needed, 1)
  return <div className="rule-stock" role="img" aria-label="两组可用资源和计划用量，竖线表示可用总量">
    {[before, after].map((s, i) => <div key={i} className={i ? 'rule-next' : 'rule-base'}>
      <p>{i ? '试算' : '基准'}用量 <b>{format(s.needed)} / {format(s.stock)}</b>
        <span>{s.deficit ? '缺 ' + format(s.deficit) : '余 ' + format(s.balance)}</span></p>
      <div><i style={{ width: Math.min(s.needed, s.stock) / max * 100 + '%' }}/>
        <em style={{ width: s.deficit / max * 100 + '%' }}/><b style={{ left: s.stock / max * 100 + '%' }}/></div>
    </div>)}
  </div>
}

export default function WorldRuleChart({ before, after, platforms }: { before: Scenario; after: Scenario; platforms: Platform[] }) {
  return <figure className="rule-chart">
    <figcaption>
      <strong>{after.kind === 'jump' ? '跳跃轨迹' : after.kind === 'combat' ? '目标剩余生命' : '计划用量与库存'}</strong>
      <span className="rule-base">基准</span><span className="rule-next">试算</span>
    </figcaption>
    {before.kind === 'jump' && after.kind === 'jump' && <JumpPlot before={before} after={after} platforms={platforms}/>}
    {before.kind === 'combat' && after.kind === 'combat' && <CombatPlot before={before} after={after}/>}
    {before.kind === 'resource' && after.kind === 'resource' && <ResourcePlot before={before} after={after}/>}
  </figure>
}
