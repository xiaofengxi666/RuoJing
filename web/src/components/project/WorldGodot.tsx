import type { WorldModel } from '../../types'

type Observation = NonNullable<WorldModel['native']>
type Alternative = NonNullable<Observation['alternatives']>[number]

function comparison(primary: Observation, route: Alternative) {
  if (!route.comparable_steps) return '没有相同步号、节点和属性的观测点，无法对照。'
  if (route.first_difference == null) return `可比的 ${route.comparable_steps} 步结束值一致。`
  const index = route.first_difference - 1
  const base = primary.steps[index], other = route.steps[index]
  return `首次差异在第 ${route.first_difference} 步 · ${base.node === '.' ? '主场景' : base.node} · ${base.property}　主路线 ${JSON.stringify(base.after)}，此路线 ${JSON.stringify(other.after)}`
}

type Props = {
  native?: Observation | null
  observing: boolean
  names: ReadonlyMap<string, string>
  choose: (id: string) => void
}

export default function WorldGodot({ native, observing, names, choose }: Props) {
  const alternatives = native?.alternatives ?? []
  function steps(route: Observation | Alternative, prefix: string, first?: number | null) {
    return <>
      {route.steps.map(step => {
        const id = prefix + step.step
        return <div key={id} className={step.step === first ? 'world-godot-difference' : undefined}>
          <button type="button" disabled={!names.has(id)} onClick={() => choose(id)}>
            第 {step.step} 步 · {step.action}</button>
          <span>{step.node === '.' ? '主场景' : step.node} · {step.property}　{JSON.stringify(step.before)} → {JSON.stringify(step.after)}</span>
          <small>第 {step.start_frame} 至 {step.end_frame} 帧</small>
        </div>
      })}
      <small title={route.report_sha}>记录 {route.report_sha.slice(0, 12)} · 构建 {route.build_sha.slice(0, 12)} · {route.fps} 帧/秒</small>
    </>
  }
  return <section className="world-decision world-godot" aria-label="Godot 逻辑观测">
    <div><strong>原生场景 · 仅逻辑</strong>
      <small>在独立副本中运行 ruojing-playtest.json。可用 alternatives 添加两条对照路线。不检查画面，不计入交付。</small></div>
    {observing && <p role="status">正在用 Godot 无头运行并核对各步属性…</p>}
    {native && <>
      <details>
        <summary>主路线 · {native.steps.length} 步 · {native.scene} · Godot {native.engine_version}</summary>
        {steps(native, 'godot:step:')}
      </details>
      {alternatives.length > 0 && <small>按相同步号、节点和属性比较步骤结束值。输入和帧数可能不同。</small>}
      {alternatives.map((route, index) => <details key={route.name} className="world-godot-alternative">
        <summary>{route.name} · {route.steps.length} 步 · {comparison(native, route)}</summary>
        {steps(route, 'godot:alt:' + (index + 1) + ':step:', route.first_difference)}
      </details>)}
    </>}
  </section>
}
