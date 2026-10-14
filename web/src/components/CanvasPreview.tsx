import { useCallback, useEffect, useRef, useState } from 'react'
import type { CSSProperties } from 'react'
import {
  AlertTriangle, ChevronDown, ChevronsLeft, ChevronsRight, ExternalLink, Gamepad2, LoaderCircle, Maximize2, RectangleHorizontal,
  RectangleVertical, RotateCw, Scan, Send, Square, Wrench, X,
} from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { api, errMsg } from '../api'
import { PREVIEW_SIZES, isPreviewSize, previewEffect, type PreviewSize } from '../canvas'
import { useEvents, useProjectEvents } from '../events'
import { usePreviewIssues } from '../preview-frame'
import { fixRequest, MAX_ISSUES } from '../preview-issues'
import { ACTIVE_RUN_STATUSES, TERMINAL_RUN_STATUSES, type Project, type RunStatus } from '../types'

const AUTO_KEY = 'ruojing.canvasPreviewAuto'
const SIZE_KEY = 'ruojing.canvasPreviewSize'
const SIZE_ICONS: Record<PreviewSize, LucideIcon> = { fill: Scan, landscape: RectangleHorizontal, portrait: RectangleVertical, square: Square }

export type GameWatch = {
  /** 进行中的运行数。 */
  running: number
  /** 每次需要刷新预览时递增。 */
  version: number
  /** 触发最近一次刷新的事件时间；预览在此之后才加载的就已是新内容。 */
  changedAt: number
  /** 专家运行中已改动游戏文件，等运行结束再刷新。 */
  pending: boolean
}

/** 订阅项目事件：跟踪进行中的运行与游戏文件变化，供预览台决定何时刷新。切换侧栏页签时不丢状态。 */
export function useGameWatch(pid: string, onRunEnd: (runId: string, status: RunStatus) => void): GameWatch {
  const { subscribe } = useProjectEvents(pid)
  const runs = useRef(new Set<string>())
  const [running, setRunning] = useState(0)
  const [change, setChange] = useState({ version: 0, changedAt: 0, pending: false })
  const timer = useRef<number | undefined>(undefined)

  const loadRuns = useCallback(() => {
    api.runs(pid).then(list => {
      runs.current = new Set(list.filter(r => ACTIVE_RUN_STATUSES.includes(r.status)).map(r => r.id))
      setRunning(runs.current.size)
    }).catch(() => {})
  }, [pid])
  useEffect(() => { loadRuns() }, [loadRuns])
  useEffect(() => () => window.clearTimeout(timer.current), [])

  useEvents(subscribe, ev => {
    if (ev.type === 'connection.restored') { loadRuns(); return }
    if (ev.type === 'run.status' && ev.run_id) {
      const ended = TERMINAL_RUN_STATUSES.includes(ev.data.status)
      if (ended) runs.current.delete(ev.run_id)
      else runs.current.add(ev.run_id)
      setRunning(runs.current.size)
      if (ended) onRunEnd(ev.run_id, ev.data.status)
    }
    const effect = previewEffect(ev, runs.current.size > 0)
    if (effect === 'stale') setChange(c => c.pending ? c : { ...c, pending: true })
    else if (effect === 'reload') {
      // 一次同步会连发多个文件事件，合并成一次刷新。
      const at = Date.now()
      window.clearTimeout(timer.current)
      timer.current = window.setTimeout(() => setChange(c => ({ version: c.version + 1, changedAt: at, pending: false })), 350)
    }
  })
  return { running, ...change }
}

type Props = {
  project: Project
  watch: GameWatch
  pendingTotal: number
  busy: boolean
  wide: boolean
  onWide: () => void
  onSync: () => void
  onFix: (prompt: string) => void
  onOpenProject: () => void
}

/** 右侧预览台：边改画布边试玩。直写数值后自动刷新；专家修改期间等运行结束再刷新。 */
export function PreviewPane({ project, watch, pendingTotal, busy, wide, onWide, onSync, onFix, onOpenProject }: Props) {
  const frame = useRef<HTMLIFrameElement>(null)
  const [view, setView] = useState<{ src: string; nonce: number } | null>(null)
  const [status, setStatus] = useState<'loading' | 'ready' | 'missing' | 'error'>('loading')
  const [error, setError] = useState('')
  const [stale, setStale] = useState(false)
  const [auto, setAuto] = useState(() => localStorage.getItem(AUTO_KEY) !== 'off')
  const [size, setSize] = useState<PreviewSize>(() => { const v = localStorage.getItem(SIZE_KEY); return isPreviewSize(v) ? v : 'fill' })
  const [showIssues, setShowIssues] = useState(false)
  const [issues, setIssues] = usePreviewIssues(project.id, view?.src ?? '', view?.nonce ?? 0, frame)
  const request = useRef(0)
  const loadedAt = useRef(0)
  const seen = useRef(watch.version)

  const load = useCallback(async () => {
    const ticket = ++request.current
    loadedAt.current = Date.now()
    setStale(false); setShowIssues(false)
    setStatus(s => s === 'ready' ? s : 'loading')
    try {
      const { url } = await api.preview(project.id)
      if (ticket !== request.current) return
      // 同一项目的能力地址在有效期内不变，靠 nonce 重建 iframe 才会真正重载。
      setView(v => ({ src: url, nonce: (v?.nonce ?? 0) + 1 }))
      setStatus('ready')
    } catch (e) {
      if (ticket !== request.current) return
      setView(null)
      if ((e as { status?: number }).status === 404) setStatus('missing')
      else { setError(errMsg(e)); setStatus('error') }
    }
  }, [project.id])

  useEffect(() => { void load() }, [load])

  useEffect(() => {
    if (watch.version === seen.current) return
    seen.current = watch.version
    if (watch.changedAt < loadedAt.current) return
    // 还没有预览时总是重查：专家刚做出第一个可试玩版本。
    if (auto || status !== 'ready') void load()
    else setStale(true)
  }, [watch.version])

  function toggleAuto() {
    const next = !auto
    setAuto(next)
    localStorage.setItem(AUTO_KEY, next ? 'on' : 'off')
    if (next && (stale || (watch.pending && !watch.running))) void load()
  }
  function chooseSize(next: PreviewSize) {
    setSize(next)
    localStorage.setItem(SIZE_KEY, next)
  }

  const outdated = stale || watch.pending
  const chip = watch.running
    ? { cls: 'busy', text: watch.pending ? (auto ? '专家修改中，完成后自动刷新' : '专家修改中') : '专家工作中' }
    : outdated ? { cls: 'warn', text: '游戏已更新，点刷新查看' }
    : status === 'ready' ? { cls: 'good', text: auto ? '实时预览' : '可试玩' }
    : null
  const ratio = PREVIEW_SIZES[size].ratio
  const src = view ? `${view.src}${view.src.includes('?') ? '&' : '?'}_r=${view.nonce}` : ''

  return (
    <div className="cv-preview">
      <div className="cv-preview-bar">
        {chip ? <span className={`status-chip ${chip.cls}`} title={chip.text}><i /><span>{chip.text}</span></span> : <span className="status-chip"><i />预览台</span>}
        <span className="grow" />
        <button className={'cv-icon' + (outdated ? ' attention' : '')} title="重新加载" aria-label="重新加载" disabled={status === 'loading'} onClick={() => void load()}>
          <RotateCw size={14} /></button>
        <button className="cv-icon" title="全屏试玩" aria-label="全屏试玩" disabled={!view} onClick={() => frame.current?.requestFullscreen?.()}><Maximize2 size={14} /></button>
        {view ? <a className="cv-icon" title="新窗口打开" aria-label="新窗口打开" href={view.src} target="_blank" rel="noreferrer"><ExternalLink size={14} /></a>
          : <button className="cv-icon" aria-label="新窗口打开" disabled><ExternalLink size={14} /></button>}
        <button className="cv-icon" title={wide ? '收窄侧栏' : '加宽侧栏'} aria-label={wide ? '收窄侧栏' : '加宽侧栏'} onClick={onWide}>
          {wide ? <ChevronsRight size={14} /> : <ChevronsLeft size={14} />}</button>
      </div>

      {issues.length > 0 && (
        <div className="cv-preview-issues" role="alert">
          <div className="cv-preview-issues-head">
            <AlertTriangle size={13} /><b>{issues.length >= MAX_ISSUES ? `${MAX_ISSUES}+` : issues.length} 个运行错误</b>
            <span className="grow" />
            <button aria-expanded={showIssues} onClick={() => setShowIssues(v => !v)}>详情<ChevronDown size={12} className={showIssues ? 'flip' : ''} /></button>
            <button aria-label="清除错误" onClick={() => setIssues([])}><X size={13} /></button>
          </div>
          {showIssues ? (
            <ol>{issues.map(issue => <li key={`${issue.message}|${issue.source}|${issue.line}`}><code>{issue.message}</code>
              {issue.source && <small>{issue.source}{issue.line ? `:${issue.line}` : ''}{issue.count > 1 ? ` · ${issue.count} 次` : ''}</small>}</li>)}</ol>
          ) : <code className="cv-preview-issue-first">{issues[0].message}</code>}
          <button className="btn small primary" disabled={busy} onClick={() => onFix(fixRequest(issues))}>
            {busy ? <LoaderCircle size={13} className="spin" /> : <Wrench size={13} />}让专家修复</button>
        </div>
      )}

      <div className={`cv-preview-stage size-${size}`} style={ratio ? { '--ratio': ratio } as CSSProperties : undefined}>
        {status === 'ready' && view ? (
          <iframe ref={frame} key={view.nonce} className="cv-preview-frame" src={src} title={`试玩 ${project.name}`}
            sandbox="allow-scripts allow-same-origin allow-pointer-lock" referrerPolicy="no-referrer"
            allow="autoplay; fullscreen; gamepad; cross-origin-isolated" />
        ) : status === 'loading' ? (
          <p className="cv-preview-empty" role="status"><LoaderCircle size={18} className="spin" />正在准备试玩…</p>
        ) : status === 'missing' ? (
          <div className="cv-preview-empty">
            <Gamepad2 size={24} />
            <strong>还没有可试玩的页面</strong>
            <p>{project.engine === 'web' ? '让专家把游戏做出来后，这里会自动出现试玩画面。' : '引擎项目需要先在项目的工程页导出 Web 版本，导出后即可在这里试玩。'}</p>
            <div><button className="btn small" onClick={() => void load()}><RotateCw size={13} />重新检查</button>
              <button className="btn small" onClick={onOpenProject}>打开项目</button></div>
          </div>
        ) : (
          <div className="cv-preview-empty">
            <AlertTriangle size={22} />
            <strong>预览加载失败</strong>
            <p>{error}</p>
            <button className="btn small" onClick={() => void load()}><RotateCw size={13} />重试</button>
          </div>
        )}
      </div>

      <div className="cv-preview-foot">
        <div className="cv-preview-sizes" role="radiogroup" aria-label="画面比例">
          {(Object.keys(PREVIEW_SIZES) as PreviewSize[]).map(id => {
            const Icon = SIZE_ICONS[id]
            return <button key={id} role="radio" aria-checked={size === id} className={size === id ? 'active' : ''} title={PREVIEW_SIZES[id].label}
              aria-label={PREVIEW_SIZES[id].label} onClick={() => chooseSize(id)}><Icon size={13} /></button>
          })}
        </div>
        <span className="grow" />
        <button type="button" role="switch" aria-checked={auto} className="cv-preview-auto" title="游戏文件变化后自动重新加载" onClick={toggleAuto}>
          <i className={'cv-switch' + (auto ? ' on' : '')}><i /></i>自动刷新</button>
      </div>

      {pendingTotal > 0 && (
        <div className="cv-preview-sync">
          <span>画布上有 <b>{pendingTotal}</b> 处改动还没进入游戏</span>
          <button className="btn small primary" disabled={busy} onClick={onSync}><Send size={13} />同步</button>
        </div>
      )}
    </div>
  )
}
