import { useEffect, useRef, useState } from 'react'
import { ArrowDown, ArrowRight, ArrowUp, ArrowUpRight, Boxes, Crosshair, FileCode2, Plus, RotateCcw, Route, X } from 'lucide-react'
import { api, errMsg } from '../../api'
import type { components } from '../../generated/creator-api'
import type { IterationDraft, WorldModel } from '../../types'
import { checkValue, defaultPlatforms, format, preferredRule, ruleFields, slots, solve, suggestedSource, testRule,
  type RuleKind, type Scenario, type Slot, type Source, type Values } from '../../world-rules'
import type { SourceLocation } from '../canvas/RuntimeEntityTrace'
import TuningImpactDialog from './TuningImpactDialog'
import WorldRuleChart from './WorldRuleChart'
import './world-rules.css'

type Props = {
  pid: string
  model: WorldModel
  web: boolean
  disabled: boolean
  parameter?: string
  goal: string
  onClose: () => void
  onOpenSource?: (source: SourceLocation) => void
  onDraft?: (draft: IterationDraft) => void
}
type Catalog = components['schemas']['WorldRules']
type Row = { base: string; proposed: string; source?: Source }
type Rows = Record<Slot, Row>
type Target = { distance: string; width: string; height: string }

const modes = {
  jump: { icon: Route, title: '跳跃可达性', main: 'lift', hint: '水平匀速、重力恒定，以角色脚底为点。各平台从同一起点独立计算，忽略阻挡和二段跳。' },
  combat: { icon: Crosshair, title: '伤害与击杀', main: 'power', hint: '每击扣除固定减伤，最低为 0。假设全部命中，无暴击、回复或无敌帧。首次命中后才计算攻击间隔。' },
  resource: { icon: Boxes, title: '资源消耗', main: 'cost', hint: '每次先支付固定费用，余额不足时停止。未计入补给、返还和额外损耗。' },
} as const
const platformLabels = { distance: '起点距离', width: '宽度', height: '相对高度' }
const landingLabels = { land: '可落地', short: '距离不足', over: '越过平台', high: '高度不足' }
const num = (s: string) => s.trim() ? Number(s) : NaN
const raw = (value: number, source: Source) => +(value / source.factor).toPrecision(15)
const initialTargets = () => defaultPlatforms.map(p => ({ distance: String(p.distance), width: String(p.width), height: String(p.height) }))

function makeRow(slot: Slot, source?: Source, suggest = false): Row {
  const value = source ? +(source.value * source.factor).toPrecision(15) : ruleFields[slot][2]
  const base = String(value)
  let proposed = base
  if (suggest) {
    const step = source?.tuning ? source.tuning.step * source.factor : slot === 'lift' ? 50 : slot === 'power' ? 5 : 1
    for (const direction of [1, -1]) {
      const option = +(value + direction * step).toPrecision(15)
      try { checkValue(slot, option, source); proposed = String(option); break } catch { /* Try the other side. */ }
    }
  }
  return { base, proposed, source }
}

function initialRows(sources: Source[], parameter?: string) {
  const rows = {} as Rows
  for (const kind of Object.keys(slots) as RuleKind[]) {
    const selected = sources.find(s => s.tuning && s.tuning.id === parameter && slots[kind].includes(s.slot))
    const main = selected?.slot ?? modes[kind].main
    for (const key of slots[kind]) rows[key] = makeRow(key, suggestedSource(sources, key, parameter), key === main)
  }
  return rows
}

function calculate(kind: RuleKind, rows: Rows, targets: Target[]) {
  try {
    const baseline = {} as Values, proposed = {} as Values
    for (const slot of slots[kind]) {
      const row = rows[slot]
      baseline[slot] = checkValue(slot, num(row.base), row.source)
      proposed[slot] = checkValue(slot, num(row.proposed), row.source)
    }
    const platforms = targets.map(p => ({ distance: num(p.distance), width: num(p.width), height: num(p.height) }))
    return { before: solve(kind, baseline, platforms), after: solve(kind, proposed, platforms), platforms }
  } catch (error) { return { error: errMsg(error) } }
}

function metrics(result: Scenario) {
  switch (result.kind) {
    case 'jump': return [['同高落点', format(result.range) + ' px'], ['最高点', format(result.peak) + ' px'], ['同高滞空', format(result.flight) + ' s']]
    case 'combat': return [['每击伤害', format(result.damage)], ['所需命中', result.hits === null ? '无法击杀' : result.hits + ' 次'],
      ['击杀耗时', result.time === null ? '无法击杀' : format(result.time) + ' ms']]
    case 'resource': return [['能执行', result.completed + ' 次'], ['实际消耗', format(result.spent)], ['剩余资源', format(result.balance)]]
  }
}

function Output({ before, after }: { before: Scenario; after: Scenario }) {
  const prior = metrics(before)
  return <div className="rule-outcome" aria-live="polite">
    <div className="rule-metrics">{metrics(after).map(([label, value], i) => <div key={label}>
      <small>{label}</small><b>{value}</b><span>基准 {prior[i][1]}</span>
    </div>)}</div>
    {before.kind === 'jump' && after.kind === 'jump' && <div className="rule-landings">
      {after.landings.map((landing, i) => <div key={i} data-state={landing.state}>
        <span>P{i + 1}</span><span>{landingLabels[before.landings[i].state]}</span><ArrowRight size={14}/>
        <b>{landingLabels[landing.state]}</b>
        <small>{landing.x === null ? '未触及平台高度' : '下降交点 ' + format(landing.x) + ' px'}</small>
      </div>)}
    </div>}
    {after.kind === 'combat' && <p>连续攻击每秒伤害 <b>{format(after.dps)}</b>，首次命中在 {format(after.delay)} ms。</p>}
    {after.kind === 'resource' && <p>{after.limit === null ? '单次免费，次数不限' : '最多可支付 ' + after.limit + ' 次'}
      {after.deficit > 0 ? '，完成计划还缺 ' + format(after.deficit) + '。' : '，足以完成计划。'}</p>}
  </div>
}

function Numbers({ slot, row, sources, update }: {
  slot: Slot; row: Row; sources: Source[]; update: (row: Row) => void
}) {
  const options = sources.filter(s => s.slot === slot)
  const [name, standard] = ruleFields[slot]
  const { source } = row
  const p = source?.tuning
  const unit = source?.factor === 1000 ? standard : p?.unit || standard
  const limits = p && source ? { min: p.min * source.factor, max: p.max * source.factor, step: p.step * source.factor } : { step: 'any' }
  return <div className="rule-number" data-slot={slot}>
    <div><b>{name}</b> <small>{unit}</small>
      {options.length > 0 && <select aria-label={name + '来源'} title={source?.symbol} value={source ? options.indexOf(source) : -1}
        onChange={e => update(makeRow(slot, options[+e.target.value]))}>
        <option value={-1}>{options.length > 1 ? '选择来源' : '自填'}</option>
        {options.map((s, i) => <option key={i} value={i}>{s.tuning ? '配表' : '常量'} · {s.symbol}
          {!s.tuning && ' · ' + s.sites[0].path}</option>)}
      </select>}
    </div>
    <input aria-label={name + '基准值'} type="number" step="any" value={row.base} readOnly={!!source}
      onChange={e => update({ ...row, base: e.target.value })}/>
    <input aria-label={name + '试算值'} type="number" {...limits} value={row.proposed}
      data-changed={num(row.base) !== num(row.proposed)} onChange={e => update({ ...row, proposed: e.target.value })}/>
    {p && source && <label className="rule-scale">
      <small>{format(p.min * source.factor)}</small>
      <input aria-label={name + '滑块'} type="range" {...limits} value={row.proposed || row.base}
        onChange={e => update({ ...row, proposed: e.target.value })}/>
      <small>{format(p.max * source.factor)}</small>
    </label>}
  </div>
}

function Platforms({ targets, update }: { targets: Target[]; update: (list: Target[]) => void }) {
  return <section className="rule-platforms">
    <h4>目标平台 <small>示例 · px</small>
      <button className="text-button" type="button" disabled={targets.length >= 5}
        onClick={() => update([...targets, { distance: '320', width: '50', height: '-50' }])}><Plus size={14}/>新增</button>
    </h4>
    <div><span/>{Object.values(platformLabels).map(label => <small key={label}>{label}</small>)}</div>
    {targets.map((p, i) => <div key={i}><span>P{i + 1}</span>
      {(Object.keys(p) as (keyof Target)[]).map(key => <input key={key} type="number" step="any"
        aria-label={'平台' + (i + 1) + platformLabels[key]} value={p[key]} onChange={e => update(
          targets.map((t, j) => i === j ? { ...t, [key]: e.target.value } : t))}/>)}
      <button type="button" title="移除平台" aria-label={'移除平台' + (i + 1)} disabled={targets.length === 1}
        onClick={() => update(targets.filter((_, j) => j !== i))}><X size={14}/></button>
    </div>)}
    <small>相对高度向上为正。落在边缘也算接触。</small>
  </section>
}

function References({ rows, kind, onOpenSource, preview, valid }: {
  rows: Rows; kind: RuleKind; onOpenSource: Props['onOpenSource']; preview: (id: string, value: number) => void; valid: boolean
}) {
  const bound = slots[kind].filter(k => rows[k].source)
  if (!bound.length) return null
  return <section className="rule-references">
    <h4><FileCode2 size={15}/>工程依据 <small>静态读取，条件是否执行需实测</small></h4>
    {bound.map(slot => {
      const { source, base, proposed } = rows[slot]
      if (!source) return null
      const next = raw(num(proposed), source)
      const parameter = source.tuning
      return <div key={slot}>
        <div className="rule-site">
          <b>{ruleFields[slot][0]}</b><code>{source.symbol}</code>
          <small>{parameter ? 'tuning.json' : '脚本常量'} · {source.value} {parameter?.unit}</small>
          {valid && parameter && source.value !== next && <button type="button" className="text-button rule-preview"
            onClick={() => preview(parameter.id, next)}>预查此改动 <ArrowUpRight size={14}/></button>}
        </div>
        {!source.sites.length && <small>未定位到源码读取位置。</small>}
        {source.sites.map((site, i) => {
          const test = site.comparison
          const args = test && [source.symbol, test.limit]
          if (test?.reversed) args?.reverse()
          return <div className="rule-site" key={i}>
            <button className="text-button" type="button" disabled={!onOpenSource} onClick={() => onOpenSource?.({
              file: site.path, line: site.line, column: site.column, symbol: source.symbol,
            })}>{site.path}:{site.line}:{site.column} <ArrowUpRight size={13}/></button>
            {test && args && <code>{args.join(' ' + test.operator + ' ')}</code>}
            {valid && test && <b className="rule-threshold">
              {testRule(test, raw(num(base), source)) ? '真' : '假'} → {testRule(test, next) ? '真' : '假'}
            </b>}
          </div>
        })}
      </div>
    })}
  </section>
}

function Workbench({ data, ...props }: Props & { data: Catalog }) {
  const { sources } = data
  const [kind, setKind] = useState(() => preferredRule(sources, props.parameter))
  const [rows, setRows] = useState(() => initialRows(sources, props.parameter))
  const [targets, setTargets] = useState(initialTargets)
  const [preview, setPreview] = useState<{ id: string; value: number }>()
  const controls = useRef<HTMLDivElement>(null)
  const results = useRef<HTMLElement>(null)
  const active = slots[kind]
  const linked = active.filter(key => rows[key].source).length
  const result = calculate(kind, rows, targets)
  const reset = () => {
    const next = initialRows(sources, props.parameter)
    setRows(previous => ({ ...previous, ...Object.fromEntries(active.map(k => [k, { ...next[k], proposed: next[k].base }])) }))
    if (kind === 'jump') setTargets(initialTargets())
  }
  return <>
    <div className="rule-head" ref={controls}>
      <nav aria-label="推演类型">{(Object.keys(modes) as RuleKind[]).map(key => {
        const Icon = modes[key].icon
        return <button key={key} type="button" data-rule={key} aria-pressed={kind === key} onClick={() => setKind(key)}>
          <Icon size={16}/>{modes[key].title}</button>
      })}</nav>
      <span>{linked ? '来自工程 ' + linked + ' / ' + active.length + ' 项' : '示例参数 · 可自行输入'}</span>
      <button type="button" className="rule-scroll" onClick={() => results.current?.scrollIntoView({ block: 'start' })}>
        查看结果 <ArrowDown size={14}/>
      </button>
    </div>
    {props.parameter && !sources.some(s => s.tuning?.id === props.parameter) &&
      <p className="world-note">未识别参数 {props.parameter} 的用途。请确认下方来源或自行输入。</p>}
    {data.warnings.map(w => <p className="world-note" key={w}>{w}</p>)}
    <div className="rule-body" key={kind}>
      <aside className="rule-controls">
        <h4>推演条件 <button type="button" className="text-button" onClick={reset}><RotateCcw size={13}/>重置</button></h4>
        <small>{linked ? '按名称与单位匹配，可切换来源。' : '可编辑基准和试算值。'}试算不改工程。</small>
        <div className="rule-number rule-heading"><span>参数</span><span>基准</span><span>试算</span></div>
        {active.map(slot => <Numbers key={slot} slot={slot} row={rows[slot]} sources={sources}
          update={next => setRows(old => ({ ...old, [slot]: next }))}/>)}
        {kind === 'jump' && <Platforms targets={targets} update={setTargets}/>}
      </aside>
      <section className="rule-results" ref={results} aria-label="试算结果">
        {result.before && result.after && result.platforms ? <>
          <WorldRuleChart before={result.before} after={result.after} platforms={result.platforms}/>
          <Output before={result.before} after={result.after}/>
        </> : <p role="alert">{result.error}</p>}
        <p className="rule-assumption">{modes[kind].hint}</p>
        <button type="button" className="text-button rule-scroll" onClick={() => controls.current?.scrollIntoView({ block: 'start' })}>
          <ArrowUp size={14}/> 返回推演条件
        </button>
        <References kind={kind} rows={rows} onOpenSource={props.onOpenSource} valid={!!result.after}
          preview={(id, value) => setPreview({ id, value })}/>
      </section>
    </div>
    {preview && <TuningImpactDialog pid={props.pid} revision={data.revision} canvasRevision={data.canvas_revision}
      disabled={props.disabled} initialParameter={preview.id} initialValue={preview.value} goal={props.goal} onBack={() => setPreview(undefined)}
      onClose={props.onClose} onOpenSource={props.onOpenSource} onDraft={props.onDraft}/>}
  </>
}

export default function WorldRules(props: Props) {
  const { pid, model, web, disabled } = props
  const [data, setData] = useState<Catalog>()
  const [error, setError] = useState('')
  useEffect(() => {
    if (disabled) return
    const request = new AbortController()
    setData(undefined); setError('')
    if (!web) {
      setData({ revision: model.revision, canvas_revision: model.canvas_revision, sources: [], warnings: [] })
      return
    }
    void api.worldRules(pid, { expected_revision: model.revision, expected_canvas_revision: model.canvas_revision },
      request.signal).then(result => { if (!request.signal.aborted) setData(result) })
      .catch(reason => { if (!request.signal.aborted) setError(errMsg(reason)) })
    return () => request.abort()
  }, [pid, model, disabled, web])
  if (disabled) return null
  if (error) return <p role="alert">{error}</p>
  if (!data) return <p role="status">正在核对调参表和脚本常量…</p>
  return <section className="world-rules"><Workbench data={data} {...props}/></section>
}
