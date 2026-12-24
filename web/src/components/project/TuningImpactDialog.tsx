import { useEffect, useRef, useState } from 'react'
import { ArrowLeft, ArrowUpRight, FileCode2, GitFork, PenLine } from 'lucide-react'
import { api, errMsg } from '../../api'
import { expectedState, nearbyValue, replayInput, tuningDraft } from '../../tuning-impact'
import type { GameTuningParameter, IterationDraft, TuningImpact } from '../../types'
import type { SourceLocation } from '../canvas/RuntimeEntityTrace'
import Modal from '../shared/Modal'
import TuningForecastDialog from './TuningForecastDialog'
import './tuning-impact.css'

type Props = {
  pid: string; revision: string; canvasRevision: string | null; disabled: boolean
  initialParameter?: string; initialValue?: number; goal?: string; onClose: () => void; onBack?: () => void
  onOpenSource?: (source: SourceLocation) => void; onDraft?: (draft: IterationDraft) => void
}

export default function TuningImpactDialog({ pid, revision, canvasRevision, disabled, initialParameter, initialValue,
  goal = '', onClose, onBack, onOpenSource, onDraft }: Props) {
  const [parameters, setParameters] = useState<GameTuningParameter[]>()
  const [selected, setSelected] = useState('')
  const [value, setValue] = useState('')
  const [report, setReport] = useState<TuningImpact>()
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)
  const [joint, setJoint] = useState(false)
  const active = useRef<AbortController | null>(null)
  const parameter = parameters?.find(item => item.id === selected)

  useEffect(() => {
    setReport(undefined); setParameters(undefined); setPending(false); setError(''); setJoint(false)
    if (disabled) return
    const request = new AbortController()
    void api.gameTuning(pid, request.signal).then(result => {
      if (request.signal.aborted) return
      if (!result) return setError('工程根目录缺少 tuning.json。请先在工程中配置玩法参数。')
      const target = initialParameter ? result.parameters.find(p => p.id === initialParameter) : result.parameters[0]
      if (!target || result.current_revision !== revision) return setError('参数或工程已变化，请刷新后重新预查。')
      setParameters(result.parameters); setSelected(target.id); setValue(initialValue == null ? nearbyValue(target) : String(initialValue))
    }).catch(reason => { if (!request.signal.aborted) setError(errMsg(reason)) })
    return () => { request.abort(); active.current?.abort() }
  }, [pid, revision, canvasRevision, initialParameter, initialValue, disabled])

  function reset(next: string) {
    active.current?.abort()
    setPending(false); setReport(undefined); setError(''); setValue(next)
  }

  async function preview() {
    if (disabled || !parameter || !value || pending) return
    const request = new AbortController()
    active.current = request
    setPending(true); setError(''); setReport(undefined)
    try {
      const result = await api.tuningImpact(pid, { expected_revision: revision, expected_canvas_revision: canvasRevision,
        parameter: parameter.id, value: Number(value) }, request.signal)
      if (!request.signal.aborted) setReport(result)
    } catch (reason) {
      if (!request.signal.aborted) setError(errMsg(reason))
    } finally {
      if (!request.signal.aborted) setPending(false)
    }
  }

  const affected = new Set(report?.checks.map(c => c.baseline_id)).size
  const conflict = report?.checks.find(c => c.threshold_changed)
  const crossed = report?.reads.find(r => r.comparison && r.comparison.before !== r.comparison.after)?.comparison
  if (joint && parameter && parameters && !disabled) return <TuningForecastDialog pid={pid} revision={revision}
    canvasRevision={canvasRevision} parameters={parameters} initial={parameter} value={value}
    onClose={onClose} onBack={() => setJoint(false)} onOpenSource={onOpenSource}/>
  return <Modal portal wide className="tuning-impact" onClose={onClose} title={<><GitFork size={19}/> 调参影响预查</>}
    footer={<>
      <button type="button" className="secondary" onClick={onBack ?? onClose}>
        {onBack ? <><ArrowLeft size={14}/>世界模型</> : '关闭'}</button>
      {onDraft && <button type="button" className="primary" disabled={disabled || !report}
        onClick={() => { if (report) { onClose(); onDraft(tuningDraft(report, goal)) } }}>
        <PenLine size={14}/>生成评审草稿</button>}
    </>}>
    <div className="impact-caption"><span>只读分析 · 不改配表，不启动试玩</span><small>工程 {revision.slice(0, 10)}</small>
      {parameter && <button type="button" className="secondary small forecast-open" disabled={pending || disabled}
        onClick={() => setJoint(true)}>多参数联合推演</button>}
    </div>
    {disabled ? <p role="alert">工程已变化或正在制作，请关闭后重新预查。</p> : <>
      {!parameter && !error && <p role="status">正在读取玩法参数…</p>}
      {parameter && <form onSubmit={event => { event.preventDefault(); void preview() }}>
        <label>玩法参数<select value={selected} onChange={e => {
          const next = parameters?.find(p => p.id === e.target.value)
          if (next) { setSelected(next.id); reset(nearbyValue(next)) }
        }}>{parameters?.map(p => <option key={p.id} value={p.id}>{p.name} · {p.id}</option>)}</select></label>
        <label>当前值<output>{parameter.value} {parameter.unit}</output></label>
        <label>拟改值<input type="number" required min={parameter.min} max={parameter.max} step={parameter.step}
          value={value} onChange={e => reset(e.target.value)}/></label>
        <button type="submit" className="primary" disabled={pending || !value || Number(value) === parameter.value}>
          {pending ? '分析中…' : '预查影响'}</button>
        <small>允许范围 {parameter.min} – {parameter.max} {parameter.unit} · 步长 {parameter.step}
          {value && Number(value) === parameter.value && ' · 请选择与当前值不同的数值'}</small>
      </form>}
      {error && <p role="alert">{error}</p>}
      {pending && <p role="status">正在追踪脚本、画布和体验锁…</p>}
      {report && <>
        <section className="impact-summary" data-risk={!!conflict} role="status">
          <strong>{conflict ? '可能与体验锁冲突' : crossed ? '跨过了判定阈值' : affected ? '有关联的体验锁需要复测' : '暂未匹配到体验锁'}</strong>
          {conflict && <p>「{conflict.name}」第 {conflict.step} 步要求 <code>{expectedState(conflict)}</code>，关联条件的真假发生了变化。</p>}
          <p>拟改 1 份配表 · {report.reads.length} 处读取 · 关联 {affected} / {report.baseline_count} 条体验锁</p>
          <small>静态线索仅用于安排复测。实际结果以试玩为准，保留所有回归要求。</small>
        </section>
        {!!report.reads.length && <section><h4>源码与玩法</h4>
          {report.reads.map(r => <div className="impact-row" key={r.path + ':' + r.line + ':' + r.column}>
            <button type="button" className="text-button" disabled={!onOpenSource} onClick={() => {
              onClose(); onOpenSource?.({ file: r.path, line: r.line, column: r.column, symbol: selected })
            }}><FileCode2 size={14}/>{r.path}:{r.line}:{r.column}{onOpenSource && <ArrowUpRight size={13}/>}</button>
            <div>
              {r.comparison && <p><code>{r.comparison.expression}</code> · {r.comparison.before ? '真' : '假'} → {r.comparison.after ? '真' : '假'}</p>}
              {r.rules.length > 0 && <span>规则 {r.rules.join('、')} → </span>}
              {r.fields.length ? <span>状态 {r.fields.join('、')}</span> : <small>未追踪到导出的状态字段</small>}
            </div>
          </div>)}
        </section>}
        {affected > 0 && <section><h4>建议复测</h4>
          {report.checks.map(c => <div key={c.baseline_id + ':' + c.step} className="impact-row">
            <div>{c.name} <small>· {c.device === 'mobile' ? '移动端' : '桌面端'} · v{c.revision}</small>
              <p><small>{replayInput(c)}{c.seed !== null && ` · 种子 ${c.seed}`}</small></p></div>
            <div>第 {c.step} 步 {c.label} · 期望 <code>{expectedState(c)}</code>{c.threshold_changed && <b> 跨过阈值</b>}</div>
          </div>)}
        </section>}
        {!!report.design.length && <details><summary>画布关系 · {report.design.length}</summary>
          {report.design.map((d, i) => <p key={i}>{d.source} → {d.name} · {d.reason}</p>)}</details>}
        {!!report.decisions.length && <details><summary>作者决定 · {report.decisions.length}</summary>
          {report.decisions.map(d => <p key={d.id}>{d.text} <small>· v{d.revision}</small></p>)}</details>}
        {!!report.warnings.length && <section><h4>待核对</h4>{report.warnings.map(w => <p key={w}>{w}</p>)}</section>}
        {onDraft && <small>草稿可在「创作」中编辑。发送后由你确认计划，再开始制作。</small>}
      </>}
    </>}
  </Modal>
}
