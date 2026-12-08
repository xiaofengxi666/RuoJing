import { useEffect, useRef, useState } from 'react'
import { LoaderCircle, Play } from 'lucide-react'
import { api, errMsg } from '../../api'
import { hasItems } from '../../canvas'
import { relatedPath } from '../../canvas-graph'
import type { CanvasDoc, CanvasNode } from '../../types'

type Report = NonNullable<Awaited<ReturnType<typeof api.canvasBalance>>>
type Props = {
  pid: string; doc: CanvasDoc; node?: CanvasNode; sourceState: string; designPending: boolean
  openRequest: number; locate: (id: string) => void
}
const policies = { idle: '静止', random: '随机', seek: '寻路' } as const
const durationBands = [
  { label: '少于 5 秒', min: 0, max: 5 }, { label: '5 至 <10 秒', min: 5, max: 10 },
  { label: '10 至 <20 秒', min: 10, max: 20 }, { label: '20 秒及以上', min: 20, max: Infinity },
]
const percent = new Intl.NumberFormat('zh-CN', { style: 'percent', maximumFractionDigits: 1 })

export default function CanvasBalance({ pid, doc, node, sourceState, designPending, openRequest, locate }: Props) {
  const details = useRef<HTMLDetailsElement>(null)
  const [open, setOpen] = useState(false)
  const [seeds, setSeeds] = useState(6)
  const [running, setRunning] = useState(false)
  const [error, setError] = useState('')
  const [latest, setLatest] = useState<{ report: Report | null; at: string } | null>(null)

  useEffect(() => {
    if (openRequest && details.current) {
      details.current.open = true
      details.current.scrollIntoView({ block: 'nearest' })
    }
  }, [openRequest])

  useEffect(() => {
    if (!open || running) return
    let live = true
    api.canvasBalance(pid).then(report => {
      if (live) setLatest({ report, at: sourceState })
    }).catch(e => { if (live) setError(errMsg(e)) })
    return () => { live = false }
  }, [pid, sourceState, open, running])

  async function run() {
    setRunning(true)
    setError('')
    try {
      const report = await api.runCanvasBalance(pid, seeds)
      setLatest({ report, at: sourceState })
    } catch (e) { setError(errMsg(e)) }
    finally { setRunning(false) }
  }

  const report = latest?.report
  const counts = Object.values(report?.strategies ?? {})
  const games = counts.reduce((n, s) => n + s.runs, 0)
  const wins = counts.reduce((n, s) => n + s.win, 0)
  const unfinished = counts.reduce((n, s) => n + s.unfinished, 0)
  const crashed = counts.reduce((n, s) => n + s.crashed, 0)
  const reachable = node && relatedPath(doc.edges.filter(e => e.kind === 'influence'), new Set([node.id]), 'downstream').nodes
  const rules = reachable ? doc.nodes.filter(n => n.type === 'rule' && n.id !== node?.id && reachable.has(n.id)) : []
  const items = node && hasItems(node) ? node.data.items.filter(i => i.binding && 'target' in i.binding) : []
  return <details ref={details} className="cv-balance" onToggle={e => setOpen(e.currentTarget.open)}>
    <summary>平衡性试玩</summary>
    {open && <>
      <div className="cv-balance-controls">
        <label>随机种子数 <input type="number" min={1} max={20} value={Number.isNaN(seeds) ? '' : seeds}
          onChange={e => setSeeds(e.target.valueAsNumber)} /></label>
        <button className="btn" disabled={running || !Number.isInteger(seeds) || seeds < 1 || seeds > 20} onClick={() => void run()}>
          {running ? <LoaderCircle size={14} className="spin" /> : <Play size={14} />}
          {running ? '试玩中…' : '开始批量试玩'}
        </button>
      </div>
      {error && <p role="alert" className="cv-workbench-error">{error}</p>}
      {designPending && <p className="cv-hint">画布有待同步修改，本次试玩采用已写入工程的数值。</p>}
      {!report && !running && !error && <p className="cv-hint">{latest ? '尚无试玩记录。' : '正在读取试玩记录…'}</p>}
      {report && <>
        <div className="cv-balance-result"><strong>{games ? percent.format(wins / games) : '—'}</strong> 整局通关率
          <small>胜 {wins} / 已启动 {games} 局 · 未结算 {unfinished} · 异常 {crashed}</small>
          <small>源码 {report.source_revision.slice(0, 10)} · 种子 1 至 {report.seeds}</small>
        </div>
        {report.stale ? <p role="status">源码已更新，请重新试玩。</p>
          : latest?.at !== sourceState && <p role="status">正在核对源码版本…</p>}
        {games < report.seeds * 3 || report.truncated ? <p role="status">本批次提前停止，统计仅覆盖已启动的对局。</p> : null}
        <table><caption>输入策略</caption><thead><tr><th>策略</th><th>胜 / 局</th><th>通关率</th></tr></thead>
          <tbody>{Object.entries(policies).map(([key, label]) => {
            const s = report.strategies[key]
            return <tr key={key}><th>{label}</th><td>{s.win} / {s.runs}</td><td>{s.runs ? percent.format(s.win / s.runs) : '—'}</td></tr>
          })}</tbody></table>
        <h4>结算时长 · {report.settled_seconds.length} 局</h4>
        {report.settled_seconds.length ? durationBands.map(({ label, min, max }) => {
          const n = report.settled_seconds.filter(t => t >= min && t < max).length
          return <div className="cv-balance-band" key={min}><span>{label}</span>
            <progress aria-label={label} value={n} max={report.settled_seconds.length} /><span>{n} 局</span></div>
        }) : <p className="cv-hint">本批次尚无胜负结算。</p>}
        {items.length > 0 && <><h4>{node?.name} · 数值实测范围</h4>
          <dl>{items.map(item => {
            const range = item.binding && 'target' in item.binding ? report.ranges[item.binding.target] : undefined
            return <div key={item.id}><dt>{item.label}</dt><dd>{range ? `${range.min} 至 ${range.max}` : '本批次未观测到'}</dd></div>
          })}</dl></>}
        <h4>整局卡点与诊断 · {report.diagnostics.length}</h4>
        {report.diagnostics.length ? <ul>{report.diagnostics.map((d, i) =>
          <li key={i}><b>{d.code}</b> {d.message}{d.file && <small>{d.file}{d.line ? `:${d.line}` : ''}</small>}</li>)}</ul>
          : <p className="cv-hint">本批次未报告异常。</p>}
      </>}
      {node && <><h4>{node.name} · 下游影响规则</h4>
        {rules.length ? <div className="cv-workbench-actions">{rules.map(r =>
          <button className="btn" key={r.id} onClick={() => locate(r.id)}>{r.name}</button>)}</div>
          : <p className="cv-hint">此节点尚未通过玩法影响连线关联规则。</p>}</>}
    </>}
  </details>
}
