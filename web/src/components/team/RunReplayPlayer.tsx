import { useEffect, useRef, useState } from 'react'
import { FileUp, History, Pause, Play, RotateCcw, SkipBack, SkipForward, X } from 'lucide-react'
import { api, errMsg } from '../../api'
import { RUN_STATUS_LABEL } from '../../feed'
import { taskProgress } from '../../progress'
import { eventFrame } from '../../ruo-events'
import { emptyFrame, REPLAY_SPEEDS, replayTime } from '../../replay'
import { openReplayFile, PagedReplay, type ReplayView } from '../../paged-replay'
import ActivityFeed from './ActivityFeed'
import TaskBoard from './TaskBoard'
import './replay.css'

type Props = { runId: string; onClose: () => void }
type Loaded = { replay: PagedReplay; label: string; notice?: string }
const start: ReplayView = { frame: emptyFrame, time: 0 }

/** A modal isolates playback controls from the live run's composer and approval actions. */
export default function RunReplayPlayer({ runId, onClose }: Props) {
  const dialog = useRef<HTMLDialogElement>(null)
  const fileInput = useRef<HTMLInputElement>(null)
  const loadingRequest = useRef<AbortController | null>(null)
  const seekRequest = useRef<AbortController | null>(null)
  const [loaded, setLoaded] = useState<Loaded | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [view, setView] = useState<ReplayView>(start)
  const [seeking, setSeeking] = useState<number | null>(null)
  const [playing, setPlaying] = useState(false)
  const [speed, setSpeed] = useState(1)
  const [filter, setFilter] = useState<string | null>(null)
  const replay = loaded?.replay
  const doc = replay?.manifest
  const frame = loaded ? view.frame : null
  const event = view.event
  const cursor = view.frame.cursor
  const total = doc?.total ?? 0

  useEffect(() => {
    const el = dialog.current
    el?.showModal()
    return () => { el?.close(); loadingRequest.current?.abort(); seekRequest.current?.abort() }
  }, [])

  const load = async (open: (signal: AbortSignal) => Promise<Loaded>) => {
    loadingRequest.current?.abort()
    seekRequest.current?.abort()
    const controller = new AbortController()
    loadingRequest.current = controller
    setPlaying(false)
    setSeeking(null)
    setLoading(true)
    setError('')
    try {
      const next = await open(controller.signal)
      if (controller.signal.aborted) return
      setLoaded(next)
      setView(start)
      setFilter(null)
    } catch (e) {
      if (!controller.signal.aborted) setError(errMsg(e))
    } finally {
      if (!controller.signal.aborted) setLoading(false)
    }
  }

  const loadRun = () => load(async signal => {
    const source = await api.runReplay(runId, signal)
    return { replay: new PagedReplay(source, (range, pageSignal) => api.replayRange(runId, source.boundary, range, pageSignal)),
      label: `${runId}.events.jsonl`, notice: source.source === 'legacy' ? '该运行只保留了旧版事件摘要，可能缺少早期记录。' :
        source.source === 'missing' ? '该运行尚无已保存的事件，可稍后重新读取或导入本地日志。' : undefined }
  })

  useEffect(() => { void loadRun() }, [runId])

  const importFile = async (file?: File) => {
    if (!file) return
    await load(async signal => ({ replay: await openReplayFile(file, signal), label: file.name, notice: '本地日志仅在浏览器中读取，不会上传。' }))
  }

  useEffect(() => {
    if (!playing || !replay) return
    const controller = new AbortController()
    const began = performance.now(), from = view.time
    let timer: number
    const tick = async () => {
      try {
        const next = await replay.advance(from, performance.now() - began, speed, controller.signal)
        if (controller.signal.aborted) return
        setView(next)
        if (next.frame.cursor === total) setPlaying(false)
        else timer = window.setTimeout(tick, 50)
      } catch (e) {
        if (!controller.signal.aborted) { setPlaying(false); setError(errMsg(e)) }
      }
    }
    timer = window.setTimeout(tick, 0)
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [playing, replay, speed, total])

  const seek = async (target: number, playFromHere = false) => {
    if (!replay) return
    seekRequest.current?.abort()
    const controller = new AbortController()
    seekRequest.current = controller
    setPlaying(false)
    setSeeking(target)
    setError('')
    try {
      const next = await replay.at(target, controller.signal)
      if (controller.signal.aborted) return
      setView(next)
      setPlaying(playFromHere)
    } catch (e) {
      if (!controller.signal.aborted) setError(errMsg(e))
    } finally {
      if (!controller.signal.aborted) setSeeking(null)
    }
  }
  const togglePlay = () => {
    if (!total || loading) return
    if (cursor === total) void seek(0, true)
    else setPlaying(current => !current)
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
      {loading && <p className="replay-notice" role="status">正在读取事件目录…</p>}
      <section className="replay-controls" aria-label="回放控制">
        <div className="replay-buttons">
          <button className="icon-button" title="回到开头" aria-label="回到开头" onClick={() => seek(0)} disabled={disabled}><RotateCcw size={17} /></button>
          <button className="icon-button" title="上一事件" aria-label="上一事件" onClick={() => seek(cursor - 1)} disabled={disabled || !cursor}><SkipBack size={17} /></button>
          <button className="primary" onClick={togglePlay} disabled={disabled || seeking !== null} aria-label={playing ? '暂停回放' : '播放回放'}>
            {playing ? <Pause size={16} /> : <Play size={16} />}{playing ? '暂停' : cursor === total && total ? '重播' : '播放'}
          </button>
          <button className="icon-button" title="下一事件" aria-label="下一事件" onClick={() => seek(cursor + 1)} disabled={disabled || cursor === total}><SkipForward size={17} /></button>
          <label className="replay-speed">速度<select value={speed} onChange={e => setSpeed(Number(e.target.value))} aria-label="回放速度">
            {REPLAY_SPEEDS.map(value => <option key={value} value={value}>{value}×</option>)}
          </select></label>
          <span className="grow" />
          <span className="replay-clock">{replayTime(view.time)} / {replayTime(replay?.duration ?? 0)}</span>
          <button className="text-button" onClick={() => seek(total)} disabled={disabled || cursor === total}>到结尾</button>
        </div>
        <input className="replay-timeline" type="range" min={0} max={Math.max(1, total)} step={1} value={seeking ?? cursor}
          onChange={e => seek(Number(e.target.value))} disabled={disabled} aria-label="回放时间线"
          aria-valuetext={`第 ${seeking ?? cursor} / ${total} 条事件`} />
        <div className="replay-position"><span>事件 {cursor.toLocaleString()} / {total.toLocaleString()}</span>
          <span>{seeking !== null ? `正在读取第 ${seeking.toLocaleString()} 条事件…` :
            event ? `#${event.seq} · ${eventFrame(event).type}` : '起点 · 尚未播放事件'}</span></div>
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
          {doc?.run.prompt && <details className="replay-detail"><summary>原始需求</summary><p>{doc.run.prompt}</p></details>}
          {frame.plan && <details className="replay-detail"><summary>此刻的任务计划</summary><p>{frame.plan}</p></details>}
          {frame.error && <p className="replay-notice job-error">{frame.error}</p>}
          <TaskBoard tasks={frame.tasks} projectRevision={frame.executionPlanRevision} selected={selectedFilter} onSelect={id => setFilter(current => current === id ? null : id)} planning={false} />
          <ActivityFeed items={frame.feed} tasks={frame.tasks} taskFilter={selectedFilter} active={false}
            onClearFilter={() => setFilter(null)} replay />
          {frame.feed.length >= 2000 && <p className="replay-note">动态区展示当前位置最近 2,000 条；可向前拖动查看更早记录。</p>}
          {event && <details className="replay-detail"><summary>当前事件原文 · {event.ts}</summary><pre>{JSON.stringify(eventFrame(event), null, 2)}</pre></details>}
          {!total && !loading && <div className="log-empty">暂无可回放事件。可导入本地日志，或在运行保存新事件后重新读取。</div>}
        </>}
      </div>
    </div>
  </dialog>
}
