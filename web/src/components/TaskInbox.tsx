import { useEffect, useState } from 'react'
import { ArrowRight, Clock3, RefreshCw } from 'lucide-react'
import { api, errMsg } from '../api'
import type { RuntimeOverview } from '../runtime-overview'
import './task-inbox.css'

type Props = { onOpen: (projectId: string, runId?: string) => void }

/** Keep actionable work visible across projects, without streaming every project's activity. */
export default function TaskInbox({ onOpen }: Props) {
  const [data, setData] = useState<RuntimeOverview | null>(null)
  const [error, setError] = useState('')
  const [expanded, setExpanded] = useState(false)
  const [revision, setRevision] = useState(0)
  useEffect(() => {
    let disposed = false
    let pending = false
    const refresh = async () => {
      if (pending || document.visibilityState === 'hidden') return
      pending = true
      try {
        const snapshot = await api.runtimeOverview()
        if (!disposed) { setData(snapshot); setError('') }
      } catch (failure) { if (!disposed) setError(errMsg(failure)) }
      finally { pending = false }
    }
    void refresh()
    const timer = window.setInterval(() => { void refresh() }, 15000)
    window.addEventListener('focus', refresh)
    window.addEventListener('online', refresh)
    document.addEventListener('visibilitychange', refresh)
    return () => {
      disposed = true
      window.clearInterval(timer)
      window.removeEventListener('focus', refresh)
      window.removeEventListener('online', refresh)
      document.removeEventListener('visibilitychange', refresh)
    }
  }, [revision])

  if (!error && (!data || (!data.items.length && !data.problems.length && !data.counts.running && !data.counts.queued))) return null
  const items = expanded ? data?.items ?? [] : data?.items.slice(0, 4) ?? []
  return <section className="task-inbox" aria-label="跨项目待处理事项">
    <div className="task-inbox-heading"><Clock3 size={17}/><h2>待处理事项</h2>
      {data && <span>{data.counts.awaiting_action} 项待处理 · {data.counts.running} 项制作中 · {data.counts.queued} 项排队中</span>}
      <button className="icon-button" aria-label="刷新待处理事项" onClick={() => setRevision(value => value + 1)}><RefreshCw size={14}/></button>
    </div>
    {error && <p className="task-inbox-error" role="status">待处理状态暂未更新：{error}</p>}
    {data?.problems.map((problem, index) => <div className="task-inbox-problem" key={`${problem.kind}:${problem.project_id ?? index}`}>
      <p>{problem.project_name && <strong>{problem.project_name} · </strong>}{problem.detail}</p>
      {problem.project_id && <button onClick={() => onOpen(problem.project_id!)}>查看工作空间<ArrowRight size={13}/></button>}
    </div>)}
    {items.map(item => <button className="task-inbox-item" key={item.run_id} onClick={() => onOpen(item.project_id, item.run_id)}>
      <span className="task-inbox-item-text"><strong>{item.project_name} · {item.label}</strong><span>{item.title}</span><small>{item.detail}</small></span>
      <span className="task-inbox-open">查看并处理<ArrowRight size={14}/></span>
    </button>)}
    {data && data.items.length > 4 && <button className="text-button" onClick={() => setExpanded(value => !value)}>
      {expanded ? '收起' : `查看全部 ${data.items.length} 项`}
    </button>}
  </section>
}
