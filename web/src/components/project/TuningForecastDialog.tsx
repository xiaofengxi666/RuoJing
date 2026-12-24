import { useEffect, useRef, useState } from 'react'
import { ArrowLeft, ArrowUpRight, ChartSpline, X } from 'lucide-react'
import { api, errMsg } from '../../api'
import type { components } from '../../generated/creator-api'
import { expectedState, nearbyValue, replayInput } from '../../tuning-impact'
import type { GameTuningParameter } from '../../types'
import type { SourceLocation } from '../canvas/RuntimeEntityTrace'
import Modal from '../shared/Modal'

type Props = {
  pid: string; revision: string; canvasRevision: string | null; parameters: GameTuningParameter[]
  initial: GameTuningParameter; value: string; onClose: () => void; onBack: () => void
  onOpenSource?: (source: SourceLocation) => void
}
type Forecast = components['schemas']['TuningForecast']
type Site = components['schemas']['ForecastSite']
type Entry = { param: GameTuningParameter; low: string; high: string }
const status = { changed: '确定跨越', possible: '可能跨越', unchanged: '未见跨越', unknown: '未知' }
const truth = (value: boolean | null) => value === null ? '不确定' : value ? '真' : '假'
const range = (pair: [number, number] | null) => !pair ? '未知' : pair[0] === pair[1] ? String(pair[0]) : pair.join(' 至 ')

export default function TuningForecastDialog({ pid, revision, canvasRevision, parameters, initial, value,
  onClose, onBack, onOpenSource }: Props) {
  const [entries, setEntries] = useState<Entry[]>([{ param: initial, low: value, high: '' }])
  const [report, setReport] = useState<Forecast>()
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const active = useRef<AbortController | null>(null)
  useEffect(() => () => active.current?.abort(), [])
  const remaining = parameters.filter(p => !entries.some(item => item.param.id === p.id))
  const changed = entries.some(({ param, low, high }) => Number(low) !== param.value || (high && Number(high) !== param.value))
  function edit(next: Entry[]) {
    active.current?.abort()
    setEntries(next); setPending(false); setError(''); setReport(undefined)
  }
  async function preview() {
    if (pending || !changed) return
    const values: components['schemas']['ForecastRequest']['values'] = {}
    for (const { param, low, high } of entries) {
      if (high && Number(low) > Number(high)) return setError(param.name + '的上限不能小于下限。')
      values[param.id] = high ? [Number(low), Number(high)] : Number(low)
    }
    const request = new AbortController()
    active.current = request
    setPending(true); setReport(undefined); setError('')
    try {
      const result = await api.tuningForecast(pid, { expected_revision: revision, expected_canvas_revision: canvasRevision, values }, request.signal)
      if (!request.signal.aborted) setReport(result)
    } catch (reason) {
      if (!request.signal.aborted) setError(errMsg(reason))
    } finally {
      if (!request.signal.aborted) setPending(false)
    }
  }
  function location(site: Site) {
    return <button type="button" className="text-button" disabled={!onOpenSource} onClick={() => {
      onClose(); onOpenSource?.({ file: site.path, line: site.line, column: site.column, symbol: '' })
    }}>{site.path}:{site.line}:{site.column}{onOpenSource && <ArrowUpRight size={13}/>}</button>
  }
  return <Modal portal wide className="tuning-impact tuning-forecast" onClose={onClose}
    title={<><ChartSpline size={18}/>多参数联合推演</>} footer={<>
      <button type="button" className="secondary forecast-back" onClick={onBack}><ArrowLeft size={14}/>返回单参数预查</button>
      <button type="submit" className="primary" form="forecast-values" disabled={pending || !changed}>{pending ? '推演中…' : '推演影响'}</button>
    </>}>
    <div className="impact-caption"><span>只读 · 不写入配表，不生成评审草稿</span><small>工程 {revision.slice(0, 10)}</small></div>
    <form id="forecast-values" onSubmit={event => { event.preventDefault(); void preview() }}>
      <small>只填拟改值可检查单个数值。填写上限后，按闭区间估算可跨过的条件。最多选 24 项。</small>
      {entries.map(({ param, low, high }, i) => <div className="forecast-input" key={param.id} data-param={param.id}>
        <div><strong>{param.name}</strong> · {param.id}<br/><small>当前 {param.value} {param.unit} · 步长 {param.step}</small></div>
        <label>拟改值或下限<input type="number" required min={param.min} max={param.max} step={param.step} value={low}
          onChange={e => edit(entries.map((item, j) => j === i ? { ...item, low: e.target.value } : item))}/></label>
        <label>上限（选填）<input type="number" min={param.min} max={param.max} step={param.step} value={high}
          onChange={e => edit(entries.map((item, j) => j === i ? { ...item, high: e.target.value } : item))}/></label>
        <button className="icon-btn" type="button" aria-label={'移除' + param.name} disabled={entries.length === 1}
          onClick={() => edit(entries.filter((_, j) => i !== j))}><X size={15}/></button>
      </div>)}
      {remaining.length > 0 && entries.length < 24 && <select aria-label="添加参数" value="" onChange={event => {
        const param = remaining.find(p => p.id === event.target.value)
        if (param) edit([...entries, { param, low: nearbyValue(param), high: '' }])
      }}><option value="" disabled>＋ 添加参数</option>
        {remaining.map(p => <option key={p.id} value={p.id}>{p.name} · {p.id}</option>)}</select>}
      {!changed && <small>请至少调整一个数值。</small>}
    </form>
    {error && <p role="alert">{error}</p>}
    {report && <>
      <section className="impact-summary" role="status" data-risk={report.rows.some(r => r.status === 'changed')}>
        <strong>{report.rows.filter(r => r.status === 'changed').length} 处确定跨越 · {report.rows.filter(r => r.status === 'possible').length} 处可能跨越</strong>
        <p>这里只推算表达式，实际分支、碰撞与落点仍需试玩核对。未知项不能排除影响。</p>
      </section>
      {!!report.checks.length && <section><h4>建议复测</h4>{report.checks.map((check, i) => <p key={i}>
        {check.name} · 第 {check.step} 步 · {replayInput(check)} · 期望 <code>{expectedState(check)}</code>
        {check.threshold_changed && <b> 关联条件变化</b>}</p>)}</section>}
      {!!report.rows.length && <section><h4>源码与状态</h4>{report.rows.map((row, i) => <div key={i} className="impact-row">
        <div>{location(row)}<p><code>{row.text}</code></p></div>
        <div><strong>{row.comparison ? status[row.status] : row.after_range ? '数值估算' : '依赖运行时数据'}</strong>
          {row.comparison ? ' · ' + truth(row.before) + ' → ' + truth(row.after)
            : row.after_range && ' · ' + range(row.before_range) + ' → ' + range(row.after_range)}
          <p>{row.parameters.join('、')}{!!row.rules.length && ' → ' + row.rules.join('、')}{!!row.fields.length && ' → ' + row.fields.join('、')}</p>
          {!!row.hops.length && <details><summary>查看读取与计算位置</summary>
            {row.hops.map((hop, j) => <p key={j}>{location(hop)} <code>{hop.text}</code></p>)}</details>}
        </div>
      </div>)}</section>}
      {!!report.design.length && <details><summary>画布关系 · {report.design.length}</summary>
        {report.design.map((d, i) => <p key={i}>{d.source} → {d.name} · {d.reason}</p>)}</details>}
      {report.warnings.map(w => <p key={w}>{w}</p>)}
    </>}
  </Modal>
}
