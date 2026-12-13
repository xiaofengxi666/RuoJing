import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { CSSProperties } from 'react'
import {
  AlertCircle, AlertTriangle, ArrowLeft, Check, ChevronDown, ChevronsLeft, ChevronsRight, Clock, ExternalLink, Gamepad2, Layers, Link2,
  LoaderCircle, LocateFixed, Maximize2, MonitorPlay, MousePointer2, Play, RectangleHorizontal, RectangleVertical, Redo2, RefreshCw,
  RotateCw, Scan, Send, ShieldCheck, SlidersHorizontal, Square, Undo2, Wrench, X,
} from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { api, ApiError, errMsg } from '../../api'
import PlayAnnotation from '../project/PlayAnnotation'
import { editablePreview } from '../../play-annotation'
import {
  NODE_SPECS, PREVIEW_SIZES, directChanges, hasItems, isPreviewSize, nodeSummary, previewEffect,
  type Diff, type Pending, type PreviewSize,
} from '../../canvas'
import { useEvents, useProjectEvents } from '../../events'
import { usePreviewIssues } from '../../preview-frame'
import { fixRequest, MAX_ISSUES, type PreviewIssue } from '../../preview-issues'
import {
  ACTIVE_RUN_STATUSES, TERMINAL_RUN_STATUSES,
  type BuildAction, type BuildResult, type CanvasNode, type CanvasNodeData, type CanvasNodeType, type GameTuning, type Project, type RunStatus,
} from '../../types'
import { engineShort, projectKind } from '../../ui'
import { NODE_ICONS, NodeFields } from './CanvasNodes'
import { ResourceLink } from '../shared/Resource'
import { exportTargets, isLocalToolchain, verificationLabel, wechatPreviewHint } from '../../toolchains'
import BuildDiagnostics from '../project/BuildDiagnostics'
import WechatDeviceReview from '../project/WechatDeviceReview'
import { RuntimeTraceDetails, RuntimeTraceToggle, useRuntimeEntityTrace, type SourceLocation } from './RuntimeEntityTrace'

const AUTO_KEY = 'ruojing.canvasPreviewAuto'
const SIZE_KEY = 'ruojing.canvasPreviewSize'
const SIZE_ICONS: Record<PreviewSize, LucideIcon> = { fill: Scan, landscape: RectangleHorizontal, portrait: RectangleVertical, square: Square }
const SIZE_SHORT: Record<PreviewSize, string> = { fill: '铺满', landscape: '横屏', portrait: '竖屏', square: '方形' }
const BUILD_ACTIONS: { id: BuildAction; label: string; icon: LucideIcon; hint: string }[] = [
  { id: 'validate', label: '校验', icon: ShieldCheck, hint: '校验工程语法与配置' },
  { id: 'run', label: '运行', icon: Play, hint: '执行当前平台的运行检查' },
  { id: 'export', label: '导出', icon: Gamepad2, hint: '导出当前平台产物' },
]

function buildActions(engine: Project['engine']) {
  return engine === 'unreal' ? BUILD_ACTIONS.map(action => action.id === 'run'
    ? { ...action, label: '本机试玩', hint: '打开项目试玩页，启动 Windows 游戏' } : action) : BUILD_ACTIONS
}

const UNREAL_PLAY_HINT = '打开项目试玩页，在本机启动已打包的 Windows 游戏。'

export type GameWatch = {
  /** 进行中的运行数。 */
  running: number
  /** 每次需要刷新预览时递增。 */
  version: number
  /** 触发最近一次刷新的事件时间；预览在此之后才加载的就已是新内容。 */
  changedAt: number
  /** 专家运行中已改动游戏文件，等运行结束再刷新。 */
  pending: boolean
  /** Publication and reconnect events also cover games made outside the canvas. */
  productionVersion: number
}

/** 订阅项目事件：跟踪进行中的运行与游戏文件变化，供预览台决定何时刷新。切换侧栏页签时不丢状态。 */
export function useGameWatch(pid: string, onRunEnd: (runId: string, status: RunStatus) => void,
                             onTask?: (runId: string, task: { status: string; canvas_node_ids?: string[] }) => void): GameWatch {
  const { subscribe } = useProjectEvents(pid)
  const runs = useRef(new Set<string>())
  const [running, setRunning] = useState(0)
  const [productionVersion, setProductionVersion] = useState(0)
  const [change, setChange] = useState({ version: 0, changedAt: 0, pending: false })
  const timer = useRef<number | undefined>(undefined)
  const runRequest = useRef(0)
  const runChanges = useRef<Map<string, RunStatus> | null>(null)

  const loadRuns = useCallback(() => {
    const ticket = ++runRequest.current
    const changes = new Map<string, RunStatus>()
    runChanges.current = changes
    api.activeRuns(pid).then(list => {
      if (ticket !== runRequest.current) return
      runs.current = new Set(list.filter(r => ACTIVE_RUN_STATUSES.includes(r.status)).map(r => r.id))
      for (const [rid, status] of changes) {
        if (ACTIVE_RUN_STATUSES.includes(status)) runs.current.add(rid)
        else runs.current.delete(rid)
      }
      runChanges.current = null
      setRunning(runs.current.size)
    }).catch(() => { if (ticket === runRequest.current) runChanges.current = null })
  }, [pid])
  useEffect(() => { loadRuns(); return () => { runRequest.current++ } }, [loadRuns])
  useEffect(() => () => window.clearTimeout(timer.current), [])

  useEvents(subscribe, ev => {
    if (['project.version', 'connection.restored', 'project.restored', 'wechat.preview.updated'].includes(ev.type)) setProductionVersion(v => v + 1)
    if (ev.type === 'connection.restored') { loadRuns(); return }
    if (ev.type === 'run.status' && ev.run_id) {
      runChanges.current?.set(ev.run_id, ev.data.status)
      const ended = TERMINAL_RUN_STATUSES.includes(ev.data.status)
      if (ACTIVE_RUN_STATUSES.includes(ev.data.status)) runs.current.add(ev.run_id)
      else runs.current.delete(ev.run_id)
      setRunning(runs.current.size)
      if (ended) onRunEnd(ev.run_id, ev.data.status)
    }
    if (ev.type === 'task.status' && ev.run_id) onTask?.(ev.run_id, ev.data as { status: string; canvas_node_ids?: string[] })
    const effect = previewEffect(ev, runs.current.size > 0)
    if (effect === 'stale') setChange(c => c.pending ? c : { ...c, pending: true })
    else if (effect === 'reload') {
      // 一次同步会连发多个文件事件，合并成一次刷新。
      const at = Date.now()
      window.clearTimeout(timer.current)
      timer.current = window.setTimeout(() => setChange(c => ({ version: c.version + 1, changedAt: at, pending: false })), 350)
    }
  })
  return { running, productionVersion, ...change }
}

/** 侧栏预览与独立工程台共享的画布上下文，保证两处状态与撤销栈完全一致。 */
export type PreviewContext = {
  project: Project
  nodes: CanvasNode[]
  selected: CanvasNode | null
  canvasRevision: string | null
  openSource: (source: SourceLocation) => void
  pending: Pending[]
  pendingTotal: number
  dirtyOf: Record<string, number>
  watch: GameWatch
  busy: boolean
  /** 画布侧栏的提示（专家进度、同步失败等）；工程台盖住了侧栏，需要在这里同样显示。 */
  notice: string | null
  dismissNotice: () => void
  canUndo: boolean
  canRedo: boolean
  undo: () => void
  redo: () => void
  pick: (id: string | null) => void
  locate: (id: string) => void
  update: (id: string, patch: Partial<CanvasNodeData[CanvasNodeType]>, key?: string) => void
  rename: (id: string, name: string) => void
  sync: () => void
  quickApply: () => void
  extract: () => void
  fix: (prompt: string) => void
  undoTuning: (tuning: GameTuning) => void
  openProject: () => void
}

/** 预览运行态（iframe 地址、刷新策略、画幅、运行错误），侧栏预览台与工程台各持一份。 */
function usePreviewRuntime(project: Project, watch: GameWatch) {
  const editable = project.engine === 'web' || project.engine === 'dsl'
  const frame = useRef<HTMLIFrameElement>(null)
  const [view, setView] = useState<{ src: string; nonce: number; sourceRevision?: string; revision?: string } | null>(null)
  const [status, setStatus] = useState<'loading' | 'ready' | 'missing' | 'error'>('loading')
  const [error, setError] = useState('')
  const [stale, setStale] = useState(false)
  const [auto, setAuto] = useState(() => localStorage.getItem(AUTO_KEY) !== 'off')
  const [size, setSize] = useState<PreviewSize>(() => { const v = localStorage.getItem(SIZE_KEY); return isPreviewSize(v) ? v : 'fill' })
  const [issues, setIssues] = usePreviewIssues(project.id, view?.src ?? '', view?.nonce ?? 0, frame)
  const request = useRef(0)
  const loadedAt = useRef(0)
  const seen = useRef(watch.version)

  const load = useCallback(async () => {
    const ticket = ++request.current
    loadedAt.current = Date.now()
    setStale(false)
    setStatus(s => s === 'ready' ? s : 'loading')
    try {
      const { url, source_revision, revision } = await api.preview(project.id, editable).catch(error => {
        // Large Web games can still be played from a live grant when a frozen build is unavailable.
        if (editable && project.engine === 'web' && error instanceof ApiError && error.status === 409) return api.preview(project.id)
        throw error
      })
      if (ticket !== request.current) return
      // 同一项目的能力地址在有效期内不变，靠 nonce 重建 iframe 才会真正重载。
      setView(v => ({ src: url, nonce: (v?.nonce ?? 0) + 1, sourceRevision: source_revision, revision }))
      setStatus('ready')
    } catch (e) {
      if (ticket !== request.current) return
      setView(null)
      if ((e as { status?: number }).status === 404) setStatus('missing')
      else { setError(errMsg(e)); setStatus('error') }
    }
  }, [project.id, project.engine, editable])

  useEffect(() => { void load() }, [load])

  useEffect(() => {
    if (watch.version === seen.current) return
    seen.current = watch.version
    if (watch.changedAt < loadedAt.current) return
    // 还没有预览时总是重查：专家刚做出第一个可试玩版本。
    if (auto || status !== 'ready') void load()
    else setStale(true)
  }, [watch.version, watch.changedAt, auto, status, load])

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

  return { frame, view, status, error, stale, outdated, auto, size, issues, setIssues, chip, ratio,
    src: editable && view?.revision ? editablePreview(src) : src, load, toggleAuto, chooseSize }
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
  onOpenStage?: () => void
  nodes: CanvasNode[]
  selected: CanvasNode | null
  canvasRevision: string | null
  onLocateNode: (id: string) => void
  onOpenSource: (source: SourceLocation) => void
}

/** 右侧预览台：边改画布边试玩。直写数值后自动刷新；专家修改期间等运行结束再刷新。 */
export function PreviewPane({ project, watch, pendingTotal, busy, wide, onWide, onSync, onFix, onOpenProject, onOpenStage,
  nodes, selected, canvasRevision, onLocateNode, onOpenSource }: Props) {
  const rt = usePreviewRuntime(project, watch)
  const trace = useRuntimeEntityTrace({ pid: project.id, frame: rt.frame, src: project.engine === 'dsl' ? rt.src : '',
    sourceRevision: rt.view?.sourceRevision, sourceSignal: watch.version, canvasRevision, selectedNode: selected?.id, onPickNode: onLocateNode })
  const [showIssues, setShowIssues] = useState(false)
  useEffect(() => { setShowIssues(false) }, [rt.view?.src, rt.view?.nonce])

  return (
    <div className="cv-preview">
      <div className="cv-preview-bar">
        {rt.chip ? <span className={`status-chip ${rt.chip.cls}`} title={rt.chip.text}><i /><span>{rt.chip.text}</span></span> : <span className="status-chip"><i />预览台</span>}
        <span className="grow" />
        <PlayAnnotation key={rt.src} project={project} frame={rt.frame} src={rt.src} revision={rt.view?.revision}
          disabled={busy || !!watch.running || rt.outdated} placement="sidebar" />
        {project.engine === 'dsl' && <RuntimeTraceToggle trace={trace} className="cv-icon" />}
        <button className={'cv-icon' + (rt.outdated ? ' attention' : '')} title="重新加载" aria-label="重新加载" disabled={rt.status === 'loading'} onClick={() => void rt.load()}>
          <RotateCw size={14} /></button>
        <button className="cv-icon" title="全屏试玩" aria-label="全屏试玩" disabled={!rt.view} onClick={() => rt.frame.current?.requestFullscreen?.()}><Maximize2 size={14} /></button>
        {rt.view ? <a className="cv-icon" title="新窗口打开" aria-label="新窗口打开" href={rt.view.src} target="_blank" rel="noreferrer"><ExternalLink size={14} /></a>
          : <button className="cv-icon" aria-label="新窗口打开" disabled><ExternalLink size={14} /></button>}
        <button className="cv-icon" title={wide ? '收窄侧栏' : '加宽侧栏'} aria-label={wide ? '收窄侧栏' : '加宽侧栏'} onClick={onWide}>
          {wide ? <ChevronsRight size={14} /> : <ChevronsLeft size={14} />}</button>
      </div>

      {rt.issues.length > 0 && (
        <div className="cv-preview-issues" role="alert">
          <div className="cv-preview-issues-head">
            <AlertTriangle size={13} /><b>{rt.issues.length >= MAX_ISSUES ? `${MAX_ISSUES}+` : rt.issues.length} 个运行错误</b>
            <span className="grow" />
            <button aria-expanded={showIssues} onClick={() => setShowIssues(v => !v)}>详情<ChevronDown size={12} className={showIssues ? 'flip' : ''} /></button>
            <button aria-label="清除错误" onClick={() => rt.setIssues([])}><X size={13} /></button>
          </div>
          {showIssues ? (
            <ol>{rt.issues.map(issue => <li key={`${issue.message}|${issue.source}|${issue.line}`}><code>{issue.message}</code>
              {issue.source && <small>{issue.source}{issue.line ? `:${issue.line}` : ''}{issue.count > 1 ? ` · ${issue.count} 次` : ''}</small>}</li>)}</ol>
          ) : <code className="cv-preview-issue-first">{rt.issues[0].message}</code>}
          <button className="btn small primary" disabled={busy} onClick={() => onFix(fixRequest(rt.issues))}>
            {busy ? <LoaderCircle size={13} className="spin" /> : <Wrench size={13} />}让专家修复</button>
        </div>
      )}

      <RuntimeTraceDetails trace={trace} nodes={nodes} onLocateNode={onLocateNode} onOpenSource={onOpenSource} />
      <div className={`cv-preview-stage size-${rt.size}`} style={rt.ratio ? { '--ratio': rt.ratio } as CSSProperties : undefined}>
        {rt.status === 'ready' && rt.view ? (
          <iframe ref={rt.frame} key={rt.view.nonce} className="cv-preview-frame" src={rt.src} title={`试玩 ${project.name}`} onLoad={trace.onLoad}
            sandbox="allow-scripts allow-same-origin allow-pointer-lock" referrerPolicy="no-referrer"
            allow="autoplay; fullscreen; gamepad; cross-origin-isolated" />
        ) : rt.status === 'loading' ? (
          <p className="cv-preview-empty" role="status"><LoaderCircle size={18} className="spin" />正在准备试玩…</p>
        ) : rt.status === 'missing' ? (
          <div className="cv-preview-empty">
            <Gamepad2 size={24} />
            <strong>{project.engine === 'wechat' ? '微信扫码预览' : project.engine === 'unreal' ? 'Windows 本机试玩' : '还没有可试玩的页面'}</strong>
            <p>{project.engine === 'wechat' ? wechatPreviewHint : project.engine === 'unreal' ? UNREAL_PLAY_HINT : project.engine === 'web' ? '让专家把游戏做出来后，这里会自动出现试玩画面。' : '引擎项目需要先在项目的工程页导出 Web 版本，导出后即可在这里试玩。'}</p>
            <div><button className="btn small" onClick={() => void rt.load()}><RotateCw size={13} />重新检查</button>
              <button className="btn small" onClick={onOpenProject}>{project.engine === 'unreal' ? '前往本机试玩' : '打开项目'}</button></div>
          </div>
        ) : (
          <div className="cv-preview-empty">
            <AlertTriangle size={22} />
            <strong>预览加载失败</strong>
            <p>{rt.error}</p>
            <button className="btn small" onClick={() => void rt.load()}><RotateCw size={13} />重试</button>
          </div>
        )}
        {onOpenStage && (
          <button type="button" className="cv-stage-entry" title="进入试玩工程台：整窗试玩、调参、校验与同步" aria-label="进入试玩工程台" onClick={onOpenStage}>
            <Maximize2 size={13} />工程台
          </button>
        )}
      </div>

      <div className="cv-preview-foot">
        <div className="cv-preview-sizes" role="radiogroup" aria-label="画面比例">
          {(Object.keys(PREVIEW_SIZES) as PreviewSize[]).map(id => {
            const Icon = SIZE_ICONS[id]
            return <button key={id} role="radio" aria-checked={rt.size === id} className={rt.size === id ? 'active' : ''} title={PREVIEW_SIZES[id].label}
              aria-label={PREVIEW_SIZES[id].label} onClick={() => rt.chooseSize(id)}><Icon size={13} /></button>
          })}
        </div>
        <span className="grow" />
        <button type="button" role="switch" aria-checked={rt.auto} className="cv-preview-auto" title="游戏文件变化后自动重新加载" onClick={rt.toggleAuto}>
          <i className={'cv-switch' + (rt.auto ? ' on' : '')}><i /></i>自动刷新</button>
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

// --- 试玩工程台：整窗的独立预览与调试页（参照若灵 PreviewFullView 架构） ----------------------------

type InspectorTab = 'props' | 'nodes' | 'check'

function summarizeCanvas(nodes: CanvasNode[], pendingTotal: number) {
  const gameNodes = nodes.filter(n => n.type !== 'note')
  const items = gameNodes.reduce((sum, n) => sum + (hasItems(n) ? n.data.items.length : 0), 0)
  const bound = gameNodes.reduce((sum, n) => sum + (hasItems(n) ? n.data.items.filter(i => i.binding).length : 0), 0)
  const parts = [`${gameNodes.length} 个节点`, items ? `${items} 项数值（${bound} 直写）` : '', pendingTotal ? `${pendingTotal} 处待同步` : '已同步'].filter(Boolean)
  return parts.join(' · ')
}

/**
 * 专门的试玩工程台页面：顶栏（返回画布、工程状态、撤销/重做、同步到游戏）、左侧工具竖条（画幅比例、重载、自动刷新、校验/冒烟/导出）、
 * 中央试玩视口（悬浮状态与运行错误提示、底部快捷节点坞）、右侧检查器（属性调参 / 节点清单 / 工程检查与待同步）。
 * 与画布共享同一份文档和撤销栈，边玩边调数值可立即直写进游戏。
 */
export function PreviewFullView({ context, close }: { context: PreviewContext; close: () => void }) {
  const { project, nodes, selected, pending, pendingTotal, watch, busy } = context
  const rt = usePreviewRuntime(project, watch)
  const [tab, setTab] = useState<InspectorTab>('props')
  const [building, setBuilding] = useState<BuildAction | null>(null)
  const [buildResult, setBuildResult] = useState<BuildResult | null>(null)
  const [buildError, setBuildError] = useState<string | null>(null)
  const [gameTuning, setGameTuning] = useState<GameTuning | null>(null)
  const [tuningError, setTuningError] = useState('')
  const trace = useRuntimeEntityTrace({ pid: project.id, frame: rt.frame, src: project.engine === 'dsl' ? rt.src : '',
    sourceRevision: rt.view?.sourceRevision, sourceSignal: watch.version, canvasRevision: context.canvasRevision,
    selectedNode: selected?.id, onPickNode: id => { context.pick(id); setTab('props') } })

  const directCount = useMemo(() => directChanges(pending).length, [pending])
  const gameNodes = useMemo(() => nodes.filter(n => n.type !== 'note'), [nodes])
  const buildFailed = Boolean(buildError || (buildResult && !buildResult.ok && buildResult.error_code !== 'DEVICE_REVIEW_REQUIRED'))
  const checkBadge = rt.issues.length + Number(buildFailed) + pendingTotal
  const hasErrors = rt.issues.length > 0 || buildFailed

  useEffect(() => {
    if (project.engine !== 'web') { setGameTuning(null); return }
    let live = true
    api.gameTuning(project.id).then(result => { if (live) setGameTuning(result) }).catch(() => { if (live) setGameTuning(null) })
    return () => { live = false }
  }, [project.id, project.engine, watch.productionVersion, watch.version])

  // 点选节点时切回属性页直接调参（除非当前正在看检查页且无选中变化）。
  useEffect(() => { if (selected) setTab(t => t === 'check' ? t : 'props') }, [selected?.id])

  async function runBuild(action: BuildAction, target?: string) {
    if (building) return
    if (project.engine === 'unreal' && action === 'run') return context.openProject()
    setBuilding(action)
    setBuildError(null)
    setBuildResult(null)
    setTab('check')
    try {
      const res = await api.build(project.id, action, target)
      setBuildResult(res)
      if (res.ok && action === 'export') void rt.load()
    } catch (e) {
      setBuildError(errMsg(e))
    } finally {
      setBuilding(null)
    }
  }

  async function undoTuning() {
    if (!gameTuning?.can_undo || context.pendingTotal || busy) return
    setTuningError('')
    try {
      const restored = await api.undoGameTuning(project.id, gameTuning.current_revision)
      setGameTuning(restored)
      context.undoTuning(restored)
    } catch (error) {
      setTuningError(errMsg(error))
    }
  }

  return (
    <div className="cv-full" role="dialog" aria-modal="true" aria-label="试玩工程台">
      <header className="st-head">
        <button type="button" className="st-back" onClick={close} title="返回画布 (Esc)"><ArrowLeft size={16} />画布</button>
        <i className="st-divider" />
        <span className="st-logo"><MonitorPlay size={16} /></span>
        <div className="st-title">
          <strong>试玩工程台</strong>
          <small>{project.name} · {projectKind(project)} · {summarizeCanvas(nodes, pendingTotal)}</small>
        </div>
        <span className="st-spacer" />
        <div className="st-group">
          <button type="button" className="st-icon" title={context.canUndo ? '撤销 (Ctrl+Z)' : '撤销上次数值同步'}
            aria-label={context.canUndo ? '撤销' : '撤销上次数值同步'}
            disabled={context.canUndo ? false : !gameTuning?.can_undo || context.pendingTotal > 0 || busy}
            onClick={context.canUndo ? context.undo : () => void undoTuning()}><Undo2 size={16} /></button>
          <button type="button" className="st-icon" title="重做 (Ctrl+Shift+Z)" aria-label="重做" disabled={!context.canRedo} onClick={context.redo}><Redo2 size={16} /></button>
        </div>
        {directCount > 0 && (
          <button type="button" className="st-secondary" disabled={busy} title="把关联源码的数值立即写入游戏并刷新试玩" onClick={context.quickApply}>
            {busy ? <LoaderCircle size={14} className="spin" /> : <Link2 size={14} />}直写 {directCount} 项数值
          </button>
        )}
        <button type="button" className="st-primary" disabled={busy || pendingTotal === 0} onClick={context.sync}>
          <Send size={15} />同步到游戏{pendingTotal > 0 ? ` (${pendingTotal})` : ''}
        </button>
      </header>

      <nav className="st-rail" aria-label="工程工具">
        {(Object.keys(PREVIEW_SIZES) as PreviewSize[]).map(id => {
          const Icon = SIZE_ICONS[id]
          return (
            <button key={id} type="button" className={rt.size === id ? 'active' : ''} aria-pressed={rt.size === id}
              title={`画幅：${PREVIEW_SIZES[id].label}`} onClick={() => rt.chooseSize(id)}>
              <Icon size={18} /><span>{SIZE_SHORT[id]}</span>
            </button>
          )
        })}
        <i />
        {project.engine === 'dsl' && <RuntimeTraceToggle trace={trace} size={18}><span>检视</span></RuntimeTraceToggle>}
        <PlayAnnotation key={rt.src} project={project} frame={rt.frame} src={rt.src} revision={rt.view?.revision}
          disabled={busy || !!watch.running || rt.outdated} placement="stage" />
        <button type="button" className={rt.outdated ? 'attention' : ''} title="重新加载试玩" aria-label="重新加载试玩" disabled={rt.status === 'loading'} onClick={() => void rt.load()}>
          <RotateCw size={18} /><span>重载</span>
        </button>
        <button type="button" className={rt.auto ? 'active' : ''} aria-pressed={rt.auto} title="游戏文件变化后自动重新加载" onClick={rt.toggleAuto}>
          <RefreshCw size={18} /><span>自动</span>
        </button>
        <button type="button" title="全屏试玩" aria-label="全屏试玩" disabled={!rt.view} onClick={() => rt.frame.current?.requestFullscreen?.()}>
          <Maximize2 size={18} /><span>全屏</span>
        </button>
        <i />
        {buildActions(project.engine).map(({ id, label, icon: Icon, hint }) => (
          <button key={id} type="button" className={building === id ? 'active' : ''} disabled={building !== null} title={hint} onClick={() => void runBuild(id)}>
            {building === id ? <LoaderCircle size={18} className="spin" /> : <Icon size={18} />}<span>{label}</span>
          </button>
        ))}
      </nav>

      <main className="st-view">
        <div className={`st-stage size-${rt.size}`} style={rt.ratio ? { '--ratio': rt.ratio } as CSSProperties : undefined}>
          {rt.status === 'ready' && rt.view ? (
            <iframe ref={rt.frame} key={rt.view.nonce} className="st-frame" src={rt.src} title={`试玩 ${project.name}`} onLoad={trace.onLoad}
              sandbox="allow-scripts allow-same-origin allow-pointer-lock" referrerPolicy="no-referrer"
              allow="autoplay; fullscreen; gamepad; cross-origin-isolated" allowFullScreen />
          ) : rt.status === 'loading' ? (
            <div className="st-stage-empty" role="status"><LoaderCircle size={22} className="spin" /><strong>正在准备试玩…</strong></div>
          ) : rt.status === 'missing' ? (
            <div className="st-stage-empty">
              <Gamepad2 size={28} />
              <strong>{project.engine === 'wechat' ? '微信扫码预览' : project.engine === 'unreal' ? 'Windows 本机试玩' : '还没有可试玩的页面'}</strong>
              <p>{project.engine === 'wechat' ? '在右侧「检查」中选择「编译预览二维码」并导出，扫码后登记实测结果。' : project.engine === 'unreal' ? UNREAL_PLAY_HINT : isLocalToolchain(project.engine) ? '此项目在对应开发工具、模拟器或真机中运行。左侧可检测环境、运行和下载产物。' : project.engine === 'web' ? '让专家把游戏做出来后，这里会自动出现试玩画面。' : '引擎项目可点左侧「导出」生成 Web 版本，导出后即可在这里试玩。'}</p>
              <div>
                <button type="button" className="st-chip active" onClick={() => void rt.load()}><RotateCw size={13} />重新检查</button>
                {project.engine !== 'web' && project.engine !== 'unreal' && !isLocalToolchain(project.engine) && (
                  <button type="button" className="st-primary" disabled={building !== null} onClick={() => void runBuild('export')}>
                    {building === 'export' ? <LoaderCircle size={14} className="spin" /> : <Gamepad2 size={14} />}导出 Web 试玩
                  </button>
                )}
                <button type="button" className="st-chip" onClick={context.openProject}>{project.engine === 'unreal' ? '前往本机试玩' : '打开项目工程'}</button>
              </div>
            </div>
          ) : (
            <div className="st-stage-empty">
              <AlertTriangle size={26} />
              <strong>预览加载失败</strong>
              <p>{rt.error}</p>
              <button type="button" className="st-chip active" onClick={() => void rt.load()}><RotateCw size={13} />重试</button>
            </div>
          )}

          <div className="st-float st-float-left">
            {rt.chip && (
              <span className={`st-status st-status-${rt.chip.cls}`}>
                <i />{rt.chip.text}
              </span>
            )}
            <span className="st-badge">{PREVIEW_SIZES[rt.size].label}</span>
            {rt.issues.length > 0 && (
              <button type="button" className="st-chip bad" onClick={() => setTab('check')}>
                <AlertTriangle size={13} />{rt.issues.length >= MAX_ISSUES ? `${MAX_ISSUES}+` : rt.issues.length} 个运行错误
              </button>
            )}
          </div>

          <div className="st-float st-float-right">
            {rt.view && (
              <a className="st-chip" href={rt.view.src} target="_blank" rel="noreferrer" title="在新窗口中打开试玩">
                <ExternalLink size={13} />新窗口
              </a>
            )}
            <button type="button" className="st-chip" onClick={context.openProject} title="打开项目的工程与专家团页面">
              打开项目
            </button>
          </div>

          {gameNodes.length > 0 && (
            <div className="st-dock" role="toolbar" aria-label="快捷节点">
              <button type="button" className={!selected ? 'active' : ''} onClick={() => context.pick(null)}>概览</button>
              {gameNodes.slice(0, 8).map(n => {
                const Icon = NODE_ICONS[n.type]
                const dirty = context.dirtyOf[n.id] ?? (!n.synced ? 1 : 0)
                return (
                  <button key={n.id} type="button" className={selected?.id === n.id ? 'active' : ''} onClick={() => { context.pick(n.id); setTab('props') }}>
                    <Icon size={14} /><span>{n.name}</span>{dirty > 0 && <i className="st-dot" />}
                  </button>
                )
              })}
            </div>
          )}
        </div>
      </main>

      <aside className="st-inspector" aria-label="检查器">
        <div className="st-tabs" role="tablist">
          {([
            ['props', '属性', SlidersHorizontal, null],
            ['nodes', '节点', Layers, gameNodes.length],
            ['check', '检查', AlertCircle, checkBadge || null],
          ] as const).map(([id, label, Icon, count]) => (
            <button key={id} type="button" role="tab" aria-selected={tab === id} className={tab === id ? 'active' : ''} onClick={() => setTab(id)}>
              <Icon size={14} />{label}{count ? <b className={id === 'check' && hasErrors ? 'bad' : ''}>{count}</b> : null}
            </button>
          ))}
        </div>
        <RuntimeTraceDetails trace={trace} nodes={nodes} onLocateNode={context.locate} onOpenSource={context.openSource} />
        {context.notice && (
          <div className="st-notice" role="status">
            <span>{context.notice}</span>
            <button type="button" aria-label="关闭提示" onClick={context.dismissNotice}><X size={13} /></button>
          </div>
        )}
        {tuningError && <p className="st-notice" role="alert">撤销玩法参数失败：{tuningError}</p>}
        <div className="st-panel">
          {tab === 'props' ? (
            <StageProperties context={context} />
          ) : tab === 'nodes' ? (
            <StageNodes context={context} onSelect={id => { context.pick(id); setTab('props') }} />
          ) : (
            <StageChecks
              context={context}
              issues={rt.issues}
              clearIssues={() => rt.setIssues([])}
              building={building}
              buildResult={buildResult}
              buildError={buildError}
              onBuild={runBuild}
              onSelectNode={id => { context.pick(id); setTab('props') }}
            />
          )}
        </div>
        <p className="st-foot">
          {selected ? `正在编辑「${selected.name}」` : '点选底部或「节点」中的条目即可边玩边调数值'} · 带 <Link2 size={11} /> 的数值可一键直写源码
        </p>
      </aside>
    </div>
  )
}

function StageProperties({ context }: { context: PreviewContext }) {
  const { project, nodes, selected, pending, pendingTotal, dirtyOf, busy } = context
  const directCount = directChanges(pending).length
  if (!selected) {
    const gameNode = nodes.find(n => n.type === 'game')
    const boundItems = nodes.flatMap(n => hasItems(n) ? n.data.items.filter(i => i.binding).map(item => ({ node: n, item })) : [])
    return (
      <div className="st-stack">
        <section className="st-card st-hero">
          <span className="st-hero-icon"><Gamepad2 size={20} /></span>
          <div>
            <strong>{project.name}</strong>
            <small>{engineShort(project.engine)} · {summarizeCanvas(nodes, pendingTotal)}</small>
          </div>
        </section>
        {gameNode && gameNode.type === 'game' && (gameNode.data.summary || gameNode.data.goal) && (
          <section className="st-card">
            <h3>核心玩法</h3>
            {gameNode.data.summary && <p className="st-text">{gameNode.data.summary}</p>}
            {gameNode.data.goal && <p className="st-text faint">胜负：{gameNode.data.goal}</p>}
          </section>
        )}
        {boundItems.length > 0 && (
          <section className="st-card">
            <h3>可直写数值 ({boundItems.length})</h3>
            <ul className="st-quick-items">
              {boundItems.slice(0, 10).map(({ node, item }) => (
                <li key={`${node.id}.${item.id}`} onClick={() => context.pick(node.id)}>
                  <span>{item.label}<small>{node.name}</small></span>
                  <b>{typeof item.value === 'boolean' ? (item.value ? '开启' : '关闭') : `${item.value}${item.unit ? ' ' + item.unit : ''}`}</b>
                </li>
              ))}
            </ul>
            {directCount > 0 && (
              <button type="button" className="st-primary full" disabled={busy} onClick={context.quickApply}>
                {busy ? <LoaderCircle size={14} className="spin" /> : <Link2 size={14} />}立即写入 {directCount} 项改动并刷新试玩
              </button>
            )}
          </section>
        )}
        <p className="st-empty-hint"><MousePointer2 size={14} />在底部快捷栏或「节点」页签中点选数值表、角色、关卡或规则，即可在这里边试玩边调整。</p>
        {!nodes.length && (
          <button type="button" className="st-secondary full" disabled={busy} onClick={context.extract}>
            从游戏源码读取节点
          </button>
        )}
      </div>
    )
  }

  const Icon = NODE_ICONS[selected.type]
  const dirty = dirtyOf[selected.id] ?? (!selected.synced ? 1 : 0)
  return (
    <div className="st-stack">
      <section className="st-card st-hero">
        <span className={`st-hero-icon st-type-${selected.type}`}><Icon size={18} /></span>
        <div>
          <input key={selected.id + selected.name} className="st-name" aria-label="节点名称" defaultValue={selected.name} maxLength={40}
            onBlur={e => { const name = e.target.value.trim(); if (name && name !== selected.name) context.rename(selected.id, name); else e.target.value = selected.name }}
            onKeyDown={e => { if (e.key === 'Enter') e.currentTarget.blur(); if (e.key === 'Escape') { e.currentTarget.value = selected.name; e.currentTarget.blur() } }} />
          <small>{NODE_SPECS[selected.type].label}{!selected.synced ? ' · 新增节点' : dirty ? ` · ${dirty} 处待同步` : ' · 已同步'}</small>
        </div>
        <button type="button" className="st-icon" title="在画布中定位" aria-label="在画布中定位" onClick={() => context.locate(selected.id)}>
          <LocateFixed size={15} />
        </button>
      </section>
      <section className="st-card st-fields cv-node-body">
        <NodeFields node={selected} nodes={context.nodes} set={(patch, key) => context.update(selected.id, patch, key)} />
      </section>
      {directCount > 0 && (
        <button type="button" className="st-primary full" disabled={busy} onClick={context.quickApply}>
          {busy ? <LoaderCircle size={14} className="spin" /> : <Link2 size={14} />}直写 {directCount} 项数值到游戏
        </button>
      )}
    </div>
  )
}

function StageNodes({ context, onSelect }: { context: PreviewContext; onSelect: (id: string) => void }) {
  const { nodes, selected, dirtyOf, busy } = context
  if (!nodes.length) {
    return (
      <div className="st-stack">
        <p className="st-empty-hint">画布上还没有节点。可以从游戏源码自动提取数值表、角色与规则。</p>
        <button type="button" className="st-primary full" disabled={busy} onClick={context.extract}>从游戏读取节点</button>
      </div>
    )
  }
  return (
    <ul className="st-parts" role="listbox" aria-label="画布节点">
      {nodes.map(node => {
        const Icon = NODE_ICONS[node.type]
        const active = selected?.id === node.id
        const dirty = dirtyOf[node.id] ?? 0
        const summary = nodeSummary(node).replace(/^\[[^\]]+\] [^：]+：/, '') || NODE_SPECS[node.type].desc
        return (
          <li key={node.id} role="option" aria-selected={active} className={active ? 'active' : ''}
            onClick={() => onSelect(node.id)}>
            <span className={`st-part-icon st-type-${node.type}`}><Icon size={14} /></span>
            <span className="st-part-name">
              <strong>{node.name}</strong>
              <small>{NODE_SPECS[node.type].label} · {summary}</small>
            </span>
            {node.type !== 'note' && !node.synced && <em className="st-tag">新增</em>}
            {dirty > 0 && <em className="st-tag warn">{dirty} 改</em>}
            <button type="button" className="st-icon" title="在画布中定位" aria-label={`在画布中定位 ${node.name}`}
              onClick={e => { e.stopPropagation(); context.locate(node.id) }}>
              <LocateFixed size={13} />
            </button>
          </li>
        )
      })}
    </ul>
  )
}

const fmtVal = (v: unknown, unit?: string) => typeof v === 'boolean' ? (v ? '开启' : '关闭') : `${String(v)}${unit ? ' ' + unit : ''}`

function StageDiffLine({ d }: { d: Diff }) {
  if (d.kind === 'value') return <li><span>{d.item.label}</span><del>{fmtVal(d.from, d.item.unit)}</del><ins>{fmtVal(d.item.value, d.item.unit)}</ins>{d.item.binding && <em>直写</em>}</li>
  if (d.kind === 'item-added') return <li><span>新增 {d.item.label}</span><ins>{fmtVal(d.item.value, d.item.unit)}</ins></li>
  if (d.kind === 'item-removed') return <li><span>移除 {d.item.label}</span></li>
  return <li><span>{d.label}</span><del>{d.from || '（空）'}</del><ins>{d.to || '（空）'}</ins></li>
}

function StageChecks({
  context, issues, clearIssues, building, buildResult, buildError, onBuild, onSelectNode,
}: {
  context: PreviewContext
  issues: PreviewIssue[]
  clearIssues: () => void
  building: BuildAction | null
  buildResult: BuildResult | null
  buildError: string | null
  onBuild: (action: BuildAction, target?: string) => void
  onSelectNode: (id: string) => void
}) {
  const { project, pending, pendingTotal, busy } = context
  const awaitingDevice = buildResult?.error_code === 'DEVICE_REVIEW_REQUIRED'
  const targets = exportTargets(project.engine)
  const actions = [...(isLocalToolchain(project.engine) ? [
    { id: 'detect' as const, label: '检测环境', icon: RefreshCw, hint: '检测工具和设备' },
    { id: 'open' as const, label: '打开开发工具', icon: ExternalLink, hint: '打开本机开发环境' },
  ] : []), ...buildActions(project.engine)]
  const [exportTarget, setExportTarget] = useState(targets[0]?.[0] ?? 'web')
  const directCount = directChanges(pending).length

  return (
    <div className="st-stack">
      <section className="st-card">
        <h3>工程校验与导出</h3>
        <div className="st-build-actions">
          {targets.length > 0 && <select aria-label="导出平台" value={exportTarget} disabled={building !== null} onChange={event => setExportTarget(event.target.value)}>
            {targets.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
          </select>}
          {actions.map(({ id, label, icon: Icon, hint }) => (
            <button key={id} type="button" className="st-secondary" disabled={building !== null} title={id === 'export' && targets.length ? `导出 ${exportTarget}` : hint} onClick={() => onBuild(id, id === 'export' && targets.length ? exportTarget : undefined)}>
              {building === id ? <LoaderCircle size={14} className="spin" /> : <Icon size={14} />}{building === id ? `${label}中…` : label}
            </button>
          ))}
        </div>
        {(buildResult || buildError) && (
          <div className={`st-build-result ${awaitingDevice ? 'pending' : buildResult?.ok ? 'ok' : 'bad'}`}>
            <div className="st-build-head">
              {awaitingDevice ? <Clock size={14} /> : buildResult?.ok ? <Check size={14} /> : <AlertCircle size={14} />}
              <strong>{awaitingDevice ? '等待真机验收' : buildResult ? `${actions.find(a => a.id === buildResult.action)?.label ?? buildResult.action}${buildResult.ok ? '通过' : '未通过'}` : '请求失败'}</strong>
              {!awaitingDevice && buildResult?.details?.verification && <span>{verificationLabel(buildResult.details.verification)}</span>}
              {buildResult?.target && <span>{buildResult.target === 'all' ? 'Web + Windows' : buildResult.target}</span>}
            </div>
            {buildError && <p>{buildError}</p>}
            {buildResult && buildResult.artifacts.length > 0 && (
              <ul className="st-artifacts">
                {buildResult.artifacts.map(a => (
                  <li key={a}>
                    <span>{a}</span>
                    <ResourceLink download href={`/api/projects/${encodeURIComponent(project.id)}/artifact?path=${encodeURIComponent(a)}`}>下载</ResourceLink>
                  </li>
                ))}
              </ul>
            )}
            <BuildDiagnostics diagnostics={buildResult?.diagnostics} assetImport={buildResult?.details?.asset_import} />
            {buildResult?.log && <pre className="st-log">{buildResult.log}</pre>}
          </div>
        )}
      </section>

      {project.engine === 'wechat' && <WechatDeviceReview key={project.id} pid={project.id}
        refresh={context.watch.productionVersion + context.watch.version} result={buildResult} />}
      {issues.length > 0 ? (
        <section className="st-card">
          <div className="st-card-head">
            <h3>运行错误 ({issues.length >= MAX_ISSUES ? `${MAX_ISSUES}+` : issues.length})</h3>
            <button type="button" className="st-link" onClick={clearIssues}>清除</button>
          </div>
          <ul className="st-checks">
            {issues.map(issue => (
              <li key={`${issue.message}|${issue.source}|${issue.line}`} className="bad">
                <AlertCircle size={14} />
                <div>
                  <p>{issue.message}</p>
                  {issue.source && <small>{issue.source}{issue.line ? `:${issue.line}` : ''}{issue.count > 1 ? ` · ${issue.count} 次` : ''}</small>}
                </div>
              </li>
            ))}
          </ul>
          <button type="button" className="st-primary full" disabled={busy} onClick={() => context.fix(fixRequest(issues))}>
            {busy ? <LoaderCircle size={14} className="spin" /> : <Wrench size={14} />}让专家修复运行错误
          </button>
        </section>
      ) : (
        <div className="st-ok">
          <span><Check size={18} /></span>
          <strong>试玩无运行错误</strong>
          <small>控制台捕获到的运行时异常会实时列在这里</small>
        </div>
      )}

      <section className="st-card">
        <div className="st-card-head">
          <h3>待同步改动 ({pendingTotal})</h3>
          {directCount > 0 && (
            <button type="button" className="st-link" disabled={busy} onClick={context.quickApply}>
              直写 {directCount} 项
            </button>
          )}
        </div>
        {pending.length > 0 ? (
          <>
            <ul className="st-pending">
              {pending.map(p => {
                if (p.kind === 'removed') return <li key={'r' + p.removed.name}><strong>删除 {p.removed.name}</strong></li>
                const Icon = NODE_ICONS[p.node.type]
                return (
                  <li key={p.node.id}>
                    <button type="button" className="st-pending-node" onClick={() => onSelectNode(p.node.id)}>
                      <Icon size={13} /><strong>{p.node.name}</strong>{p.kind === 'added' && <em>新增</em>}
                    </button>
                    {p.kind === 'node' && <ul className="st-diff">{p.diffs.map((d, i) => <StageDiffLine key={i} d={d} />)}</ul>}
                  </li>
                )
              })}
            </ul>
            <button type="button" className="st-primary full" disabled={busy} onClick={context.sync}>
              <Send size={14} />同步全部改动到游戏
            </button>
          </>
        ) : (
          <p className="st-empty-hint"><Check size={14} />画布与游戏一致，没有待同步的修改。</p>
        )}
      </section>
    </div>
  )
}
