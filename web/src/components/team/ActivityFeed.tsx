import { Fragment, memo, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { CheckCircle2, ChevronDown, FileText, Images, Info, LoaderCircle, Terminal, Wrench, X, XCircle } from 'lucide-react'
import { fmtTime } from '../../api'
import type { FeedItem } from '../../feed'
import { roleColor, roleName, useMeta } from '../../meta'
import { groupConversationActivity, isImageInspection, presentToolActivity, toolActivityImages, toolActivityTitle, toolPlaytestFailed, type ToolItem } from '../../tool-activity'
import type { Task } from '../../types'
import Markdown from '../shared/Markdown'
import { ResourceImage, ResourceLink } from '../shared/Resource'

type Props = {
  items: FeedItem[]
  tasks: Task[]
  taskFilter: string | null
  active: boolean
  condensed?: boolean
  conversationProject?: string
  onClearFilter: () => void
  replay?: boolean
  onLoadEarlier?: (captureScroll: () => void) => void
  earlierLoading?: boolean
  earlierError?: string
}

/** "15:40:02" — the feed is per-run, so the date part is noise. */
const clock = (iso: string) => fmtTime(iso).split(' ')[1] ?? ''

function activityViewport(content: HTMLElement) {
  return content.closest<HTMLElement>('[data-activity-viewport]') ?? content
}

function isNearLatest(content: HTMLElement, viewport: HTMLElement) {
  if (viewport === content) return content.scrollHeight - content.scrollTop - content.clientHeight < 40
  const bounds = viewport.getBoundingClientRect()
  const end = content.getBoundingClientRect().bottom
  return end > bounds.top && end <= bounds.bottom + 40
}

function FeedAuthor({ name, ts, avatar = false }: { name: string; ts: string; avatar?: boolean }) {
  return <div className="feed-meta">
    {avatar && <span className="role-avatar small">{name.slice(0, 1)}</span>}
    <strong>{name}</strong>
    <time dateTime={ts}>{clock(ts)}</time>
  </div>
}

function ToolDetails({ item, view, images }: {
  item: ToolItem
  view: ReturnType<typeof presentToolActivity>
  images?: string[]
}) {
  const hasArgs = item.arguments != null && item.arguments !== ''
  const rawOutput = typeof item.output === 'string' ? item.output : ''
  return (
    <div className="feed-tool-body">
      {!!images?.length && <div className="feed-tool-images">
        {images.map(path => {
          const label = /\/reference\./i.test(path) ? '参考图像' : '查看的图像'
          return <ResourceLink key={path} href={path} target="_blank" title={label}>
            <ResourceImage src={path} alt={label} loading="lazy" />
          </ResourceLink>
        })}
      </div>}
      {view.fields.length > 0 && <dl className="feed-tool-fields">
        {view.fields.map(({ label, value }) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
      </dl>}
      {view.text && (images?.length ? <Markdown content={view.text} className="feed-markdown" />
        : <pre className="code-block feed-tool-output">{view.text}</pre>)}
      {view.clipped && <p className="feed-tool-caption">此条记录仅保存了输出节选。</p>}
      {item.done && !rawOutput && <p className="feed-tool-caption">无输出</p>}
      {(hasArgs || rawOutput) && <details className="feed-tool-raw">
        <summary><ChevronDown aria-hidden="true" size={12} className="feed-tool-chevron" />查看原始记录</summary>
        <code>{item.tool}</code>
        {hasArgs && <>
          <span className="section-eyebrow">参数</span>
          <pre className="code-block">{typeof item.arguments === 'string' ? item.arguments : JSON.stringify(item.arguments, null, 2)}</pre>
        </>}
        {rawOutput && <>
          <span className="section-eyebrow">输出</span>
          <pre className="code-block">{rawOutput}</pre>
        </>}
      </details>}
    </div>
  )
}

const ToolActivity = memo(function ToolActivity({ item, agent }: { item: ToolItem; agent?: string }) {
  const [open, setOpen] = useState(false)
  const view = presentToolActivity(item)
  const CompletedIcon = agent ? CheckCircle2 : view.title === '运行命令' ? Terminal : FileText
  return (
    <details data-feed-id={item.id} className="feed-tool" onToggle={event => setOpen(event.currentTarget.open)}>
      <summary title={agent ? undefined : clock(item.ts)}>
        {!item.done ? <LoaderCircle aria-hidden="true" size={13} className="spin" />
          : view.failed ? <XCircle aria-hidden="true" size={13} className="bad" />
            : <CompletedIcon aria-hidden="true" size={13} className={agent ? 'ok' : undefined} />}
        <span className="sr-only">{view.status}</span>
        <span className="feed-tool-line">
          <strong>{view.title}</strong>
          {view.target && <span className="ellipsis feed-tool-target" title={view.target}>{view.target}</span>}
          {agent && <span className="ellipsis feed-tool-agent" title={agent}>{agent}</span>}
        </span>
        <time dateTime={item.ts} className={agent ? undefined : 'sr-only'}>{clock(item.ts)}</time>
        <ChevronDown aria-hidden="true" size={13} className="feed-tool-chevron" />
        {view.note && <span className={'feed-tool-note ellipsis' + (view.failed ? ' bad' : '')} title={view.note}>{view.note}</span>}
      </summary>
      {open && <ToolDetails item={item} view={view} />}
    </details>
  )
})

function ToolActivityGroup({ tools, agent, projectId }: { tools: ToolItem[]; agent: string; projectId?: string }) {
  const [expanded, setExpanded] = useState<boolean>()
  const first = tools[0]
  const single = tools.length === 1 ? presentToolActivity(first) : undefined
  const images = single ? toolActivityImages(first, projectId) : []
  const open = expanded ?? (images.length > 0)
  const actions = [...new Set(tools.map(item => toolActivityTitle(item.tool)))]
  const title = images.length ? `已查看 ${images.length} 张图像`
    : actions.length > 2 ? `${actions.slice(0, 2).join('、')}等操作` : actions.join('、')
  const running = tools.find(item => !item.done)
  const failed = tools.filter(item => item.done && (!item.ok || (item.tool === 'play_game' && toolPlaytestFailed(item)))).length
  const note = single?.note ?? (running?.progress ? presentToolActivity(running).note : undefined)
  const Icon = running ? LoaderCircle : failed ? XCircle : isImageInspection(first.tool) ? Images : actions.includes('运行命令') ? Terminal : Wrench
  return (
    <details data-feed-id={first.id} className="feed-tool-group" open={open}
      onToggle={event => { if (event.currentTarget.open !== open) setExpanded(event.currentTarget.open) }}>
      <summary title={`${agent} · ${clock(first.ts)}`}>
        <Icon size={15} aria-hidden="true" className={running ? 'spin' : failed ? 'bad' : undefined} />
        <span className="feed-tool-group-title">{title}</span>
        {tools.length > 1 && <span className="feed-tool-group-count">{tools.length} 次</span>}
        {!images.length && single?.target && <span className="ellipsis feed-tool-group-target" title={single.target}>{single.target}</span>}
        {running && <span className="feed-tool-group-running">执行中</span>}
        {failed > 0 && <span className="bad">{failed} 项失败</span>}
        <ChevronDown size={13} aria-hidden="true" className="feed-tool-chevron" />
        <span className="sr-only">{agent} {clock(first.ts)}</span>
        {note && <span className={'feed-tool-group-note' + (failed ? ' bad' : '')} title={note}>{note}</span>}
      </summary>
      {open && <div className="feed-tool-group-content">
        {single ? <ToolDetails item={first} view={single} images={images} />
          : tools.map(item => <ToolActivity key={item.id} item={item} />)}
      </div>}
    </details>
  )
}

export default function ActivityFeed({ items, tasks, taskFilter, active, condensed, onClearFilter, replay = false,
  conversationProject, onLoadEarlier, earlierLoading = false, earlierError = '' }: Props) {
  const { roles } = useMeta()
  const [expanded, setOpen] = useState<boolean>()
  const open = expanded ?? !condensed
  useEffect(() => { if (taskFilter) setOpen(true) }, [taskFilter])
  const scrollRef = useRef<HTMLDivElement>(null)
  const stickRef = useRef(true)
  const previousRows = useRef<ReturnType<typeof groupConversationActivity> | null>(null)
  const anchor = useRef<{ node?: HTMLElement; offset: number; bottom: number } | null>(null)

  const visible = useMemo(() => {
    const filtered = taskFilter ? items.filter(item => item.task_id === taskFilter) : items
    return conversationProject ? filtered.filter(item => item.kind !== 'status' || !item.routine) : filtered
  }, [conversationProject, items, taskFilter])
  const rows = useMemo(() => conversationProject ? groupConversationActivity(visible) : visible, [conversationProject, visible])
  const filterTask = taskFilter ? tasks.find((t) => t.id === taskFilter) : undefined

  // Keep pinned to the bottom unless the user scrolled up.
  useLayoutEffect(() => {
    const content = scrollRef.current
    if (!content) return
    const el = activityViewport(content)
    if (anchor.current) {
      const { node, offset, bottom } = anchor.current
      if (node && el.contains(node)) el.scrollTop += node.getBoundingClientRect().top - el.getBoundingClientRect().top - offset
      else el.scrollTop = el.scrollHeight - bottom
      anchor.current = null
    } else if (stickRef.current) {
      if (el === content) el.scrollTop = el.scrollHeight
      else if (active && previousRows.current && previousRows.current !== rows) {
        const overflow = content.getBoundingClientRect().bottom - el.getBoundingClientRect().bottom
        if (overflow > 0) el.scrollTop += overflow
      }
    }
    previousRows.current = rows
    stickRef.current = isNearLatest(content, el)
  }, [active, rows, open])

  useEffect(() => {
    const content = scrollRef.current
    if (!content) return
    const el = activityViewport(content)
    const update = () => { stickRef.current = isNearLatest(content, el) }
    el.addEventListener('scroll', update, { passive: true })
    return () => el.removeEventListener('scroll', update)
  }, [open])

  const captureScroll = () => {
    const content = scrollRef.current
    if (!content) return
    const el = activityViewport(content)
    const top = el.getBoundingClientRect().top
    const node = Array.from(content.querySelectorAll<HTMLElement>('[data-feed-id]')).find(row => {
      const bounds = row.getBoundingClientRect()
      return bounds.height > 0 && bounds.bottom > top
    })
    anchor.current = { node, offset: node ? node.getBoundingClientRect().top - top : 0, bottom: el.scrollHeight - el.scrollTop }
  }

  const who = (it: FeedItem) => {
    const id = it.agent ?? tasks.find((t) => t.id === it.task_id)?.role ?? null
    return { id, subagent: it.subagent_id, name: roleName(roles, id) + (it.subagent_id ? ' · 子代理' : ''), color: roleColor(roles, id) }
  }
  let previousAuthor: ReturnType<typeof who> | undefined
  const startsSpeaker = (speaker: ReturnType<typeof who>) => {
    const changed = !previousAuthor || speaker.id !== previousAuthor.id || speaker.subagent !== previousAuthor.subagent
    previousAuthor = speaker
    return changed
  }

  return (
    <section className={'activity' + (conversationProject ? ' activity-conversation' : '')}>
      <div className="activity-heading">
        <button className="activity-toggle" aria-expanded={open} onClick={() => setOpen(!open)}>
          <span className={'activity-dot' + (active ? ' pulse' : ' idle')} />
          {replay ? '回放动态' : active ? '实时动态' : '制作记录'}
          {condensed && !!rows.length && <small>· {rows.length} 项</small>}
          {!conversationProject && <small>{visible.length} 条</small>}
          {conversationProject && <ChevronDown aria-hidden="true" size={13} className={!open ? 'feed-tool-chevron' : undefined} />}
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
        {!conversationProject && <button className="icon-button" aria-label={open ? '收起' : '展开'} onClick={() => setOpen(!open)}>
          <ChevronDown size={15} style={{ transform: open ? 'rotate(180deg)' : undefined }} />
        </button>}
      </div>
      {open && (
        <div className="activity-content" ref={scrollRef}>
          {onLoadEarlier && <button type="button" className="activity-earlier" disabled={earlierLoading}
            onClick={() => onLoadEarlier(captureScroll)}>
            {earlierLoading ? '正在加载更早记录…' : earlierError ? '重试加载更早记录' : '加载更早记录'}
          </button>}
          {earlierError && <p className="activity-earlier-error" role="alert">{earlierError}</p>}
          {visible.length === 0 && <div className="log-empty">{active ? '等待专家的第一条动态…' : '暂无动态'}</div>}
          {rows.map((it) => {
            switch (it.kind) {
              case 'text': {
                const w = who(it)
                return (
                  <div key={it.id} data-feed-id={it.id} className="feed-message" style={{ ['--role' as string]: w.color }}>
                    {(!conversationProject || startsSpeaker(w)) && <FeedAuthor name={w.name} ts={it.ts} avatar={!conversationProject} />}
                    <div className={'feed-text' + (it.streaming ? ' streaming' : '')}>
                      {it.streaming ? it.text : <Markdown content={it.text} className="feed-markdown" />}
                    </div>
                  </div>
                )
              }
              case 'tool':
                return <ToolActivity key={it.id} item={it} agent={who(it).name} />
              case 'tool-group': {
                const first = it.tools[0]
                const w = who(first)
                return <Fragment key={it.id}>
                  {startsSpeaker(w) && <FeedAuthor name={w.name} ts={first.ts} />}
                  <ToolActivityGroup tools={it.tools} agent={w.name} projectId={conversationProject} />
                </Fragment>
              }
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
