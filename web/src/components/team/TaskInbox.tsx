import { useEffect, useId, useLayoutEffect, useRef, useState, type CSSProperties } from 'react'
import { createPortal } from 'react-dom'
import { ArrowRight, Bell, CheckCheck, CheckCircle2, LoaderCircle, RefreshCw, X } from 'lucide-react'
import { API_BASE, api, errMsg } from '../../api'
import { CompletionReceipts, type RuntimeOverview } from '../../runtime-overview'
import { fmtRelative } from '../../ui'
import './task-inbox.css'

type Props = { onOpen: (projectId: string, runId?: string) => void }
const receiptsKey = 'ruojing.completions.v1:' + (API_BASE || window.location.origin)

/** One shared inbox in the toolbar, without streaming every project's activity. */
export default function TaskInbox({ onOpen }: Props) {
  const [data, setData] = useState<RuntimeOverview | null>(null)
  const [error, setError] = useState('')
  const [open, setOpen] = useState(false)
  const [loading, setLoading] = useState(true)
  const [revision, setRevision] = useState(0)
  const [receipts] = useState(() => new CompletionReceipts(receiptsKey, () => localStorage))
  const [unreadIds, setUnreadIds] = useState(() => receipts.unread())
  const [position, setPosition] = useState<CSSProperties>({})
  const trigger = useRef<HTMLButtonElement>(null)
  const panel = useRef<HTMLDivElement>(null)
  const id = useId()

  useEffect(() => {
    let disposed = false
    let pending = false
    const refresh = async () => {
      if (pending || document.visibilityState === 'hidden') return
      pending = true
      setLoading(true)
      try {
        const snapshot = await api.runtimeOverview()
        if (!disposed) {
          if (snapshot.completed) setUnreadIds(receipts.observe(snapshot.completed.map(item => item.run_id)))
          setData(snapshot)
          setError('')
        }
      } catch (failure) { if (!disposed) setError(errMsg(failure)) }
      finally { pending = false; if (!disposed) setLoading(false) }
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
  }, [revision, receipts])

  useEffect(() => {
    const sync = (event: StorageEvent) => { if (event.key === receiptsKey) setUnreadIds(receipts.unread()) }
    window.addEventListener('storage', sync)
    return () => window.removeEventListener('storage', sync)
  }, [receipts])

  useLayoutEffect(() => {
    if (!open) return
    const place = () => {
      const anchor = trigger.current?.getBoundingClientRect()
      if (!anchor) return
      const width = Math.min(440, window.innerWidth - 24)
      const below = window.innerHeight - anchor.bottom - 20
      const above = anchor.top - 20
      const upwards = below < 320 && above > below
      setPosition({ width,
        left: Math.max(12, Math.min(anchor.right - width, window.innerWidth - width - 12)),
        top: upwards ? undefined : anchor.bottom + 8,
        bottom: upwards ? window.innerHeight - anchor.top + 8 : undefined,
        maxHeight: Math.min(600, Math.max(120, upwards ? above : below)),
      })
    }
    const outside = (event: PointerEvent | FocusEvent) => {
      const target = event.target as Node
      if (!panel.current?.contains(target) && !trigger.current?.contains(target)) setOpen(false)
    }
    place()
    document.addEventListener('pointerdown', outside)
    document.addEventListener('focusin', outside)
    window.addEventListener('resize', place)
    window.addEventListener('scroll', place, true)
    return () => {
      document.removeEventListener('pointerdown', outside)
      document.removeEventListener('focusin', outside)
      window.removeEventListener('resize', place)
      window.removeEventListener('scroll', place, true)
    }
  }, [open])

  useEffect(() => {
    if (open) panel.current?.focus({ preventScroll: true })
  }, [open])

  const close = (restoreFocus = false) => {
    setOpen(false)
    if (restoreFocus) trigger.current?.focus({ preventScroll: true })
  }
  const show = () => {
    setOpen(true)
    if (!loading) setRevision(value => value + 1)
  }
  const openItem = (projectId: string, runId?: string) => {
    if (runId && unreadIds.has(runId)) setUnreadIds(receipts.markRead([runId]))
    close(true)
    onOpen(projectId, runId)
  }
  const pendingCount = data?.counts.awaiting_action ?? 0
  const completed = data?.completed ?? []
  const unreadCompleted = completed.filter(item => unreadIds.has(item.run_id))
  const unreadCount = pendingCount + unreadCompleted.length
  const hasWarning = !!error || !!data?.problems.length
  const label = error ? '消息，待处理状态暂未更新' : unreadCount ? `消息，${pendingCount} 项待处理，${unreadCompleted.length} 条完成提醒未读`
    : hasWarning ? '消息，有工作空间提醒' : data ? '消息，暂无待处理事项' : '消息，正在读取待处理事项'

  return <>
    <button ref={trigger} type="button" className="task-inbox-trigger" title={label} aria-label={label}
      aria-haspopup="dialog" aria-expanded={open} aria-controls={open ? id : undefined}
      onClick={() => open ? close() : show()} onKeyDown={event => {
        if (event.key === 'ArrowDown') { event.preventDefault(); show() }
        if (event.key === 'Escape') close()
      }}>
      <Bell size={18} aria-hidden="true" />
      {unreadCount > 0 ? <span className="task-inbox-badge" aria-hidden="true">{unreadCount > 99 ? '99+' : unreadCount}</span>
        : hasWarning && <span className="task-inbox-dot" aria-hidden="true" />}
    </button>
    {open && createPortal(<div ref={panel} id={id} className="task-inbox" role="dialog" aria-labelledby={`${id}-title`}
      aria-describedby={data ? `${id}-summary` : undefined} tabIndex={-1} style={position} onKeyDown={event => {
        if (event.key === 'Escape' && !event.nativeEvent.isComposing) { event.preventDefault(); event.stopPropagation(); close(true) }
      }}>
      <div className="task-inbox-header">
        <div className="task-inbox-heading"><Bell size={17} aria-hidden="true" /><h2 id={`${id}-title`}>任务消息</h2>
          <button type="button" className="icon-button" aria-label="刷新待处理事项" title="刷新待处理事项" disabled={loading} onClick={() => setRevision(value => value + 1)}><RefreshCw size={15} className={loading ? 'spin' : ''} /></button>
          <button type="button" className="icon-button" aria-label="关闭消息" title="关闭消息" onClick={() => close(true)}><X size={16} /></button>
        </div>
        {data && <p id={`${id}-summary`} className="task-inbox-summary">{pendingCount} 项待处理 · {data.counts.running} 项制作中 · {data.counts.queued} 项排队中</p>}
      </div>
      <div className="task-inbox-body" aria-busy={loading}>
        {error && <p className="task-inbox-error" role="status">待处理状态暂未更新：{error}</p>}
        {!data && loading && <div className="task-inbox-empty" role="status"><LoaderCircle size={24} className="spin" /><p>正在读取待处理事项…</p></div>}
        {data?.problems.map((problem, index) => <div className="task-inbox-problem" key={`${problem.kind}:${problem.project_id ?? index}`}>
          <p>{problem.project_name && <strong>{problem.project_name} · </strong>}{problem.detail}</p>
          {problem.project_id && <button type="button" onClick={() => openItem(problem.project_id!)}>查看工作空间<ArrowRight size={13} /></button>}
        </div>)}
        {data?.items.map(item => <button type="button" className="task-inbox-item" key={item.run_id} onClick={() => openItem(item.project_id, item.run_id)}>
          <span className="task-inbox-item-text">
            <span className="task-inbox-item-heading"><strong title={item.project_name}>{item.project_name}</strong><span>{item.label}</span></span>
            <span className="task-inbox-item-title">{item.title}</span>
            {item.detail && <small>{item.detail}</small>}
          </span>
          <span className="task-inbox-open">查看并处理<ArrowRight size={14} /></span>
        </button>)}
        {!!completed.length && <section className="task-inbox-completed" aria-label="最近完成">
          <div className="task-inbox-section-heading"><strong>最近完成</strong>
            {!!unreadCompleted.length && <button type="button" onClick={() => setUnreadIds(receipts.markRead([...unreadIds]))}>
              <CheckCheck size={13} />全部已读
            </button>}
          </div>
          {completed.map(item => <button type="button" className={'task-inbox-item task-inbox-completion' + (unreadIds.has(item.run_id) ? '' : ' is-read')}
            key={item.run_id} onClick={() => openItem(item.project_id, item.run_id)}>
            <span className="task-inbox-item-text">
              <span className="task-inbox-item-heading"><strong title={item.project_name}>{item.project_name}</strong>
                <span>{unreadIds.has(item.run_id) ? '未读' : '已读'}</span></span>
              <span className="task-inbox-item-title">{item.title}</span>
            </span>
            <span className="task-inbox-open">{fmtRelative(item.finished_at)} · 查看记录<ArrowRight size={14} /></span>
          </button>)}
        </section>}
        {data && !error && !data.items.length && !data.problems.length && !completed.length && <div className="task-inbox-empty" role="status">
          <CheckCircle2 size={28} aria-hidden="true" /><strong>暂无待处理事项</strong>
          <p>{data.counts.running || data.counts.queued ? '任务正在制作或排队中，进展会自动更新。' : '需要你确认或处理的任务会显示在这里。'}</p>
        </div>}
      </div>
    </div>, document.body)}
  </>
}
