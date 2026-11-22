import { useEffect, useMemo, useRef, useState } from 'react'
import { FileUp, History, Pause, Play, RotateCcw, SkipBack, SkipForward, X } from 'lucide-react'
import { api, errMsg } from '../api'
import { RUN_STATUS_LABEL } from '../feed'
import { taskProgress } from '../progress'
import { advanceReplay, MAX_REPLAY_BYTES, parseReplay, REPLAY_SPEEDS, ReplayProjector, replayTime, seekReplay,
  type PlaybackPosition, type ReplayDocument } from '../replay'
import ActivityFeed from './ActivityFeed'
import TaskBoard from './TaskBoard'
import './replay.css'

type Props = { runId: string; onClose: () => void }
type Loaded = { document: ReplayDocument; label: string; notice?: string }

/** A modal isolates playback controls from the live run's composer and approval actions. */
export default function RunReplayPlayer({ runId, onClose }: Props) {
  const dialog = useRef<HTMLDialogElement>(null)
  const fileInput = useRef<HTMLInputElement>(null)
  const generation = useRef(0)
  const [loaded, setLoaded] = useState<Loaded | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [position, setPosition] = useState<PlaybackPosition>({ cursor: 0, time: 0 })
  const [playing, setPlaying] = useState(false)
  const [speed, setSpeed] = useState(1)
  const [filter, setFilter] = useState<string | null>(null)
  const doc = loaded?.document
  const projector = useMemo(() => doc ? new ReplayProjector(doc) : null, [doc])
  const frame = useMemo(() => projector?.at(position.cursor), [projector, position.cursor])
  const event = position.cursor ? doc?.events[position.cursor - 1] : undefined
  const total = doc?.events.length ?? 0

  useEffect(() => {
    const el = dialog.current
    el?.showModal()
    return () => { el?.close(); generation.current++ }
  }, [])

  const install = (next: Loaded) => {
    setLoaded(next)
    setPosition({ cursor: 0, time: 0 })
    setPlaying(false)
    setFilter(null)
    setError('')
  }

  const loadRun = async () => {
    const revision = ++generation.current
    setPlaying(false)
    setLoading(true)
    setError('')
    try {
      const source = await api.runReplay(runId)
      if (revision !== generation.current) return
      install({ document: parseReplay(source.jsonl, source.run), label: `${runId}.events.jsonl`,
        notice: source.source === 'legacy' ? '该运行只保留了旧版事件摘要，可能缺少早期记录。' :
          source.source === 'missing' ? '该运行尚无已保存的事件，可稍后重新读取或导入本地日志。' : undefined })
    } catch (e) {
      if (revision === generation.current) setError(errMsg(e))
    } finally {
      if (revision === generation.current) setLoading(false)
    }
  }

  useEffect(() => { void loadRun() }, [runId]) // This component is also keyed by run ID.

  const importFile = async (file?: File) => {
    if (!file) return
    const revision = ++generation.current
    setLoading(true)
    setPlaying(false)
    setError('')
    try {
      if (file.size > MAX_REPLAY_BYTES) throw new Error('日志超过 32 MB，暂不支持回放。')
      const content = await file.text()
      if (revision !== generation.current) return
      install({ document: parseReplay(content), label: file.name, notice: '本地日志仅在浏览器中读取，不会上传。' })
    } catch (e) {
      if (revision === generation.current) setError(errMsg(e))
    } finally {
      if (revision === generation.current) setLoading(false)
    }
  }

  useEffect(() => {
    if (!playing || !doc || position.cursor >= total) return
    let previous = performance.now()
    const timer = window.setInterval(() => {
      const now = performance.now()
      const elapsed = now - previous
      previous = now
      setPosition(current => advanceReplay(doc, current, elapsed, speed))
    }, 50)
    return () => window.clearInterval(timer)
  }, [playing, doc, speed, total, position.cursor >= total])

  useEffect(() => { if (playing && position.cursor >= total) setPlaying(false) }, [playing, position.cursor, total])

  const seek = (cursor: number) => {
    setPlaying(false)
    if (doc) setPosition(seekReplay(doc, cursor))
  }
  const togglePlay = () => {
    if (!total || loading) return
    if (position.cursor === total) seek(0)
    setPlaying(current => !current)
  }
  const disabled = loading || !total
  const visibleTasks = frame?.tasks ?? []
  const taskCounts = taskProgress(visibleTasks)
  const selectedFilter = visibleTasks.some(task => task.id === filter) ? filter : null

  return <dialog ref={dialog} className="replay-dialog" aria-labelledby="replay-title" onCancel={onClose}>
    <div className="replay-shell">
      <header className="replay-header">
        <div><h2 id="replay-title"><History size={20} />运行回放 <span className="replay-readonly">只读</span></h2>
          <p>按记录重现任务与工具调用。播放不会执行操作，也不会恢复文件。</p></div>
        <button className="icon-button" aria-label="关闭回放" onClick={onClose} autoFocus><X size={20} /></button>
      </header>
      <div className="replay-source">
        <span title={loaded?.label}>{loaded?.label ?? '正在读取运行日志…'}</span>
        <button className="secondary small" onClick={() => void loadRun()} disabled={loading}>重新读取本次运行</button>
        <button className="secondary small" onClick={() => fileInput.current?.click()} disabled={loading}><FileUp size={14} />导入日志</button>
        <input ref={fileInput} type="file" accept=".jsonl,.ndjson,application/x-ndjson" hidden
          aria-label="导入 events.jsonl" onChange={e => { void importFile(e.target.files?.[0]); e.target.value = '' }} />
      </div>
      {error && <p className="replay-notice job-error" role="alert">{error}</p>}
      {loading && <p className="replay-notice" role="status">正在读取事件记录…</p>}
      <section className="replay-controls" aria-label="回放控制">
        <div className="replay-buttons">
          <button className="icon-button" title="回到开头" aria-label="回到开头" onClick={() => seek(0)} disabled={disabled}><RotateCcw size={17} /></button>
          <button className="icon-button" title="上一事件" aria-label="上一事件" onClick={() => seek(position.cursor - 1)} disabled={disabled || !position.cursor}><SkipBack size={17} /></button>
          <button className="primary" onClick={togglePlay} disabled={disabled} aria-label={playing ? '暂停回放' : '播放回放'}>
            {playing ? <Pause size={16} /> : <Play size={16} />}{playing ? '暂停' : position.cursor === total && total ? '重播' : '播放'}
          </button>
          <button className="icon-button" title="下一事件" aria-label="下一事件" onClick={() => seek(position.cursor + 1)} disabled={disabled || position.cursor === total}><SkipForward size={17} /></button>
          <label className="replay-speed">速度<select value={speed} onChange={e => setSpeed(Number(e.target.value))} aria-label="回放速度">
            {REPLAY_SPEEDS.map(value => <option key={value} value={value}>{value}×</option>)}
          </select></label>
          <span className="grow" />
          <span className="replay-clock">{replayTime(position.time)} / {replayTime(doc?.duration ?? 0)}</span>
          <button className="text-button" onClick={() => seek(total)} disabled={disabled || position.cursor === total}>到结尾</button>
        </div>
        <input className="replay-timeline" type="range" min={0} max={Math.max(1, total)} step={1} value={position.cursor}
          onChange={e => seek(Number(e.target.value))} disabled={disabled} aria-label="回放时间线"
          aria-valuetext={`第 ${position.cursor} / ${total} 条事件，${replayTime(position.time)}`} />
        <div className="replay-position"><span>事件 {position.cursor.toLocaleString()} / {total.toLocaleString()}</span>
          <span>{event ? `#${event.seq} · ${event.type}` : '起点 · 尚未播放事件'}</span></div>
      </section>
      <div className="replay-body">
        {loaded?.notice && <p className="replay-notice">{loaded.notice}</p>}
        {!!doc?.warnings.length && <div className="replay-notice warning" role="status">{doc.warnings.map(item => <p key={item}>{item}</p>)}</div>}
        {doc && <p className="replay-note">时间从首条记录开始；运行中的日志固定在读取时刻。逐字流式输出通常不落盘，回放按已保存的完整消息展示。</p>}
        {frame && <>
          <section className="replay-overview" aria-label="当前回放状态">
            <div><span className="section-eyebrow">此刻状态</span><strong>{frame.status ? RUN_STATUS_LABEL[frame.status] : '尚无状态记录'}</strong></div>
            <div><span className="section-eyebrow">已完成任务</span><strong>{taskCounts.done} / {taskCounts.total}</strong></div>
            <div><span className="section-eyebrow">模型请求记录</span><strong>{frame.modelCalls}</strong></div>
            {frame.budget && <div><span className="section-eyebrow">Token 用量 / 总预算</span><strong>{frame.budget.used.toLocaleString()} / {frame.budget.limit.toLocaleString()}</strong>
              <small>{frame.budget.blocked ? '预算不足，运行等待恢复' : `请求中预留 ${frame.budget.reserved.toLocaleString()}`}</small></div>}
          </section>
          {doc?.metadata.prompt && <details className="replay-detail"><summary>原始需求</summary><p>{doc.metadata.prompt}</p></details>}
          {frame.plan && <details className="replay-detail"><summary>此刻的任务计划</summary><p>{frame.plan}</p></details>}
          {frame.error && <p className="replay-notice job-error">{frame.error}</p>}
          <TaskBoard tasks={frame.tasks} selected={selectedFilter} onSelect={id => setFilter(current => current === id ? null : id)} planning={false} />
          <ActivityFeed items={frame.feed} tasks={frame.tasks} taskFilter={selectedFilter} active={false}
            onClearFilter={() => setFilter(null)} replay />
          {frame.feed.length >= 2000 && <p className="replay-note">动态区展示当前位置最近 2,000 条；可向前拖动查看更早记录。</p>}
          {event && <details className="replay-detail"><summary>当前事件原文 · {event.ts}</summary><pre>{JSON.stringify(event, null, 2)}</pre></details>}
          {!total && !loading && <div className="log-empty">暂无可回放事件。可导入本地日志，或在运行保存新事件后重新读取。</div>}
        </>}
      </div>
    </div>
  </dialog>
}
