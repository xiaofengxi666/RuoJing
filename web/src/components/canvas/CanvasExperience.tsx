import { useEffect, useRef, useState, type PointerEvent } from 'react'
import { ChartNoAxesCombined, Check, LoaderCircle, Play, Plus, Save, Trash2 } from 'lucide-react'
import { API_BASE, api, errMsg } from '../../api'
import { draftKey, sameDraftValue } from '../../drafts'
import type { components } from '../../generated/creator-api'
import { useDraft } from '../../useDraft'
import { useUnsavedWorkspace } from '../../useWorkspaceRouter'
import { useConfirm } from '../shared/ConfirmDialog'
import './canvas-experience.css'

type Goal = components['schemas']['ExperienceGoal']
type Point = components['schemas']['ExperiencePoint']
type Grid = components['schemas']['ExperienceGrid']
type Report = components['schemas']['ExperienceReport']
type Sample = components['schemas']['ExperienceSample']
type State = components['schemas']['ExperienceState']
type Metric = 'reward' | 'loss'
type Bound = 'reward_min' | 'reward_max' | 'loss_min' | 'loss_max'
type Series = { label: string; sample: Sample; style: 'original' | 'search' | 'holdout' }
type GridDraft = { minimum: string; maximum: string; step: string }
type GoalDraft = { goal: Goal; base: Goal | null }

const INITIAL: Goal = {
  strategy: 'seek', reward_state: 'score', loss_event: 'lose', seeds: 6, first_seed: 1,
  points: [{ seconds: 10, reward_min: 75, reward_max: 100, loss_min: 0, loss_max: 40 }],
}
const RESULTS = { passed: '达标', missed: '未达标', unverified: '未验证' }
const NUMBER = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 3, useGrouping: false })
const fmt = (value: number) => NUMBER.format(value)
const finite = (input: string) => input.trim() ? Number(input) : NaN
const percent = (value: number) => `${fmt(value)}%`
const time = (value: number | null | undefined) => value == null ? '—' : `${fmt(value)} 秒`
const propertyKey = (p: State['properties'][number]) => `${p.path}:${p.target}`
const STRATEGY_NAMES: Record<string, string> = { seek: '寻路', random: '随机', idle: '静止' }
const lossLabel = (goal: Goal, rules = false) => goal.loss_event === 'death' ? (rules ? '首次受挫' : '玩家死亡') : '失败结算'

function isGoal(value: unknown): value is Goal {
  if (!value || typeof value !== 'object') return false
  const goal = value as Partial<Goal>
  return typeof goal.strategy === 'string' && typeof goal.reward_state === 'string'
    && (goal.loss_event === undefined || goal.loss_event === 'death' || goal.loss_event === 'lose') && typeof goal.seeds === 'number'
    && (goal.first_seed === undefined || typeof goal.first_seed === 'number')
    && Array.isArray(goal.points) && goal.points.length > 0 && goal.points.every(point => point && typeof point === 'object'
      && ['seconds', 'reward_min', 'reward_max', 'loss_min', 'loss_max'].every(key => typeof point[key as keyof Point] === 'number'))
}

const blankGoalDraft = () => null
const isGoalDraft = (value: unknown): value is GoalDraft => !!value && typeof value === 'object'
  && 'goal' in value && isGoal(value.goal) && 'base' in value && (value.base === null || isGoal(value.base))

function validGoal(goal: Goal) {
  const firstSeed = goal.first_seed ?? 1
  return /^[A-Za-z_一-鿿][A-Za-z_0-9一-鿿]{0,119}$/.test(goal.reward_state) &&
    Number.isInteger(goal.seeds) && goal.seeds >= 1 && goal.seeds <= 20 &&
    Number.isInteger(firstSeed) && firstSeed >= 1 && firstSeed + 2 * goal.seeds - 1 <= 0xffff_ffff &&
    goal.points.every((p, index) => p.seconds > (goal.points[index - 1]?.seconds ?? 0) && p.seconds <= 600 &&
      p.reward_min >= 0 && p.reward_min <= p.reward_max && p.reward_max <= 100 &&
      p.loss_min >= 0 && p.loss_min <= p.loss_max && p.loss_max <= 100)
}

function gridFor(property: State['properties'][number] | undefined, draft: GridDraft): Grid | undefined {
  if (!property) return
  const minimum = finite(draft.minimum), maximum = finite(draft.maximum), step = finite(draft.step)
  const intervals = (maximum - minimum) / step
  if (!Number.isFinite(step) || step <= 0 || intervals < 0 || intervals > 11 + 1e-9 ||
    !(Math.abs(intervals - Math.round(intervals)) <= 1e-9)) return
  return { file: property.path, target: property.target, expected: property.value, minimum, maximum, step }
}

export default function CanvasExperience({ pid, sourceState, sourcePending, designPending, openRequest }: {
  pid: string; sourceState: string; sourcePending: boolean; designPending: boolean; openRequest: number
}) {
  const details = useRef<HTMLDetailsElement>(null)
  const confirm = useConfirm()
  const [open, setOpen] = useState(false)
  const [loaded, setLoaded] = useState<{ data: State; at: string }>()
  const local = useDraft<GoalDraft | null>(draftKey(API_BASE || location.origin, pid, 'canvas', 'experience'), blankGoalDraft, isGoalDraft)
  const [propertyId, setPropertyId] = useState('')
  const [gridDraft, setGridDraft] = useState<GridDraft>({ minimum: '', maximum: '', step: '' })
  const [busy, setBusy] = useState<'save' | 'measure' | 'search' | 'apply' | null>(null)
  const [loadError, setLoadError] = useState('')
  const [error, setError] = useState('')
  const [status, setStatus] = useState('')
  const [previewError, setPreviewError] = useState('')
  const [refresh, setRefresh] = useState(0)
  useUnsavedWorkspace(!!local.value && !!local.warning)

  useEffect(() => {
    if (openRequest && details.current) {
      details.current.open = true
      details.current.scrollIntoView({ block: 'nearest' })
    }
  }, [openRequest])

  useEffect(() => {
    if (!open || busy) return
    let live = true
    setLoadError('')
    api.canvasExperience(pid).then(data => {
      if (!live) return
      setLoaded({ data, at: sourceState })
    }).catch(e => { if (live) setLoadError(errMsg(e)) })
    return () => { live = false }
  }, [pid, sourceState, open, busy, refresh])

  function editGoal(change: Partial<Goal>) {
    local.setValue(previous => ({ base: previous ? previous.base : state?.goal ?? null,
      goal: { ...(previous?.goal ?? goal), ...change } }))
    setStatus('')
  }
  function editPoint(index: number, change: Partial<Point>) {
    editGoal({ points: goal.points.map((point, i) => i === index ? { ...point, ...change } : point) })
  }

  const state = loaded?.data
  const savedGoal = state?.goal ?? { ...INITIAL, strategy: state?.strategies?.[0] ?? INITIAL.strategy }
  const goal = local.value?.goal ?? savedGoal
  const dirty = !!local.value && !sameDraftValue(savedGoal, goal)
  const remoteChanged = dirty && !!state && !sameDraftValue(local.value?.base, state.goal)
  const current = !!state && loaded?.at === sourceState && !loadError
  const property = state?.properties.find(p => propertyKey(p) === propertyId)
  const grid = gridFor(property, gridDraft)
  const report = state?.report
  const sameGoal = !!report && JSON.stringify(state?.goal) === JSON.stringify(report.goal)
  const comparing = sameGoal && !dirty
  const applied = !!report && report.source_revision !== report.candidate_revision && state?.source_revision === report.candidate_revision
  const onSource = !!report && state?.source_revision === report.source_revision
  const canApply = comparing && current && onSource && !designPending && !sourcePending &&
    report.best.status === 'passed' && report.holdout?.status === 'passed' && report.source_revision !== report.candidate_revision
  const series: Series[] = []
  if (report) {
    series.push({ label: '基线', sample: report.baseline, style: 'original' })
    if (report.parameter) series.push({ label: '最优候选', sample: report.best, style: 'search' })
    if (report.holdout) series.push({ label: '独立复验', sample: report.holdout, style: 'holdout' })
  }

  async function execute(action: NonNullable<typeof busy>) {
    if (!state || busy) return
    const draft = local.capture()
    if (action !== 'apply' && remoteChanged && !await confirm('已保存的目标曲线有更新。确定提交本机草稿并覆盖当前曲线吗？')) return
    setBusy(action)
    setError('')
    setStatus('')
    setPreviewError('')
    try {
      if (action === 'save') {
        const saved = await api.saveExperienceGoal(pid, goal)
        local.clearIfUnchanged(draft)
        setLoaded({ data: { ...state, goal: saved }, at: sourceState })
        setStatus('已保存目标曲线')
      } else if (action === 'apply' && report) {
        const result = await api.applyExperience(pid, report.id)
        setPreviewError(result.preview_error ?? '')
        setStatus(result.preview_error ? '参数已写回，预览生成失败。' : '参数已应用，预览已更新。')
        setLoaded({ data: { ...state, source_revision: report.candidate_revision }, at: sourceState })
      } else if (action === 'measure' || action === 'search') {
        const measured = await api.measureExperience(pid, { expected_source_revision: state.source_revision, goal,
          parameter: action === 'search' ? grid : undefined })
        local.clearIfUnchanged(draft)
        setLoaded({ data: { ...state, goal: measured.goal, report: measured }, at: sourceState })
      }
    } catch (e) { setError(errMsg(e)) }
    finally { setBusy(null) }
  }

  const rules = state?.runtime === 'rules'
  const strategies = state?.strategies ?? []
  const goalValid = validGoal(goal) && strategies.includes(goal.strategy)
  const ready = current && local.ready && goalValid && !busy && !sourcePending
  const last = goal.points.at(-1)!
  return <details ref={details} className="cv-balance cv-experience" onToggle={e => setOpen(e.currentTarget.open)}>
    <summary>体验曲线</summary>
    {open && <>
      {loadError && <div role="alert" className="cv-workbench-error">{loadError} <button className="btn" onClick={() => setRefresh(n => n + 1)}>重试</button></div>}
      {!state && !loadError && <p role="status" className="cv-hint">正在读取体验目标…</p>}
      {state && <>
        {state.detail && <p role="alert" className="cv-workbench-error">{state.detail}</p>}
        {rules && <p className="cv-hint">用 playtests/bots.js 在 src/rules.js 上批量试玩，时间按 bots.secondsPerAction 折算；调参只改 src/rules.json。</p>}
        {dirty && <p role="status" className="cv-hint">{local.warning || (local.writing ? '正在保存本机草稿…' : remoteChanged
          ? '已保存的目标曲线有更新。本机草稿仍可编辑。' : '本机已保留目标草稿，保存后应用到项目。')}</p>}
        <fieldset disabled={!!busy || !local.ready} className="cv-experience-fields">
          <div className="cv-experience-pair">
            <label>{rules ? '试玩策略' : '输入策略'} <select value={goal.strategy} onChange={e => editGoal({ strategy: e.target.value })}>
              {!strategies.includes(goal.strategy) && <option value={goal.strategy}>{goal.strategy}（不可用）</option>}
              {strategies.map(name => <option key={name} value={name}>{STRATEGY_NAMES[name] ?? name}</option>)}
            </select></label>
            <label>失败事件 <select value={goal.loss_event ?? 'lose'} onChange={e => editGoal({ loss_event: e.target.value as Goal['loss_event'] })}>
              <option value="lose">失败结算</option><option value="death">{rules ? '首次受挫' : '玩家死亡'}</option>
            </select></label>
            <label>首次奖励状态 <input value={goal.reward_state} maxLength={120} onChange={e => editGoal({ reward_state: e.target.value })} /></label>
            <label>每组种子数 <input type="number" min={1} max={20} value={goal.seeds || ''} onChange={e => editGoal({ seeds: e.target.valueAsNumber })} /></label>
          </div>
          <div className="cv-experience-plots">
            <Curve title="首次奖励累计比例" metric="reward" points={goal.points} series={comparing ? series : []} edit={busy || !local.ready ? undefined : editPoint} />
            <Curve title={`${lossLabel(goal, rules)}累计比例`} metric="loss" points={goal.points} series={comparing ? series : []} edit={busy || !local.ready ? undefined : editPoint} />
          </div>
          <div className="cv-experience-legend"><span data-series="target">目标区间</span>
            {comparing && series.filter(s => s.sample.points?.length).map(s => <span key={s.style} data-series={s.style}>{s.label}</span>)}
          </div>
          <table className="cv-experience-targets">
            <thead><tr><th scope="col">时间（秒）</th><th scope="col">奖励 %</th><th scope="col">{lossLabel(goal, rules)} %</th><th scope="col"><span className="cv-experience-sr">删除</span></th></tr></thead>
            <tbody>{goal.points.map((point, index) => <tr key={index}>
              <td><EditNumber label={`目标 ${index + 1} 时间`} value={point.seconds} min={0.001} max={600} onChange={seconds => editPoint(index, { seconds })} /></td>
              <td><div className="cv-experience-range">{(['reward_min', 'reward_max'] as const).map((key, i) => <EditNumber key={key}
                label={`目标 ${index + 1} 奖励${i ? '上限' : '下限'}`} value={point[key]} min={0} max={100} onChange={value => editPoint(index, { [key]: value })} />)}</div></td>
              <td><div className="cv-experience-range">{(['loss_min', 'loss_max'] as const).map((key, i) => <EditNumber key={key}
                label={`目标 ${index + 1} ${lossLabel(goal, rules)}${i ? '上限' : '下限'}`} value={point[key]} min={0} max={100} onChange={value => editPoint(index, { [key]: value })} />)}</div></td>
              <td><button className="btn cv-experience-icon" aria-label={`删除时间点 ${index + 1}`} title="删除时间点" disabled={goal.points.length === 1}
                onClick={() => editGoal({ points: goal.points.filter((_, i) => i !== index) })}><Trash2 size={13} /></button></td>
            </tr>)}</tbody>
          </table>
          <div className="cv-workbench-actions cv-experience-actions">
            <button className="btn" disabled={goal.points.length >= 12 || !(last.seconds < 600)} onClick={() => editGoal({ points: [...goal.points, { ...last, seconds: Math.min(600, last.seconds + 10) }] })}><Plus size={14} />时间点</button>
            <button className="btn" disabled={!current || !goalValid || !dirty} onClick={() => void execute('save')}><Save size={14} />保存目标</button>
            {dirty && <button className="btn" onClick={async () => {
              const draft = local.capture()
              if (await confirm('放弃本机的体验目标草稿？')) local.clearIfUnchanged(draft)
            }}>放弃草稿</button>}
            <button className="btn" disabled={!ready} onClick={() => void execute('measure')}><Play size={14} />测量当前版本</button>
          </div>
          {!goalValid && <p role="status" className="cv-hint">选择可用的策略，填写奖励状态和种子数，时间须递增，比例下限须小于或等于上限。</p>}

          <details className="cv-experience-search">
            <summary>自动调参</summary>
            <label>数值绑定 <select value={propertyId} onChange={e => setPropertyId(e.target.value)}>
              <option value="">选择数值属性</option>
              {state.properties.map(p => <option key={propertyKey(p)} value={propertyKey(p)}>{p.target} = {fmt(p.value)} · {p.path}</option>)}
            </select></label>
            {property && <div className="cv-experience-triple">
              {(['minimum', 'maximum', 'step'] as const).map((key, i) => <label key={key}>{['最小值', '最大值', '步长'][i]}
                <input type="number" step="any" value={gridDraft[key]} onChange={e => setGridDraft({ ...gridDraft, [key]: e.target.value })} />
              </label>)}
            </div>}
            {property && !grid && <p className="cv-hint">范围两端须落在步长上，每次最多比较 12 个刻度。</p>}
            <button className="btn" disabled={!ready || !grid} onClick={() => void execute('search')}><ChartNoAxesCombined size={14} />搜索并独立复验</button>
          </details>
        </fieldset>

        {busy && <p role="status" className="cv-experience-status"><LoaderCircle size={14} className="spin" />
          {{ save: '正在保存目标…', measure: '正在测量当前版本…', search: '正在比较候选并独立复验…', apply: '正在应用参数和生成预览…' }[busy]}</p>}
        {status && <p role="status">{status}</p>}
        {error && <p role="alert" className="cv-workbench-error">{error}</p>}
        {previewError && <p role="alert" className="cv-workbench-error">{previewError}</p>}
        {designPending && <p className="cv-hint">画布有待同步修改，测量使用已写入工程的数值。</p>}
        {report && <>
          {!sameGoal && <p role="status">目标已更新，请重新测量。</p>}
          {!onSource && !applied && <p role="status">源码已更新，请重新测量。</p>}
          <ReportDetails report={report} series={series} stale={!sameGoal || (!onSource && !applied)} />
          <div className="cv-workbench-actions cv-experience-actions">
            {canApply && <button className="btn" disabled={!!busy} onClick={() => void execute('apply')}><Check size={14} />应用 {report.parameter?.target} = {fmt(report.best_value!)}</button>}
            {applied && <span className="cv-experience-status"><Check size={14} />已应用到当前源码</span>}
            {applied && previewError && <button className="btn" disabled={!!busy || sourcePending} onClick={() => void execute('apply')}>重试生成预览</button>}
          </div>
        </>}
      </>}
    </>}
  </details>
}

function EditNumber({ label, value, min, max, onChange }: {
  label: string; value: number; min: number; max: number; onChange: (value: number) => void
}) {
  return <input aria-label={label} type="number" step="any" min={min} max={max}
    value={Number.isFinite(value) ? value : ''} onChange={e => onChange(e.target.valueAsNumber)} />
}

const WIDTH = 288, HEIGHT = 96, LEFT = 34, RIGHT = WIDTH - 13, TOP = 10, BOTTOM = HEIGHT - 20

function Curve({ title, metric, points, series, edit }: {
  title: string; metric: Metric; points: Point[]; series: Series[]; edit?: (i: number, change: Partial<Point>) => void
}) {
  const [drag, setDrag] = useState<{ index: number; bound: Bound }>()
  const plot = useRef<SVGSVGElement>(null)
  const min = `${metric}_min` as Bound, max = `${metric}_max` as Bound
  const horizon = Math.max(0, ...points.map(p => Number.isFinite(p.seconds) ? p.seconds : 0)) || 1
  const x = (seconds: number) => LEFT + Math.max(0, seconds) / horizon * (RIGHT - LEFT)
  const y = (value: number) => BOTTOM - Math.max(0, Math.min(value, 100)) / 100 * (BOTTOM - TOP)
  const targets = points.flatMap((p, index) => Number.isFinite(p.seconds) && Number.isFinite(p[min]) && Number.isFinite(p[max]) ? [{ p, index }] : [])
  const edge = (key: Bound) => targets.map(({ p }) => `${x(p.seconds)},${y(p[key])}`)
  const adjust = (e: PointerEvent<SVGSVGElement>) => {
    if (!drag || !edit || !plot.current) return
    const rect = plot.current.getBoundingClientRect()
    const at = (e.clientY - rect.top) * HEIGHT / rect.height
    const value = Math.round(Math.min(100, Math.max(0, 100 * (BOTTOM - at) / (BOTTOM - TOP))))
    const point = points[drag.index]
    if (point) edit(drag.index, { [drag.bound]: drag.bound === min ? Math.min(value, point[max]) : Math.max(value, point[min]) })
  }
  return <figure className="cv-experience-curve">
    <figcaption>{title}</figcaption>
    <svg ref={plot} viewBox={`0 0 ${WIDTH} ${HEIGHT}`} role="img" aria-label={title} preserveAspectRatio="none"
      onPointerMove={adjust} onPointerUp={() => setDrag(undefined)} onPointerCancel={() => setDrag(undefined)}>
      {[0, 50, 100].map(value => <g key={value} className="cv-experience-axis">
        <line x1={LEFT} y1={y(value)} x2={RIGHT} y2={y(value)} />
        <text x={LEFT - 5} y={y(value)} dy=".34em" textAnchor="end">{value}%</text>
      </g>)}
      <text x={LEFT} y={HEIGHT - 5}>0</text>
      <text x={RIGHT} y={HEIGHT - 5} textAnchor="end">{fmt(horizon)} 秒</text>
      <polygon className="cv-experience-band" points={[...edge(min), ...edge(max).reverse()].join(' ')} />
      {targets.map(({ p, index }) => <line className="cv-experience-target" key={index} x1={x(p.seconds)} y1={y(p[min])} x2={x(p.seconds)} y2={y(p[max])} />)}
      {series.map(({ sample, style, label }) => <g key={style} data-series={style} className="cv-experience-series">
        <polyline points={sample.points?.map(p => `${x(p.seconds)},${y(p[metric])}`).join(' ')} />
        {sample.points?.map(p => <circle key={p.seconds} cx={x(p.seconds)} cy={y(p[metric])} r={2.8}>
          <title>{label} · {time(p.seconds)} · {percent(p[metric])}</title></circle>)}
      </g>)}
      {targets.flatMap(({ p, index }) => [min, max].map(bound => <circle key={`${index}-${bound}`} className="cv-experience-handle"
        cx={x(p.seconds) + (bound === min ? -4 : 4)} cy={y(p[bound])} r={3.5} data-editable={!!edit}
        onPointerDown={e => { if (edit) { e.currentTarget.setPointerCapture(e.pointerId); setDrag({ index, bound }); e.preventDefault() } }}>
        <title>{time(p.seconds)} · {bound === min ? '下限' : '上限'} {percent(p[bound])}</title></circle>))}
    </svg>
  </figure>
}

function ReportDetails({ report, series, stale }: { report: Report; series: Series[]; stale: boolean }) {
  const accepted = report.best.status === 'passed' && report.holdout?.status === 'passed'
  const verdict = accepted ? '达标' : report.best.status === 'unverified' || report.holdout?.status === 'unverified' ? '未验证' : '未达标'
  return <div className="cv-experience-report">
    <h4>{stale ? '历史报告 · ' : report.parameter ? '候选体验验收' : '体验验收'}{verdict}</h4>
    <small>源码 <code>{report.source_revision.slice(0, 10)}</code>{report.parameter && report.best_value != null &&
      <> · {report.parameter.target} {fmt(report.parameter.expected)} → {fmt(report.best_value)}</>}</small>
    <table><thead><tr><th scope="col">样本</th><th scope="col">结果</th><th scope="col">局数</th><th scope="col">未结算</th></tr></thead>
      <tbody>{series.map(({ sample, label, style }) => <tr key={style}><th scope="row">{label}</th><td>{RESULTS[sample.status]}</td>
        <td>{sample.episodes?.length ?? 0}</td><td>{sample.episodes?.filter(e => e.outcome === 'unfinished').length ?? 0}</td></tr>)}</tbody></table>
    <details>
      <summary>时间点与逐局证据</summary>
      {series.map(({ label, sample, style }) => <div key={style} className="cv-experience-evidence">
        <h4>{label} · 种子 {sample.first_seed}{sample.episodes && sample.episodes.length > 1 ? `–${sample.first_seed + sample.episodes.length - 1}` : ''}</h4>
        {sample.detail && <p className="cv-workbench-error">{sample.detail}</p>}
        {!!sample.points?.length && <table><thead><tr><th>截止</th><th>首次奖励</th><th>{lossLabel(report.goal)}</th></tr></thead>
          <tbody>{sample.points.map((p, index) => {
            const target = report.goal.points[index]
            return <tr key={p.seconds}><th scope="row">{time(p.seconds)}</th>
              <td>{percent(p.reward)}<small>{fmt(target.reward_min)}–{percent(target.reward_max)}</small></td>
              <td>{percent(p.loss)}<small>{fmt(target.loss_min)}–{percent(target.loss_max)}</small></td></tr>
          })}</tbody></table>}
        {!!sample.episodes?.length && <table><thead><tr><th>种子</th><th>首奖</th><th>死亡</th><th>结算</th></tr></thead>
          <tbody>{sample.episodes.map(e => <tr key={e.seed}><th scope="row">{e.seed}</th><td>{time(e.firstReward)}</td><td>{time(e.firstDeath)}</td>
            <td>{e.outcome === 'unfinished' ? '未结算' : `${e.outcome === 'win' ? '胜利' : '失败'} · ${time(e.elapsed)}`}</td></tr>)}</tbody></table>}
      </div>)}
    </details>
    {report.parameter && report.trials.length > 0 && <details>
      <summary>候选比较（{report.trials.length}）</summary>
      <table><thead><tr><th>{report.parameter.target}</th><th>总偏差</th><th>结果</th></tr></thead>
        <tbody>{report.trials.map(trial => <tr key={trial.value}><th scope="row">{fmt(trial.value)}</th>
          <td>{trial.distance == null ? '—' : fmt(trial.distance)}</td><td>{RESULTS[trial.status]}{trial.detail && <small>{trial.detail}</small>}</td></tr>)}</tbody></table>
    </details>}
  </div>
}
