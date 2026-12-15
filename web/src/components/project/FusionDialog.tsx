import { useEffect, useRef, useState } from 'react'
import { ArrowLeft, ArrowUpRight, Check, CircleAlert, CircleCheck, GitFork, GitMerge, LoaderCircle, Play, ShieldCheck } from 'lucide-react'
import { api, errMsg } from '../../api'
import { approvedReplay, demoTiming, explainField, fusionChanges, fusionDraft, fusionWarnings, nextSetting, orderedPaths, validSetting, type Adopted, type Demonstration } from '../../parallel-play'
import type { FusionRequest, FusionResult, FusionTrial, GameTuning, GameTuningParameter, WorldModel } from '../../types'
import { worldSources } from '../../world-model'
import Modal from '../shared/Modal'
import { ResourceImage, ResourceLink } from '../shared/Resource'
import ParallelReadings, { LaneOutcome } from './ParallelReadings'
import './parallel-studio.css'

type Props = {
  pid: string; model: Pick<WorldModel, 'revision' | 'routes'>; tuning: GameTuning; disabled: boolean
  initial?: Demonstration | { demo: Demonstration['demo']; edit?: never; branch: string }
    | { routeId: string; demo?: never; edit?: never }
  onClose: () => void; onBack: () => void; onRecord?: () => void
  onAskFix?: (text: string) => void; onAdopted: Adopted
}
type Setting = { item: GameTuningParameter; raw: string }
type Slot = FusionTrial['slot']
const titles = { A: '原版', B: '只改第一项', C: '只改第二项', D: '两项融合' }

function editor(item: GameTuningParameter, direction: -1 | 1, value?: number) {
  return { item, raw: String(value ?? nextSetting(item, direction)) }
}

function Axis({ slot, edit: { item, raw }, other, parameters, onEdit }: {
  slot: 'B' | 'C'; edit: Setting; other: string; parameters: GameTuningParameter[]; onEdit: (edit: Setting) => void
}) {
  const valid = validSetting(item, raw)
  return <div className="fusion-axis">
    <label>{slot} · {titles[slot]}<select value={item.id}
      onChange={event => onEdit(editor(parameters.find(p => p.id === event.target.value)!, slot === 'B' ? 1 : -1))}>
      {parameters.map(p => <option key={p.id} value={p.id} disabled={p.id === other}>{p.name} · {p.value}{p.unit}</option>)}
    </select></label>
    <label>改为<input type="number" min={item.min} max={item.max} step={item.step} value={raw} aria-label={slot + ' 候选值'}
      aria-invalid={!valid} onChange={event => onEdit({ item, raw: event.target.value })}/></label>
    <small>{item.min} – {item.max}{item.unit} · 步长 {item.step}{!valid && ' · 请换一个有效刻度'}</small>
  </div>
}

function Matrix({ result, parameters, selected, step, disabled, choose, seek, branch, field, setField }: {
  result: FusionResult; parameters: GameTuningParameter[]; selected: Slot; step: number; disabled: boolean
  choose: (slot: Slot) => void; seek: (index: number) => void; branch: string
  field: string; setField: (path: string) => void
}) {
  const { actions, trials, review, request } = result
  const previous = useRef(review)
  const summary = useRef<HTMLElement>(null)
  useEffect(() => {
    if (review && previous.current !== review) summary.current?.scrollIntoView({ block: 'nearest' })
    previous.current = review
  }, [review])
  const states = trials.map(trial => trial.states[step] ?? {})
  const paths = orderedPaths(states)
  const path = field || paths[0]
  const issues = review?.checks.filter(check => check.problem).length ?? 0
  const parameterName = (id: string) => parameters.find(item => item.id === id)?.name || id
  const observation = path && explainField(trials, path, step, parameterName(request.left.id), parameterName(request.right.id))
  return <>
    <div className="fusion-route">
      <strong>{branch || result.source_name}{request.route_id && <small> · {request.route_id.slice(-8)}</small>}</strong>
      <span>{result.device === 'mobile' ? '手机' : '桌面'} · 种子 {result.seed} · {result.guard_count} 条回归要求</span>
      <details><summary>同一路线 · {actions.length} 步</summary><p>{actions.join(' → ')}</p></details>
    </div>
    <div className="parallel-scrub">
      <label>{step ? `第 ${step} 步` : '初始状态'}<input type="range" min={0} max={actions.length} disabled={disabled}
        value={step} aria-label="查看融合步骤" onChange={event => seek(Number(event.target.value))}/></label>
      <span>{step ? actions[step - 1] : '尚未操作'}</span>
      <button type="button" className="text-button" disabled={disabled} onClick={() => seek(actions.length)}>看结尾</button>
    </div>
    <div className="parallel-games fusion-matrix">{trials.map((trial, index) => {
      const { slot, frames, first_difference: first } = trial
      const changes = fusionChanges(result.request, slot, parameters)
      return <article key={trial.id} data-selected={selected === slot} data-slot={slot}>
        <button type="button" className="parallel-lane" disabled={disabled || slot === 'A'} aria-pressed={selected === slot}
          onClick={() => choose(slot)}>
          <strong>{slot} · {titles[slot]}{selected === slot && <Check size={15}/>}</strong>
          <LaneOutcome fields={states[index]}/>
        </button>
        <div className="fusion-changes">{changes.length ? changes.map(line => <span key={line}>{line}</span>) : '保持原参数'}</div>
        {frames[step] ? <ResourceLink className="fusion-shot" href={frames[step]} target="_blank" title="查看原始截图">
          <ResourceImage src={frames[step]} alt={`${slot} 版第 ${step} 步截图`}/></ResourceLink>
          : <div className="fusion-shot">此步未采集画面</div>}
        <div className="parallel-caption">
          {first === null ? <span>{!trial.comparable ? '无法可靠对照' : slot === 'A' ? '对照组' : '所测状态相同'}</span>
            : <button type="button" className="text-button" disabled={disabled} onClick={() => { choose(slot); seek(first) }}>
              <GitFork size={14}/>{first ? `第 ${first} 步首次不同` : '初始状态已不同'}</button>}
          <ResourceLink href={trial.report_url} target="_blank" aria-label={slot + ' 版报告'}>报告 <ArrowUpRight size={12}/></ResourceLink>
        </div>
        {trial.problem && <p className="fusion-issue">{trial.problem}</p>}
      </article>
    })}</div>
    {path && <div className="fusion-observation">
      <label>本步实测<select aria-label="解读状态字段" value={path} disabled={disabled} onChange={event => setField(event.target.value)}>
        {[...new Set([path, ...paths])].map(key => <option key={key} value={key}>{key}</option>)}
      </select></label>
      <span>{observation ? observation.text : '四版观测不全，暂时无法对照这个字段。'}</span>
      {observation && observation.first !== null && <button type="button" className="text-button" disabled={disabled}
        onClick={() => { setField(path); seek(observation.first!) }}>
        {observation.first ? `字段首次不同 · 第 ${observation.first} 步` : '该字段初始值不同'}</button>}
    </div>}
    <ParallelReadings step={step} states={states} focus={path}/>
    {review && <section className="fusion-review" data-passed={review.passed} ref={summary}>
      <strong role="status">{review.passed ? <CircleCheck size={16}/> : <CircleAlert size={16}/>}
        {review.slot} 版{review.passed ? '独立复跑与回归通过' : '复验未通过，保留原版'}
        <small>共 {review.checks.length} 项，{issues ? `${issues} 项未通过` : '全部通过'}</small></strong>
      {review.checks.slice().sort((a, b) => Number(!!b.problem) - Number(!!a.problem)).map(check => <div key={check.report_url} data-failed={!!check.problem}>
        <span>{check.name} · {check.device === 'mobile' ? '手机' : '桌面'}</span><b>{check.problem || '通过'}</b>
        <ResourceLink href={check.report_url} target="_blank">报告 <ArrowUpRight size={12}/></ResourceLink>
      </div>)}
    </section>}
  </>
}

export default function FusionDialog({ pid, model, tuning, disabled, initial, onClose, onBack, onRecord, onAskFix, onAdopted }: Props) {
  const { parameters } = tuning
  const branch = initial && 'branch' in initial ? initial.branch : ''
  const sample = initial && 'routeId' in initial ? initial.routeId : ''
  const first = parameters.find(item => item.id === initial?.edit?.id) ?? parameters[0]
  const [left, setLeft] = useState(() => editor(first, 1, initial?.edit?.value))
  const [right, setRight] = useState(() => editor(parameters.find(p => p.id !== first.id)!, -1))
  const [demo, setDemo] = useState(initial?.demo)
  const [route, setRoute] = useState(initial?.demo ? 'live' : sample || model.routes[0]?.id || '')
  const [result, setResult] = useState<FusionResult>()
  const [selected, setSelected] = useState<Slot>('D')
  const [step, setStep] = useState(0)
  const [field, setField] = useState('')
  const [error, setError] = useState('')
  const [pending, setPending] = useState<'read' | 'run' | 'verify' | 'save' | ''>(initial ? '' : 'read')
  const [confirm, setConfirm] = useState(false)
  const timing = demo && demoTiming(demo.events)
  const stale = disabled || tuning.current_revision !== model.revision || (!!result && result.request.expected_revision !== model.revision)
  const blocked = !!pending || stale
  const current = result?.trials.find(trial => trial.slot === selected)
  const approved = result && current && approvedReplay(result, current, model.revision)
  const validAxes = left.item.id !== right.item.id && validSetting(left.item, left.raw) && validSetting(right.item, right.raw)
  const valid = validAxes && (route === 'live' ? timing?.canFuse : model.routes.some(item => item.id === route))
  const axes = { left: { id: left.item.id, value: Number(left.raw) }, right: { id: right.item.id, value: Number(right.raw) } }
  const warnings = !result && validAxes && !stale ? fusionWarnings(tuning, axes) : []
  const change = result && fusionChanges(result.request, selected, parameters).join('、')

  function show(data: FusionResult) {
    setResult(data)
    setField('')
    setStep(data.actions.length)
    setSelected(data.review?.slot ?? data.trials.slice(1).reverse().find(trial => !trial.problem)?.slot ?? 'D')
    const request = data.request
    if (request.demo) setDemo(request.demo)
    setRoute(request.demo ? 'live' : request.route_id ?? '')
    for (const [edit, update] of [[request.left, setLeft], [request.right, setRight]] as const) {
      const item = parameters.find(p => p.id === edit.id)
      if (item) update(editor(item, 1, edit.value))
    }
  }

  useEffect(() => {
    if (initial) return
    const request = new AbortController()
    void api.latestFusion(pid, request.signal).then(data => { if (data && !request.signal.aborted) show(data) })
      .catch(reason => { if (!request.signal.aborted) setError(errMsg(reason)) })
      .finally(() => { if (!request.signal.aborted) setPending('') })
    return () => request.abort()
  }, [pid, model.revision, initial])

  async function run() {
    if (blocked || !valid) return
    setError(''); setPending('run')
    const body: FusionRequest = {
      expected_revision: model.revision, ...(route === 'live' ? { demo } : { route_id: route }),
      ...axes,
    }
    try { show(await api.compareFusion(pid, body)) }
    catch (reason) { setError(errMsg(reason)) }
    finally { setPending('') }
  }

  async function verify() {
    if (blocked || !current || current.problem || current.slot === 'A') return
    setError(''); setPending('verify')
    try { setResult(await api.verifyFusion(pid, { expected_revision: model.revision, evidence_id: current.id })) }
    catch (reason) { setError(errMsg(reason)) }
    finally { setPending('') }
  }

  async function apply() {
    if (blocked || !confirm || !approved) return
    setError(''); setPending('save')
    try {
      const updated = await api.applyFusion(pid, { expected_revision: model.revision, evidence_id: approved })
      const fields = current?.states.at(-1)
      const source = result?.request.demo
      onAdopted(updated, source && fields ? { demo: source, fields, revision: updated.current_revision } : undefined)
    }
    catch (reason) { setError(errMsg(reason)); setConfirm(false); setResult(value => value && { ...value, review: null }) }
    finally { setPending('') }
  }

  return <Modal wide className="parallel-studio fusion-studio" title={<><GitMerge size={19}/> 平行宇宙 <small>四组融合</small></>}
    onClose={() => { if (pending !== 'save') onClose() }} footer={confirm ? <>
      <span className="fusion-confirm">{selected} 版 · {change}。将保存参数并重新加载游戏，可在「调参数」撤销。</span>
      <button type="button" className="secondary" disabled={!!pending} onClick={() => setConfirm(false)}>取消</button>
      <button type="button" className="primary fusion-apply" disabled={blocked || !approved} onClick={() => void apply()}>
        <Check size={15}/>{pending === 'save' ? '正在保存…' : '确认采用并重载'}</button>
    </> : <>
      <button type="button" className="secondary fusion-back" disabled={!!pending} onClick={onBack}><ArrowLeft size={14}/> {branch ? '时光机' : sample ? '世界模型' : '现场试玩'}</button>
      {result && onAskFix && <button type="button" className="text-button" disabled={blocked}
        onClick={() => onAskFix(fusionDraft(result, step, parameters, field))}>生成评估草稿</button>}
      {result && (approved ? <button type="button" className="primary fusion-keep" disabled={blocked} onClick={() => setConfirm(true)}>采用 {selected} 版</button>
        : <button type="button" className="primary fusion-verify" disabled={blocked || !current || !!current.problem} onClick={() => void verify()}>
          {pending === 'verify' ? <LoaderCircle className="spin" size={15}/> : <ShieldCheck size={15}/>}复验 {selected} 版</button>)}
    </>}>
    {stale && <p role="alert">工程已更新或正在制作，请刷新后再试。</p>}
    {pending === 'read' ? <p role="status">正在核对本版上一次实验…</p> : result ? <>
      <div className="fusion-summary">
        <span>点选 B、C 或 D，比对同一步的结果。复验会独立重跑原版、所选版本和全部回归要求。</span>
        <button type="button" className="text-button fusion-edit" disabled={blocked || confirm}
          onClick={() => { setResult(undefined); setError('') }}>调整对照条件</button>
      </div>
      <Matrix result={result} parameters={parameters} selected={selected} step={step} disabled={blocked || confirm} branch={branch}
        choose={slot => { setSelected(slot); setError('') }} seek={setStep} field={field} setField={setField}/>
      {pending === 'verify' && <p role="status">正在为 {selected} 版复跑并检查 {result.guard_count} 条回归要求。完成前不改工程。</p>}
    </> : !demo && !model.routes.length ? <section className="parallel-empty">
      <h3>先演示一段操作</h3><p>在「现场试玩」操作后点「用这段示范做融合」，或去时光机录一条对照路线。</p>
      {onRecord && <button type="button" className="secondary" disabled={blocked} onClick={onRecord}>去时光机</button>}
    </section> : <>
      <h3>两项改动放在一起，结果会怎样？</h3>
      <p className="parallel-hint">同一路线、设备和种子，分别试玩原版 A、单项改动 B 与 C，再试玩两项都改的 D。预演不修改工程。</p>
      <fieldset className="fusion-setup" disabled={blocked}>
        <label>对照路线<select value={route} onChange={event => setRoute(event.target.value)}>
          {demo && <option value="live">{branch || '现场示范'} · {demo.events.length} 步 · 种子 {demo.seed}</option>}
          {!demo && !model.routes.some(item => item.id === route) && <option value="">原路线已不可用，请重新选择</option>}
          {model.routes.map(item => <option key={item.id} value={item.id}>{worldSources[item.source]} · {item.name} · {item.device === 'mobile' ? '手机' : '桌面'} · 种子 {item.seed ?? 123} · {item.id.slice(-8)}</option>)}
        </select></label>
        {route === 'live' && demo && timing && timing.steps !== demo.events.length &&
          <small className="fusion-waits">回放会插入 {timing.steps - demo.events.length} 次等待。下方报告按含等待的 {timing.steps} 步编号。</small>}
        <Axis slot="B" edit={left} other={right.item.id} parameters={parameters} onEdit={setLeft}/>
        <Axis slot="C" edit={right} other={left.item.id} parameters={parameters} onEdit={setRight}/>
        <button type="button" className="primary fusion-run" disabled={blocked || !valid} onClick={() => void run()}>
          {pending === 'run' ? <LoaderCircle className="spin" size={15}/> : <Play size={15}/>} 开始四组对照</button>
        {warnings.length > 0 && <div role="status" className="fusion-proof">
          {warnings.map(line => <p key={line}>{line}</p>)}
          <small>依据本版模板的全部参数组合。仍可查看四组对照，已证无解的版本不能采用。</small>
        </div>}
      </fieldset>
      {pending === 'run' && <p role="status">正在运行四个独立页面并核对截图。关闭后仍会继续，可稍后重新打开。</p>}
    </>}
    {error && <p role="alert">{error}</p>}
    <small className="parallel-hint">路线最多 40 步、20 秒操作预算。对照和复验只覆盖所测行为，不替代交付验收。</small>
  </Modal>
}
