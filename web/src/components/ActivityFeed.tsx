import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { CheckCircle2, ChevronDown, Info, LoaderCircle, Wrench, X, XCircle } from 'lucide-react'
import { fmtTime } from '../api'
import type { FeedItem } from '../feed'
import { roleColor, roleName, useMeta } from '../meta'
import type { Task } from '../types'
import Markdown from './Markdown'

type Props = {
  items: FeedItem[]
  tasks: Task[]
  taskFilter: string | null
  active: boolean
  onClearFilter: () => void
  replay?: boolean
  onLoadEarlier?: (captureScroll: () => void) => void
  earlierLoading?: boolean
  earlierError?: string
}

function fmtArgs(args: unknown): string {
  if (args === undefined || args === null) return ''
  if (typeof args === 'string') {
    try {
      return JSON.stringify(JSON.parse(args), null, 2)
    } catch {
      return args
    }
  }
  return JSON.stringify(args, null, 2)
}

/** Short one-line hint of the tool's arguments for the collapsed header. */
function argHint(args: unknown): string {
  if (!args || typeof args !== 'object') return typeof args === 'string' ? args.slice(0, 60) : ''
  const a = args as Record<string, unknown>
  const v = a.path ?? a.prompt ?? a.name ?? a.command ?? Object.values(a)[0]
  return typeof v === 'string' ? v.slice(0, 60) : ''
}

/** "15:40:02" — the feed is per-run, so the date part is noise. */
const clock = (iso: string) => fmtTime(iso).split(' ')[1] ?? ''

export default function ActivityFeed({ items, tasks, taskFilter, active, onClearFilter, replay = false,
  onLoadEarlier, earlierLoading = false, earlierError = '' }: Props) {
  const { roles } = useMeta()
  const [open, setOpen] = useState(true)
  const scrollRef = useRef<HTMLDivElement>(null)
  const stickRef = useRef(true)
  const anchor = useRef<{ node?: HTMLElement; offset: number; bottom: number } | null>(null)

  const visible = taskFilter ? items.filter((i) => i.task_id === taskFilter) : items
  const filterTask = taskFilter ? tasks.find((t) => t.id === taskFilter) : undefined

  // Keep pinned to the bottom unless the user scrolled up.
  useLayoutEffect(() => {
    const el = scrollRef.current
    if (!el) return
    if (anchor.current) {
      const { node, offset, bottom } = anchor.current
      if (node && el.contains(node)) el.scrollTop += node.getBoundingClientRect().top - el.getBoundingClientRect().top - offset
      else el.scrollTop = el.scrollHeight - bottom
      anchor.current = null
    } else if (stickRef.current) el.scrollTop = el.scrollHeight
  }, [visible, open])

  useEffect(() => {
    stickRef.current = true
  }, [taskFilter])

  const onScroll = () => {
    const el = scrollRef.current
    if (el) stickRef.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40
  }

  const captureScroll = () => {
    const el = scrollRef.current
    if (!el) return
    const top = el.getBoundingClientRect().top
    const node = Array.from(el.querySelectorAll<HTMLElement>('[data-feed-id]')).find(row => row.getBoundingClientRect().bottom > top)
    anchor.current = { node, offset: node ? node.getBoundingClientRect().top - top : 0, bottom: el.scrollHeight - el.scrollTop }
  }

  const who = (it: FeedItem) => {
    const id = it.agent ?? tasks.find((t) => t.id === it.task_id)?.role ?? null
    return { name: roleName(roles, id) + (it.subagent_id ? ' · 子代理' : ''), color: roleColor(roles, id) }
  }

  return (
    <section className="activity">
      <div className="activity-heading">
        <button className="activity-toggle" aria-expanded={open} onClick={() => setOpen(!open)}>
          <span className={'activity-dot' + (active ? ' pulse' : ' idle')} />
          {replay ? '回放动态' : active ? '实时动态' : '制作记录'}
          <small>{visible.length} 条</small>
        </button>
        {filterTask && (
          <span className="filter-chip">
            仅看：{filterTask.title}
            <button aria-label="清除筛选" title="清除筛选" onClick={onClearFilter}>
              <X size={12} />
            </button>
          </span>
        )}
        <span className="grow" />
        <button className="icon-button" aria-label={open ? '收起' : '展开'} onClick={() => setOpen(!open)}>
          <ChevronDown size={15} style={{ transform: open ? 'rotate(180deg)' : undefined }} />
        </button>
      </div>
      {open && (
        <div className="activity-content" ref={scrollRef} onScroll={onScroll}>
          {onLoadEarlier && <button type="button" className="activity-earlier" disabled={earlierLoading}
            onClick={() => onLoadEarlier(captureScroll)}>
            {earlierLoading ? '正在加载更早记录…' : earlierError ? '重试加载更早记录' : '加载更早记录'}
          </button>}
          {earlierError && <p className="activity-earlier-error" role="alert">{earlierError}</p>}
          {visible.length === 0 && <div className="log-empty">{active ? '等待专家的第一条动态…' : '暂无动态'}</div>}
          {visible.map((it) => {
            const w = who(it)
            switch (it.kind) {
              case 'text':
                return (
                  <div key={it.id} data-feed-id={it.id} className="feed-message" style={{ ['--role' as string]: w.color }}>
                    <div className="feed-meta">
                      <span className="role-avatar small">{w.name.slice(0, 1)}</span>
                      <strong>{w.name}</strong>
                      <time>{clock(it.ts)}</time>
                    </div>
                    <div className={'feed-text' + (it.streaming ? ' streaming' : '')}>
                      {it.streaming ? it.text : <Markdown content={it.text} className="feed-markdown" />}
                    </div>
                  </div>
                )
              case 'tool':
                return (
                  <details key={it.id} data-feed-id={it.id} className="feed-tool" style={{ ['--role' as string]: w.color }}>
                    <summary>
                      {!it.done ? (
                        <LoaderCircle size={13} className="spin" />
                      ) : it.ok ? (
                        <CheckCircle2 size={13} className="ok" />
                      ) : (
                        <XCircle size={13} className="bad" />
                      )}
                      <Wrench size={12} className="faint" />
                      <strong>{w.name}</strong>
                      <code>{it.tool}</code>
                      <span className="ellipsis">
                        {!it.done && it.progress
                          ? `${it.progress}${it.percent !== undefined ? ` (${it.percent}%)` : ''}`
                          : argHint(it.arguments)}
                      </span>
                      <time>{clock(it.ts)}</time>
                    </summary>
                    {it.arguments !== undefined && (
                      <>
                        <span className="section-eyebrow">参数</span>
                        <pre className="code-block">{fmtArgs(it.arguments)}</pre>
                      </>
                    )}
                    {it.done && (
                      <>
                        <span className="section-eyebrow">输出</span>
                        <pre className="code-block">{it.output || '（无输出）'}</pre>
                      </>
                    )}
                  </details>
                )
              case 'log':
                return (
                  <div key={it.id} data-feed-id={it.id} className={'log-line level-' + it.level}>
                    <time>{clock(it.ts)}</time>
                    <span className="log-level">{it.level}</span>
                    <span>{it.message}</span>
                  </div>
                )
              case 'status':
                return (
                  <div key={it.id} data-feed-id={it.id} className={'log-line status tone-' + it.tone}>
                    <time>{clock(it.ts)}</time>
                    <Info size={13} />
                    <span>{it.text}</span>
                  </div>
                )
            }
          })}
        </div>
      )}
    </section>
  )
}
