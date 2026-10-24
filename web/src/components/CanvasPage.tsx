import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { CSSProperties, DragEvent as ReactDragEvent, KeyboardEvent as ReactKeyboardEvent, MouseEvent as ReactMouseEvent, PointerEvent as ReactPointerEvent } from 'react'
import {
  AlertCircle, Check, ChevronsDownUp, ChevronsUpDown, CircleHelp, ClipboardPaste, Copy, CopyPlus, Download, FolderOpen, GitBranchPlus, Hand,
  Link2, LoaderCircle, Map as MapIcon, Maximize, Minus, MonitorPlay, MousePointer2, Network, Plus, Redo2, RefreshCw, Scan, Send, Sparkles,
  SquareDashedMousePointer, StickyNote, Trash2, Undo2, Wand2, Workflow, X,
} from 'lucide-react'
import { api, errMsg } from '../api'
import {
  BUTTON_STEP, NODE_SPECS, SIDE_DEFAULT, SIDE_WIDE, SNAP_PX, WHEEL_STEP, alignRects, applyProposal, clampSide, connectionError, createNode,
  diffData, directChanges, edgePath, emptyDoc, estimateHeight, fitBounds, gridStep, hasItems, inputAnchor, insertOnEdge, intersects,
  layoutDrafts, markAllSynced, markSynced, newId, nodeSummary, normalizeRect, organize, outputAnchor, pendingChanges, pendingCount,
  rememberRemoved, screenToWorld, snapMove, starterGraph, syncPrompt, unionRects, zoomAt,
} from '../canvas'
import type { AlignMode, Diff, Guide, Pending, Rect } from '../canvas'
import { RUN_STATUS_LABEL } from '../feed'
import type {
  CanvasCompile, CanvasDoc, CanvasEdge, CanvasModelPolicy, CanvasNode, CanvasNodeData, CanvasNodeType, CanvasProposal, CanvasViewport,
  GameQuality, Project, RunMode, Skill, TeamProfile, WorkflowMode,
} from '../types'
import { engineShort, engineerFor, useToast, type Tab } from '../ui'
import Modal from './Modal'
import { AlignGrid, FloatingMenu, MenuItems, Minimap, ZoomMenu } from './CanvasMenus'
import type { MenuEntry } from './CanvasMenus'
import { NODE_GROUPS, NODE_ICONS, NodeCard } from './CanvasNodes'
import { PreviewFullView, PreviewPane, useGameWatch } from './CanvasPreview'
import type { PreviewContext } from './CanvasPreview'
import './canvas.css'

const PROJECT_KEY = 'ruojing.canvasProject'
const SIDE_KEY = 'ruojing.canvasSideWidth'
const MINIMAP_KEY = 'ruojing.canvasMinimap'
const MIME = 'application/x-ruojing-node'

type Props = {
  projects: Project[]
  loaded: boolean
  initialPid: string | null
  onOpenProject: (pid: string, tab?: Tab) => void
  onCreate: () => void
}

/** 菜单「画布」：选一个游戏，把它当作节点工作流来改规则与数值。 */
export default function CanvasPage({ projects, loaded, initialPid, onOpenProject, onCreate }: Props) {
  const [pid, setPid] = useState<string | null>(() => localStorage.getItem(PROJECT_KEY) || initialPid)
  const project = projects.find(p => p.id === pid) ?? projects.find(p => p.id === initialPid) ?? projects[0] ?? null
  const [state, setState] = useState<{ pid: string; doc: CanvasDoc; revision: string | null } | null>(null)
  const [error, setError] = useState('')
  const [reload, setReload] = useState(0)

  useEffect(() => {
    if (!project) return
    let live = true
    setState(null); setError('')
    localStorage.setItem(PROJECT_KEY, project.id)
    api.canvas(project.id)
      .then(r => { if (live) setState({ pid: project.id, doc: r.doc ?? emptyDoc(), revision: r.revision }) })
      .catch(e => { if (live) setError(errMsg(e)) })
    return () => { live = false }
  }, [project?.id, reload])

  if (!loaded) return <div className="page-loading muted">正在读取项目…</div>
  if (!project) {
    return (
      <section className="page cv-page-empty">
        <Workflow size={30} />
        <h1>规则画布</h1>
        <p>先创建一个游戏项目，再在这里把它拆成规则、数值与角色节点，像搭工作流一样调整玩法。</p>
        <button className="btn primary" onClick={onCreate}><Sparkles size={15} />去创作一个游戏</button>
      </section>
    )
  }
  return (
    <section className="cv-shell">
      <div className="cv-top">
        <Workflow size={18} className="cv-top-icon" />
        <strong className="cv-top-title">规则画布</strong>
        <label className="cv-project">
          <span className="sr-only">选择游戏</span>
          <select value={project.id} onChange={e => setPid(e.target.value)}>
            {projects.map(p => <option key={p.id} value={p.id}>{p.name} · {engineShort(p.engine)}</option>)}
          </select>
        </label>
        <button className="cv-top-button" title="在项目中打开" onClick={() => onOpenProject(project.id, 'play')}><FolderOpen size={14} />打开项目</button>
        <div className="cv-top-spacer" />
      </div>
      {error ? (
        <div className="cv-banner"><AlertCircle size={14} /><span>读取画布失败：{error}</span><button onClick={() => setReload(n => n + 1)}>重试</button></div>
      ) : state && state.pid === project.id ? (
        <CanvasEditor key={project.id + ':' + reload} project={project} initial={state.doc} revision={state.revision}
          onReload={() => setReload(n => n + 1)} onOpenProject={onOpenProject} />
      ) : (
        <div className="cv-loading"><LoaderCircle size={16} className="spin" />正在打开画布…</div>
      )}
    </section>
  )
}

type Doc = Pick<CanvasDoc, 'nodes' | 'edges' | 'removed'>
type Drag =
  | { kind: 'pan'; x: number; y: number; start: CanvasViewport }
  | { kind: 'nodes'; x: number; y: number; origin: Record<string, { x: number; y: number }>; box: Rect; others: Rect[]; before: Doc; moved: boolean }
  | { kind: 'connect'; from: string }
  | { kind: 'marquee'; x: number; y: number; additive: Set<string> }
type Menu = { sx: number; sy: number; wx: number; wy: number; from?: string }
/** 右键菜单：空白处、节点（作用于当前选区）或连线。 */
type ContextMenu = { sx: number; sy: number; wx: number; wy: number; kind: 'pane' | 'node' | 'edge'; id?: string }
type SaveState = 'saved' | 'pending' | 'saving' | 'error' | 'conflict'

const editable = (target: EventTarget | null) => target instanceof HTMLElement && (target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName))
const QUICK = ['平衡数值，让难度曲线更平滑', '提高挑战性，但保持公平', '降低上手门槛，前 30 秒更友好', '让节奏更爽快、反馈更强', '检查规则漏洞并补全']

type EditorProps = {
  project: Project
  initial: CanvasDoc
  revision: string | null
  onReload: () => void
  onOpenProject: (pid: string, tab?: Tab) => void
}

/** 画布同步时一并传给运行接口的执行设置。 */
type RunOptions = {
  mode: RunMode
  teamId?: string
  skillIds?: string[]
  quality?: GameQuality
  workflow?: WorkflowMode
  workflowSteps?: string[]
  knowledgeEnabled?: boolean
  reviewPlan?: boolean
}
type SyncOptions = RunOptions & { extra: string }

function CanvasEditor({ project, initial, revision, onReload, onOpenProject }: EditorProps) {
  const toast = useToast()
  const [doc, setDocState] = useState<Doc>({ nodes: initial.nodes, edges: initial.edges, removed: initial.removed })
  const [viewport, setViewport] = useState<CanvasViewport>(initial.viewport?.zoom ? initial.viewport : { x: 0, y: 0, zoom: 1 })
  const [selection, setSelection] = useState<Set<string>>(new Set())
  const [selectedEdge, setSelectedEdge] = useState<string | null>(null)
  const [tool, setTool] = useState<'select' | 'pan'>('pan')
  const [menu, setMenu] = useState<Menu | null>(null)
  const [ctx, setCtx] = useState<ContextMenu | null>(null)
  const [zoomOpen, setZoomOpen] = useState(false)
  const [minimap, setMinimap] = useState(() => localStorage.getItem(MINIMAP_KEY) !== 'off')
  const [guides, setGuides] = useState<Guide[]>([])
  const [stageSize, setStageSize] = useState({ w: 0, h: 0 })
  const [pendingLink, setPendingLink] = useState<{ from: string; x: number; y: number } | null>(null)
  const [marquee, setMarquee] = useState<Rect | null>(null)
  const [sizes, setSizes] = useState<Record<string, number>>({})
  const [spaceDown, setSpaceDown] = useState(false)
  const [help, setHelp] = useState(false)
  const [panel, setPanel] = useState<'ai' | 'sync' | 'preview'>('ai')
  const [stageOpen, setStageOpen] = useState(false)
  // 只按上下限恢复；窗口变窄时由 CSS 临时让位，不改写用户选的宽度。
  const [sideW, setSideW] = useState(() => clampSide(Number(localStorage.getItem(SIDE_KEY)) || SIDE_DEFAULT, Infinity))
  const [resizing, setResizing] = useState(false)
  const [save, setSave] = useState<SaveState>('saved')
  const [busy, setBusy] = useState<'' | 'extract' | 'assist' | 'run' | 'sync'>('')
  const [confirmExtract, setConfirmExtract] = useState(false)
  const [syncing, setSyncing] = useState(false)
  const [instruction, setInstruction] = useState('')
  const [modelPolicy, setModelPolicy] = useState<CanvasModelPolicy>('balanced')
  const [proposal, setProposal] = useState<(CanvasProposal & { base: Record<string, CanvasNode> }) | null>(null)
  const [notice, setNotice] = useState<{ text: string; run?: boolean; extract?: boolean; retry?: string[] } | null>(null)
  const [nodeRun, setNodeRun] = useState<Record<string, string>>({})
  const [, setTick] = useState(0)
  const stage = useRef<HTMLDivElement>(null)
  const side = useRef<HTMLElement>(null)
  const docRef = useRef(doc), viewRef = useRef(viewport), selRef = useRef(selection)
  docRef.current = doc; viewRef.current = viewport; selRef.current = selection
  const history = useRef<{ past: { doc: Doc; key?: string; at: number }[]; future: Doc[] }>({ past: [], future: [] })
  const clipboard = useRef<Doc | null>(null)
  const drag = useRef<Drag | null>(null)
  const pointer = useRef({ x: 0, y: 0 })
  const observers = useRef(new Map<string, ResizeObserver>())

  // --- 自动保存：串行写入，携带上次版本防止两个窗口互相覆盖 ------------------------------------
  const revisionRef = useRef(revision)
  const first = useRef(true)
  const saving = useRef<Promise<void>>(Promise.resolve())
  const conflict = useRef(false)
  useEffect(() => {
    if (first.current) { first.current = false; return }
    if (conflict.current) return
    setSave('pending')
    const timer = window.setTimeout(() => {
      const payload: CanvasDoc = { version: 1, ...docRef.current, viewport: viewRef.current }
      saving.current = saving.current.then(async () => {
        if (conflict.current) return
        setSave('saving')
        try {
          revisionRef.current = (await api.saveCanvas(project.id, payload, revisionRef.current)).revision
          setSave('saved')
        } catch (e) {
          if ((e as { status?: number }).status === 409) { conflict.current = true; setSave('conflict') }
          else setSave('error')
        }
      })
    }, 700)
    return () => window.clearTimeout(timer)
  }, [doc, viewport, project.id])

  // --- 文档与撤销 ---------------------------------------------------------------------------------
  function remember(before: Doc, key?: string) {
    const h = history.current
    const last = h.past.at(-1)
    // 连续输入同一字段合并为一步撤销。
    if (key && last?.key === key && Date.now() - last.at < 1200) { last.at = Date.now(); return }
    h.past.push({ doc: before, key, at: Date.now() })
    if (h.past.length > 120) h.past.shift()
    h.future = []
    setTick(t => t + 1)
  }
  function setDoc(next: Doc) { docRef.current = next; setDocState(next) }
  function mutate(fn: (d: Doc) => Doc, key?: string) {
    const before = docRef.current
    const next = fn(before)
    if (next === before) return
    remember(before, key)
    setDoc(next)
  }
  function undo() {
    const h = history.current, last = h.past.pop()
    if (!last) return
    h.future.push(docRef.current); setDoc(last.doc); setTick(t => t + 1)
  }
  function redo() {
    const h = history.current, next = h.future.pop()
    if (!next) return
    h.past.push({ doc: docRef.current, at: 0 }); setDoc(next); setTick(t => t + 1)
  }
  const updateNode = useCallback((id: string, patch: Partial<CanvasNodeData[CanvasNodeType]>, key?: string) =>
    mutate(d => ({ ...d, nodes: d.nodes.map(n => n.id === id ? { ...n, data: { ...n.data, ...patch } } as CanvasNode : n) }), key ? `${id}:${key}` : undefined), [])
  function removeNodes(ids: Set<string>) {
    if (!ids.size) return
    mutate(d => ({ nodes: d.nodes.filter(n => !ids.has(n.id)), edges: d.edges.filter(e => !ids.has(e.from) && !ids.has(e.to)),
      removed: rememberRemoved({ version: 1, ...d }, ids) }))
    setSelection(new Set())
  }
  function removeSelection() {
    if (selectedEdge) { mutate(d => ({ ...d, edges: d.edges.filter(e => e.id !== selectedEdge) })); setSelectedEdge(null); return }
    removeNodes(selRef.current)
  }
  function paste(source: Doc, at?: { x: number; y: number }) {
    if (!source.nodes.length) return
    const bounds = unionRects(source.nodes.map(rectOf))!
    const dx = at ? at.x - bounds.x : 40, dy = at ? at.y - bounds.y : 40
    const ids = new Map(source.nodes.map(n => [n.id, newId()]))
    // 副本是新节点：不带同步状态，也不占用原数值的源码位置。
    const nodes = source.nodes.map(n => {
      const copy = { ...structuredClone(n), id: ids.get(n.id)!, x: Math.round(n.x + dx), y: Math.round(n.y + dy), synced: null } as CanvasNode
      if (hasItems(copy)) copy.data.items = copy.data.items.map(i => ({ ...i, binding: null }))
      return copy
    })
    const edges = source.edges.filter(e => ids.has(e.from) && ids.has(e.to)).map(e => ({ id: newId('e'), from: ids.get(e.from)!, to: ids.get(e.to)! }))
    mutate(d => ({ ...d, nodes: [...d.nodes, ...nodes], edges: [...d.edges, ...edges] }))
    setSelection(new Set(nodes.map(n => n.id)))
  }
  const copySelection = (): Doc => {
    const ids = selRef.current, d = docRef.current
    return { nodes: d.nodes.filter(n => ids.has(n.id)), edges: d.edges.filter(e => ids.has(e.from) && ids.has(e.to)), removed: [] }
  }

  // --- 几何 ---------------------------------------------------------------------------------------
  const rectOf = (n: CanvasNode): Rect => ({ x: n.x, y: n.y, w: NODE_SPECS[n.type].width, h: sizes[n.id] || estimateHeight(n) })
  const stageRect = () => stage.current!.getBoundingClientRect()
  const local = (e: { clientX: number; clientY: number }) => { const r = stageRect(); return { x: e.clientX - r.left, y: e.clientY - r.top } }
  const measure = useCallback((id: string) => (el: HTMLElement | null) => {
    observers.current.get(id)?.disconnect()
    observers.current.delete(id)
    if (!el) return
    const observer = new ResizeObserver(() => setSizes(s => s[id] === el.offsetHeight ? s : { ...s, [id]: el.offsetHeight }))
    observer.observe(el)
    observers.current.set(id, observer)
  }, [])
  function fit(ids?: Set<string>, nodes = docRef.current.nodes) {
    if (!stage.current) return
    const r = stageRect()
    const chosen = nodes.filter(n => !ids?.size || ids.has(n.id))
    setViewport(fitBounds(unionRects(chosen.map(rectOf)), { x: 60, y: 50, w: r.width - 120, h: r.height - 110 }))
  }
  function zoomBy(factor: number) {
    const r = stageRect()
    setViewport(v => zoomAt(v, v.zoom * factor, r.width / 2, r.height / 2))
  }
  function zoomTo(zoom: number) {
    const r = stageRect()
    setViewport(v => zoomAt(v, zoom, r.width / 2, r.height / 2))
  }

  // --- 整理与对齐 -----------------------------------------------------------------------------------
  function moveTo(pos: Record<string, { x: number; y: number }>, key?: string) {
    mutate(d => {
      let changed = false
      const nodes = d.nodes.map(n => {
        const p = pos[n.id]
        if (!p || (p.x === n.x && p.y === n.y)) return n
        changed = true
        return { ...n, x: p.x, y: p.y }
      })
      return changed ? { ...d, nodes } : d
    }, key)
  }
  function organizeAll() {
    const d = docRef.current
    if (d.nodes.length < 2) return
    moveTo(organize(d.nodes, d.edges, rectOf))
    requestAnimationFrame(() => fit())
  }
  function align(mode: AlignMode) {
    const ids = selRef.current
    moveTo(alignRects(docRef.current.nodes.filter(n => ids.has(n.id)).map(n => ({ id: n.id, rect: rectOf(n) })), mode))
  }
  /** 方向键微移；连续按键合并为一步撤销。 */
  function nudge(dx: number, dy: number) {
    const ids = selRef.current
    moveTo(Object.fromEntries(docRef.current.nodes.filter(n => ids.has(n.id)).map(n => [n.id, { x: n.x + dx, y: n.y + dy }])), 'nudge')
  }
  function collapseSelection(collapsed: boolean) {
    const ids = selRef.current
    mutate(d => ({ ...d, nodes: d.nodes.map(n => ids.has(n.id) ? { ...n, collapsed } : n) }))
  }
  function insertRule(edgeId: string) {
    // 下游被右移的节点高度不变，按原 id 量取即可。
    const result = insertOnEdge(docRef.current, edgeId, rectOf)
    if (!result) return
    mutate(d => ({ ...d, nodes: result.nodes, edges: result.edges }))
    setSelection(new Set([result.node.id])); setSelectedEdge(null)
  }
  function addNode(type: CanvasNodeType, wx: number, wy: number, from?: string) {
    const node = createNode(type, wx - NODE_SPECS[type].width / 2, wy - 20)
    mutate(d => {
      const ok = from && !connectionError([...d.nodes, node], d.edges, from, node.id)
      return { ...d, nodes: [...d.nodes, node], edges: ok ? [...d.edges, { id: newId('e'), from: from!, to: node.id }] : d.edges }
    })
    setSelection(new Set([node.id])); setSelectedEdge(null); setMenu(null)
    return node
  }
  function addAtCenter(type: CanvasNodeType) {
    const r = stageRect()
    const c = screenToWorld(viewRef.current, r.width / 2, r.height / 2)
    // 视野中心被占用时向右下错开，避免新节点盖住已有节点。
    const probe = createNode(type, 0, 0)
    const w = NODE_SPECS[type].width, h = estimateHeight(probe)
    const rects = docRef.current.nodes.map(rectOf)
    let x = c.x, y = c.y
    for (let i = 0; i < 40 && rects.some(b => intersects({ x: x - w / 2 - 20, y: y - 40, w: w + 40, h: h + 40 }, b)); i++) {
      x += i % 8 === 7 ? -7 * 60 : 60
      if (i % 8 === 7) y += 120
    }
    return addNode(type, x, y)
  }
  function link(from: string, to: string) {
    const error = connectionError(docRef.current.nodes, docRef.current.edges, from, to)
    if (error) { if (error !== '已经连接') toast(error); return }
    mutate(d => ({ ...d, edges: [...d.edges, { id: newId('e'), from, to }] }))
  }

  // --- 指针交互 -------------------------------------------------------------------------------------
  function onPointerDown(e: ReactPointerEvent<HTMLDivElement>) {
    const target = e.target as HTMLElement
    if (target.closest('.cv-ui') || e.button === 2) return
    setMenu(null)
    pointer.current = local(e)
    const portOut = target.closest<HTMLElement>('[data-port-out]')
    const head = target.closest<HTMLElement>('[data-node-drag]')
    const card = target.closest<HTMLElement>('[data-node]')
    const edge = target.closest<SVGElement>('[data-edge]')
    const start = (next: Drag) => {
      drag.current = next
      window.addEventListener('pointermove', onPointerMove)
      window.addEventListener('pointerup', onPointerUp, { once: true })
    }
    if (e.button === 1 || spaceDown || (!portOut && !card && !edge && tool === 'pan' && !e.shiftKey)) {
      e.preventDefault()
      if (!card && !edge && e.button === 0) { setSelection(new Set()); setSelectedEdge(null) }
      start({ kind: 'pan', x: e.clientX, y: e.clientY, start: viewRef.current })
      return
    }
    if (portOut) {
      e.preventDefault()
      const p = local(e)
      setPendingLink({ from: portOut.dataset.portOut!, ...screenToWorld(viewRef.current, p.x, p.y) })
      start({ kind: 'connect', from: portOut.dataset.portOut! })
      return
    }
    if (edge) { setSelectedEdge(edge.dataset.edge!); setSelection(new Set()); return }
    if (head || card) {
      const id = (head?.dataset.nodeDrag || card!.dataset.node)!
      let ids = selRef.current
      if (e.shiftKey || e.ctrlKey || e.metaKey) {
        ids = new Set(ids)
        if (ids.has(id)) ids.delete(id)
        else ids.add(id)
      } else if (!ids.has(id)) ids = new Set([id])
      setSelection(ids); setSelectedEdge(null)
      if (!head || !ids.has(id) || (target.closest('button, input'))) return
      e.preventDefault()
      const d = docRef.current
      const moving = d.nodes.filter(n => ids.has(n.id))
      start({ kind: 'nodes', x: e.clientX, y: e.clientY, origin: Object.fromEntries(moving.map(n => [n.id, { x: n.x, y: n.y }])),
        box: unionRects(moving.map(rectOf))!, others: d.nodes.filter(n => !ids.has(n.id)).map(rectOf), before: d, moved: false })
      return
    }
    e.preventDefault()
    const additive = e.shiftKey || e.ctrlKey ? new Set(selRef.current) : new Set<string>()
    if (!additive.size) { setSelection(new Set()); setSelectedEdge(null) }
    const p = local(e)
    start({ kind: 'marquee', x: p.x, y: p.y, additive })
  }
  function onPointerMove(e: PointerEvent) {
    const d = drag.current
    if (!d || !stage.current) return
    const p = local(e)
    pointer.current = p
    if (d.kind === 'pan') setViewport({ ...d.start, x: d.start.x + e.clientX - d.x, y: d.start.y + e.clientY - d.y })
    else if (d.kind === 'nodes') {
      if (!d.moved && Math.hypot(e.clientX - d.x, e.clientY - d.y) < 3) return
      d.moved = true
      const zoom = viewRef.current.zoom
      let dx = (e.clientX - d.x) / zoom, dy = (e.clientY - d.y) / zoom
      // 靠近其他节点的边缘或中线时吸附并显示辅助线；按住 Alt 临时关闭。
      if (e.altKey) setGuides([])
      else {
        const snap = snapMove({ ...d.box, x: d.box.x + dx, y: d.box.y + dy }, d.others, SNAP_PX / zoom)
        dx += snap.dx; dy += snap.dy
        setGuides(snap.guides)
      }
      setDoc({ ...docRef.current, nodes: docRef.current.nodes.map(n => d.origin[n.id] ? { ...n, x: Math.round(d.origin[n.id].x + dx), y: Math.round(d.origin[n.id].y + dy) } : n) })
    } else if (d.kind === 'connect') setPendingLink(old => old && { ...old, ...screenToWorld(viewRef.current, p.x, p.y) })
    else if (d.kind === 'marquee') {
      const rect = normalizeRect(d.x, d.y, p.x, p.y)
      setMarquee(rect)
      const v = viewRef.current
      const world = { x: (rect.x - v.x) / v.zoom, y: (rect.y - v.y) / v.zoom, w: rect.w / v.zoom, h: rect.h / v.zoom }
      setSelection(new Set([...d.additive, ...docRef.current.nodes.filter(n => intersects(rectOf(n), world)).map(n => n.id)]))
    }
  }
  function onPointerUp(e: PointerEvent) {
    window.removeEventListener('pointermove', onPointerMove)
    const d = drag.current
    drag.current = null
    if (!d || !stage.current) return
    if (d.kind === 'nodes') { setGuides([]); if (d.moved) remember(d.before) }
    if (d.kind === 'marquee') setMarquee(null)
    if (d.kind !== 'connect') return
    setPendingLink(null)
    const p = local(e)
    const world = screenToWorld(viewRef.current, p.x, p.y)
    const hit = (document.elementFromPoint(e.clientX, e.clientY) as HTMLElement | null)?.closest<HTMLElement>('[data-node]')
    // 松开在卡片上（或附近）即连到该节点；松开在空白处弹出可接收的节点类型。
    const target = hit ? docRef.current.nodes.find(n => n.id === hit.dataset.node)
      : [...docRef.current.nodes].reverse().find(n => intersects({ x: world.x - 16, y: world.y - 16, w: 32, h: 32 }, rectOf(n)))
    if (target) { if (target.id !== d.from) link(d.from, target.id); return }
    setMenu({ sx: p.x, sy: p.y, wx: world.x, wy: world.y, from: d.from })
  }
  function onContextMenu(e: ReactMouseEvent) {
    const target = e.target as HTMLElement
    if (target.closest('input, textarea')) return
    e.preventDefault()
    if (target.closest('.cv-ui')) return
    const p = local(e)
    const w = screenToWorld(viewRef.current, p.x, p.y)
    const card = target.closest<HTMLElement>('[data-node]'), edge = target.closest<SVGElement>('[data-edge]')
    setMenu(null); setZoomOpen(false)
    if (edge) {
      setSelectedEdge(edge.dataset.edge!); setSelection(new Set())
      setCtx({ sx: p.x, sy: p.y, wx: w.x, wy: w.y, kind: 'edge', id: edge.dataset.edge })
    } else if (card) {
      // 右键不在选区内的节点时改为只选它；在选区内则作用于整个选区。
      if (!selRef.current.has(card.dataset.node!)) setSelection(new Set([card.dataset.node!]))
      setSelectedEdge(null)
      setCtx({ sx: p.x, sy: p.y, wx: w.x, wy: w.y, kind: 'node', id: card.dataset.node })
    } else setCtx({ sx: p.x, sy: p.y, wx: w.x, wy: w.y, kind: 'pane' })
  }
  useEffect(() => () => {
    window.removeEventListener('pointermove', onPointerMove)
    observers.current.forEach(o => o.disconnect())
  }, [])

  // 滚轮围绕光标缩放；需非被动监听才能阻止页面滚动。
  useEffect(() => {
    const el = stage.current!
    const wheel = (e: WheelEvent) => {
      const target = e.target as HTMLElement
      if (target.closest('.cv-ui') || (target.tagName === 'TEXTAREA' && target.scrollHeight > target.clientHeight)) return
      e.preventDefault()
      const p = local(e)
      const factor = e.ctrlKey ? Math.exp(-e.deltaY * 0.01) : e.deltaY > 0 ? 1 / WHEEL_STEP : WHEEL_STEP
      setViewport(v => zoomAt(v, v.zoom * factor, p.x, p.y))
    }
    // 焦点移到视野外节点里的输入框时，浏览器会滚动这个 overflow:hidden 的容器，
    // 让工具栏与点阵错位；改为等量平移画布，容器始终保持在原点。
    const scroll = () => {
      const dx = el.scrollLeft, dy = el.scrollTop
      if (!dx && !dy) return
      el.scrollLeft = 0; el.scrollTop = 0
      setViewport(v => ({ ...v, x: v.x - dx, y: v.y - dy }))
    }
    el.addEventListener('wheel', wheel, { passive: false })
    el.addEventListener('scroll', scroll)
    return () => { el.removeEventListener('wheel', wheel); el.removeEventListener('scroll', scroll) }
  }, [])
  // 画布尺寸：菜单收边与小地图的视野框都要用。
  useEffect(() => {
    const el = stage.current!
    const observer = new ResizeObserver(() => setStageSize({ w: el.clientWidth, h: el.clientHeight }))
    observer.observe(el)
    return () => observer.disconnect()
  }, [])
  useEffect(() => { localStorage.setItem(MINIMAP_KEY, minimap ? 'on' : 'off') }, [minimap])

  // --- 键盘 ---------------------------------------------------------------------------------------
  useEffect(() => {
    const down = (e: KeyboardEvent) => {
      if (editable(e.target) || document.querySelector('.modal-backdrop')) return
      const mod = e.ctrlKey || e.metaKey, k = e.key.toLowerCase()
      // 工程台打开时接管键盘：只保留撤销/重做，Esc 返回画布。
      if (stageOpen) {
        if (mod && k === 'z') { e.preventDefault(); if (e.shiftKey) redo(); else undo() }
        else if (mod && k === 'y') { e.preventDefault(); redo() }
        else if (k === 'escape') setStageOpen(false)
        return
      }
      if (k === ' ') { e.preventDefault(); setSpaceDown(true); return }
      if (mod && k === 'z') { e.preventDefault(); if (e.shiftKey) redo(); else undo(); return }
      if (mod && k === 'y') { e.preventDefault(); redo(); return }
      if (mod && k === 'a') { e.preventDefault(); setSelection(new Set(docRef.current.nodes.map(n => n.id))); return }
      if (mod && k === 'c') { clipboard.current = copySelection(); return }
      if (mod && k === 'v' && clipboard.current) { e.preventDefault(); paste(clipboard.current, screenToWorld(viewRef.current, pointer.current.x, pointer.current.y)); return }
      if (mod && k === 'd') { e.preventDefault(); paste(copySelection()); return }
      if (mod && k === 'o') { e.preventDefault(); organizeAll(); return }
      if (mod && e.code === 'Digit1') { e.preventDefault(); fit(); return }
      if (mod && (k === '=' || k === '+')) { e.preventDefault(); zoomBy(BUTTON_STEP); return }
      if (mod && k === '-') { e.preventDefault(); zoomBy(1 / BUTTON_STEP); return }
      if (mod) return
      if (e.shiftKey && e.code === 'Digit1') { zoomTo(1); return }
      if (e.shiftKey && e.code === 'Digit5') { zoomTo(0.5); return }
      // 方向键微移选中节点（Shift 加大步长）；焦点在侧栏等画布外的控件时不接管。
      const arrow = ({ arrowleft: [-1, 0], arrowright: [1, 0], arrowup: [0, -1], arrowdown: [0, 1] } as Record<string, number[]>)[k]
      if (arrow && selRef.current.size && (e.target === document.body || (e.target instanceof Element && e.target.closest('.cv-stage')))) {
        e.preventDefault()
        const step = e.shiftKey ? 20 : 4
        nudge(arrow[0] * step, arrow[1] * step)
        return
      }
      if (k === 'delete' || k === 'backspace') { e.preventDefault(); removeSelection() }
      else if (k === 'escape') { setSelection(new Set()); setSelectedEdge(null); setMenu(null); setCtx(null); setZoomOpen(false) }
      else if (k === 'f') fit(selRef.current)
      else if (k === 'v') setTool('select')
      else if (k === 'h') setTool('pan')
    }
    const up = (e: KeyboardEvent) => { if (e.key === ' ') setSpaceDown(false) }
    addEventListener('keydown', down)
    addEventListener('keyup', up)
    return () => { removeEventListener('keydown', down); removeEventListener('keyup', up) }
  })

  // 首次打开：把已有内容放进视野。
  useEffect(() => { if (doc.nodes.length && !initial.viewport?.zoom) requestAnimationFrame(() => fit()) }, [])

  // --- 右侧栏宽度：拖动左边缘调整，至少给画布留 360px ------------------------------------------------
  // 窗口变窄时 CSS 会让侧栏暂时窄于 sideW，交互一律从实际宽度算起。
  const shownSide = () => side.current?.offsetWidth ?? sideW
  const sideRoom = () => stageRect().width + shownSide()
  const resizeSide = (w: number) => setSideW(clampSide(w, sideRoom()))
  useEffect(() => { localStorage.setItem(SIDE_KEY, String(sideW)) }, [sideW])
  function startResize(e: ReactPointerEvent<HTMLDivElement>) {
    if (e.button !== 0) return
    e.preventDefault()
    const handle = e.currentTarget, x0 = e.clientX, w0 = shownSide(), room = sideRoom()
    handle.setPointerCapture(e.pointerId)
    setResizing(true)
    const move = (ev: PointerEvent) => setSideW(clampSide(w0 + x0 - ev.clientX, room))
    const end = () => {
      handle.removeEventListener('pointermove', move)
      handle.removeEventListener('pointerup', end)
      handle.removeEventListener('pointercancel', end)
      setResizing(false)
    }
    handle.addEventListener('pointermove', move)
    handle.addEventListener('pointerup', end)
    handle.addEventListener('pointercancel', end)
  }
  function resizeKey(e: ReactKeyboardEvent) {
    if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') { e.preventDefault(); resizeSide(shownSide() + (e.key === 'ArrowLeft' ? 24 : -24)) }
    else if (e.key === 'Home') { e.preventDefault(); resizeSide(SIDE_DEFAULT) }
  }
  const wide = sideW > (SIDE_DEFAULT + SIDE_WIDE) / 2

  // --- 交给专家：记下画布发起的运行，结束时提示并刷新预览台 -----------------------------------------------
  const started = useRef(new Set<string>())
  const canvasRuns = useRef(new Set<string>())
  const runDone = useRef(new Map<string, Set<string>>())
  const runFailed = useRef(new Map<string, Set<string>>())
  const runSnapshots = useRef(new Map<string, Map<string, string>>())

  /** 画布工作流：交给后端编译出的任务图执行，并记住每个节点在运行开始时的数据，防止回填覆盖运行中的编辑。 */
  async function startCanvasRun(prompt: string, options: RunOptions, nodeIds?: string[]) {
    const ids = nodeIds ?? pending.filter(item => item.kind !== 'removed').map(item => item.node.id)
    const before = new Map(docRef.current.nodes.filter(node => ids.includes(node.id))
      .map(node => [node.id, JSON.stringify(node.data)]))
    const result = await api.runCanvas(project.id, {
      node_ids: ids,
      prompt,
      team_id: options.mode === 'team' ? options.teamId : undefined,
      skill_ids: options.skillIds?.length ? options.skillIds : undefined,
      quality: project.engine === 'web' ? options.quality : undefined,
      knowledge_enabled: options.knowledgeEnabled ?? true,
      review_plan: options.reviewPlan ?? false,
    })
    started.current.add(result.run_id)
    canvasRuns.current.add(result.run_id)
    const mapped = new Set(result.canvas.tasks.flatMap(task => task.node_ids))
    runSnapshots.current.set(result.run_id, new Map([...mapped].filter(id => before.has(id)).map(id => [id, before.get(id)!])))
    setNodeRun(current => {
      const next = { ...current }
      for (const task of result.canvas.tasks) for (const id of task.node_ids) if (!next[id]) next[id] = 'queued'
      return next
    })
    return result
  }

  async function startRun(prompt: string, options: RunOptions) {
    const run = await api.createRun(project.id, {
      prompt,
      mode: options.mode,
      role: options.mode === 'expert' ? engineerFor(project.engine) : undefined,
      team_id: options.mode === 'team' && options.teamId ? options.teamId : undefined,
      skill_ids: options.skillIds?.length ? options.skillIds : undefined,
      quality: project.engine === 'web' ? options.quality : undefined,
      workflow: options.workflow ?? 'auto',
      workflow_steps: options.workflow === 'custom' ? options.workflowSteps : undefined,
      knowledge_enabled: options.knowledgeEnabled ?? true,
      review_plan: options.reviewPlan ?? false,
    })
    started.current.add(run.id)
  }
  const watch = useGameWatch(project.id, (id, status) => {
    const claimed = started.current.delete(id)
    const isCanvas = canvasRuns.current.delete(id)
    if (!claimed && !isCanvas) return
    const done = runDone.current.get(id) ?? new Set<string>()
    const failed = runFailed.current.get(id) ?? new Set<string>()
    runDone.current.delete(id); runFailed.current.delete(id)
    const snapshot = runSnapshots.current.get(id)
    runSnapshots.current.delete(id)
    if (isCanvas && snapshot) {
      setNodeRun(current => {
        const next = { ...current }
        for (const nodeId of snapshot.keys()) if (next[nodeId] === 'queued' || next[nodeId] === 'running') delete next[nodeId]
        return next
      })
    }
    // 只回填运行开始时没有变化的节点，避免把运行中的编辑误标为已同步。
    if (isCanvas && done.size && snapshot) {
      let filled = 0
      mutate(d => ({
        ...d, nodes: d.nodes.map(node => {
          if (!done.has(node.id) || snapshot.get(node.id) !== JSON.stringify(node.data)) return node
          filled += 1
          return { ...node, synced: structuredClone(node.data) } as CanvasNode
        }),
      }))
      if (filled) toast(`已回填 ${filled} 个画布节点的同步状态`)
    }
    const retry = [...failed]
    if (isCanvas && retry.length) {
      setNotice({ text: `画布工作流有 ${retry.length} 个节点没有执行成功，可以单独重跑。`, retry, run: true })
      return
    }
    if (status === 'completed') {
      toast('专家已完成修改，预览台已刷新')
      setNotice({ text: '专家已按要求改好游戏，可以在预览台试玩。若改动了数值，点「从游戏读取」把最新数值同步回画布。', extract: true })
    } else {
      setNotice({ text: `专家运行${RUN_STATUS_LABEL[status] ?? '已结束'}，游戏可能只改了一部分，可在项目中查看原因。`, run: true })
    }
  }, (runId, task) => {
    const ids = task.canvas_node_ids ?? []
    if (!ids.length) return
    // 后端可能在 HTTP 响应到达前就发出第一条 task.status；画布任务自带节点映射，可据此认领。
    if (!canvasRuns.current.has(runId)) {
      canvasRuns.current.add(runId)
      started.current.add(runId)
    }
    if (task.status === 'completed') {
      const set = runDone.current.get(runId) ?? new Set<string>()
      for (const id of ids) set.add(id)
      runDone.current.set(runId, set)
    } else if (['failed', 'incomplete', 'cancelled', 'skipped'].includes(task.status)) {
      const set = runFailed.current.get(runId) ?? new Set<string>()
      for (const id of ids) set.add(id)
      runFailed.current.set(runId, set)
    }
    setNodeRun(current => {
      const next = { ...current }
      for (const id of ids) next[id] = task.status
      return next
    })
  })
  async function retryNodes(ids: string[]) {
    if (!ids.length) return
    setBusy('run'); setNotice(null)
    try {
      await startCanvasRun('重跑规则画布中没有执行成功的节点', { mode: 'team', quality: project.quality }, ids)
      setNotice({ text: '已重新提交失败的画布节点。', run: true })
    } catch (e) {
      setNotice({ text: '重跑失败：' + errMsg(e) })
    } finally {
      setBusy('')
    }
  }
  async function fixFromPreview(prompt: string) {
    setBusy('run'); setNotice(null)
    try {
      await startRun(prompt, { mode: 'expert' })
      setNotice({ text: '已把运行错误交给专家修复，修好后预览台会自动刷新。', run: true })
    } catch (e) {
      setNotice({ text: '启动专家失败：' + errMsg(e) })
    } finally {
      setBusy('')
    }
  }

  // --- 读取游戏 / 模板 -----------------------------------------------------------------------------
  const requestExtract = () => docRef.current.nodes.some(n => n.type !== 'note') ? setConfirmExtract(true) : void extract()
  async function extract() {
    setConfirmExtract(false)
    setBusy('extract')
    try {
      const result = await api.extractCanvas(project.id, modelPolicy)
      const notes = docRef.current.nodes.filter(n => n.type === 'note')
      const right = unionRects(notes.map(rectOf))
      const graph = layoutDrafts(result.nodes, result.edges, right ? { x: right.x + right.w + 140, y: right.y } : { x: 0, y: 0 })
      const nodes = markAllSynced(graph.nodes)
      const keep = new Set(notes.map(n => n.id))
      mutate(d => ({ nodes: [...notes, ...nodes], edges: [...d.edges.filter(e => keep.has(e.from) && keep.has(e.to)), ...graph.edges], removed: [] }))
      setSelection(new Set()); setProposal(null)
      requestAnimationFrame(() => fit(undefined, [...notes, ...nodes]))
      const bound = nodes.reduce((n, node) => n + (hasItems(node) ? node.data.items.filter(i => i.binding).length : 0), 0)
      toast(`已读取 ${nodes.length} 个节点，其中 ${bound} 个数值可直接写回源码`)
      if (result.warning) setNotice({ text: result.warning })
    } catch (e) {
      setNotice({ text: '从游戏读取失败：' + errMsg(e) })
    } finally {
      setBusy('')
    }
  }
  function startFromTemplate() {
    const r = stageRect()
    const c = screenToWorld(viewRef.current, r.width / 2, r.height / 2)
    const graph = starterGraph(c.x, c.y, project.name)
    mutate(d => ({ ...d, nodes: [...d.nodes, ...graph.nodes], edges: [...d.edges, ...graph.edges] }))
    requestAnimationFrame(() => fit(undefined, [...docRef.current.nodes]))
  }

  // --- AI 修改选中节点 ------------------------------------------------------------------------------
  const selectedNodes = doc.nodes.filter(n => selection.has(n.id))
  const aiNodes = selectedNodes.filter(n => n.type !== 'note')
  async function askAI() {
    if (!aiNodes.length || !instruction.trim()) return
    setBusy('assist'); setNotice(null)
    try {
      const ids = new Set(aiNodes.map(n => n.id))
      const context = docRef.current.nodes.filter(n => !ids.has(n.id) && n.type !== 'note').map(nodeSummary).join('\n').slice(0, 6000)
      const result = await api.assistCanvas(project.id, { instruction: instruction.trim(), nodes: aiNodes, context, model_policy: modelPolicy })
      setProposal({ ...result, base: Object.fromEntries(aiNodes.map(n => [n.id, n])) })
    } catch (e) {
      setNotice({ text: errMsg(e) })
    } finally {
      setBusy('')
    }
  }
  function acceptProposal() {
    if (!proposal) return
    const chosen = docRef.current.nodes.filter(n => proposal.base[n.id])
    const box = unionRects(chosen.map(rectOf))
    let added: string[] = []
    mutate(d => {
      const result = applyProposal({ version: 1, ...d }, proposal, box ? { x: box.x + box.w + 80, y: box.y } : { x: 0, y: 0 })
      added = result.added
      return { nodes: result.doc.nodes, edges: result.doc.edges, removed: result.doc.removed }
    })
    setSelection(new Set([...Object.keys(proposal.base), ...added]))
    setProposal(null)
    toast('已采纳 AI 建议，点「同步到游戏」生效')
  }
  async function runDirect(mode: RunMode) {
    if (!aiNodes.length || !instruction.trim()) return
    setBusy('run'); setNotice(null)
    const prompt = [`请按以下要求修改游戏「${project.name}」：${instruction.trim()}`, '', '涉及的规则画布节点：',
      ...aiNodes.map(n => '- ' + nodeSummary(n)), '', '只改与这些节点相关的玩法与数值，其余保持不变，改完自测确保游戏可正常运行。'].join('\n').slice(0, 7900)
    try {
      await startRun(prompt, { mode, quality: project.quality })
      setNotice({ text: '已交给专家修改游戏。完成后会在这里提示，预览台也会自动刷新。', run: true })
    } catch (e) {
      setNotice({ text: '启动专家失败：' + errMsg(e) })
    } finally {
      setBusy('')
    }
  }

  // --- 同步到游戏 ---------------------------------------------------------------------------------
  const pending = useMemo(() => pendingChanges({ version: 1, ...doc }), [doc])
  const pendingTotal = pendingCount(pending)
  const dirtyOf = useMemo(() => Object.fromEntries(pending.flatMap(p => p.kind === 'node' ? [[p.node.id, p.diffs.length]] : [])), [pending])
  /** 把关联源码的数值直接写入游戏，返回写入成功的新锚点与失败原因。 */
  async function writeDirect(): Promise<{ anchors: Record<string, string>; failures: string[] }> {
    const direct = directChanges(pending)
    const anchors: Record<string, string> = {}
    const failures: string[] = []
    if (!direct.length) return { anchors, failures }
    const result = await api.applyCanvas(project.id, direct.map(({ id, file, anchor, kind, value }) => ({ id, file, anchor, kind, value })),
      `画布数值同步（${direct.length} 项）`)
    for (const r of result.results) {
      if (r.ok && r.anchor) anchors[r.id] = r.anchor
      else failures.push(r.error ?? '写入失败')
    }
    return { anchors, failures }
  }
  /** 工程台的「直写」：只写入可直写的数值，其余改动继续留在待同步里。 */
  async function quickApply() {
    setBusy('sync'); setNotice(null)
    try {
      const { anchors, failures } = await writeDirect()
      const written = Object.keys(anchors).length
      if (written) {
        // 与 sync 相同：写入后的锚点不进入撤销栈。
        setDoc(markSynced({ version: 1, ...docRef.current }, anchors, false))
        history.current = { past: [], future: [] }
        setTick(t => t + 1)
        toast(`${written} 个数值已直接写入游戏`)
      }
      if (failures.length) setNotice({ text: `未完成：${[...new Set(failures)].join('；')}` })
    } catch (e) {
      setNotice({ text: '写入失败：' + errMsg(e) })
    } finally {
      setBusy('')
    }
  }
  async function sync(options: SyncOptions) {
    setBusy('sync'); setNotice(null)
    try {
      const { extra, ...runOptions } = options
      const { anchors, failures } = await writeDirect()
      const prompt = syncPrompt(project.name, pending, new Set(Object.keys(anchors)), extra)
      // 只有真正需要专家处理的节点才进入画布工作流；直写成功的数值不再单独排任务。
      const expertIds = pending.flatMap(item => {
        if (item.kind === 'removed') return []
        if (item.kind === 'added') return [item.node.id]
        return item.diffs.some(diff => !(diff.kind === 'value' && Object.hasOwn(anchors, `${item.node.id}.${diff.item.id}`)))
          ? [item.node.id] : []
      })
      const hasRemoved = pending.some(item => item.kind === 'removed')
      let started = false
      let canvasScheduled = false
      if (prompt) {
        try {
          if (runOptions.mode === 'team' && expertIds.length && !hasRemoved) {
            try {
              await startCanvasRun(prompt, runOptions, expertIds)
              canvasScheduled = true
            } catch {
              // 画布里只剩游戏描述等无法编译的节点时，退回原来的专家团同步。
              await startRun(prompt, runOptions)
            }
          } else {
            await startRun(prompt, runOptions)
          }
          started = true
        } catch (e) {
          failures.push('启动专家失败：' + errMsg(e))
        }
      }
      // 同步后的状态不进入撤销栈：撤回会让锚点与源码对不上。
      // 画布工作流要等节点任务真正完成后再回填，不能一启动就把所有节点标成已同步。
      setDoc(markSynced({ version: 1, ...docRef.current }, anchors, (started && !canvasScheduled) || !prompt))
      history.current = { past: [], future: [] }
      setTick(t => t + 1)
      setSyncing(false)
      const written = Object.keys(anchors).length
      const parts = [written && `${written} 个数值已直接写入游戏`, started && '其余改动已交给专家'].filter(Boolean)
      if (parts.length) toast(parts.join('，'))
      // 直写的数值立即生效：切到预览台马上试玩。
      if (written) setPanel('preview')
      if (failures.length || started) {
        const running = started
          ? (runOptions.reviewPlan ? '画布工作流已提交，确认计划后开始执行。' : '专家正在按画布工作流修改游戏，完成后预览台会自动刷新。')
          : ''
        setNotice({ text: [running, failures.length ? `未完成：${[...new Set(failures)].join('；')}` : ''].filter(Boolean).join(' '), run: started })
      }
    } catch (e) {
      setSyncing(false)
      setNotice({ text: '同步失败：' + errMsg(e) })
    } finally {
      setBusy('')
    }
  }

  // --- 视图 -----------------------------------------------------------------------------------------
  const byId = useMemo(() => new Map(doc.nodes.map(n => [n.id, n])), [doc.nodes])
  const targets = useMemo(() => new Set(doc.edges.map(e => e.to)), [doc.edges])
  const sources = useMemo(() => new Set(doc.edges.map(e => e.from)), [doc.edges])
  const minor = gridStep(24, viewport.zoom, 16), major = gridStep(120, viewport.zoom, 80)
  const menuTypes = menu?.from ? (Object.keys(NODE_SPECS) as CanvasNodeType[]).filter(t => NODE_SPECS[t].input) : null
  const canUndo = history.current.past.length > 0, canRedo = history.current.future.length > 0
  const proposed = new Set(proposal?.changes.map(c => c.id) ?? [])

  // --- 试玩工程台：与画布共用文档、撤销栈与运行监听 ---------------------------------------------------
  const openProjectPage = () => onOpenProject(project.id, project.engine === 'web' ? 'team' : 'workspace')
  const stageContext: PreviewContext = {
    project, nodes: doc.nodes, pending, pendingTotal, dirtyOf, watch, busy: !!busy, canUndo, canRedo, undo, redo,
    selected: selection.size === 1 ? byId.get([...selection][0]) ?? null : null,
    notice: notice?.text ?? null,
    dismissNotice: () => setNotice(null),
    pick: id => { setSelection(id ? new Set([id]) : new Set()); setSelectedEdge(null) },
    locate: id => {
      setStageOpen(false)
      setSelection(new Set([id])); setSelectedEdge(null)
      requestAnimationFrame(() => fit(new Set([id])))
    },
    update: updateNode,
    rename: (id, name) => mutate(d => ({ ...d, nodes: d.nodes.map(n => n.id === id ? { ...n, name } : n) })),
    sync: () => setSyncing(true),
    quickApply: () => void quickApply(),
    extract: requestExtract,
    fix: prompt => void fixFromPreview(prompt),
    openProject: openProjectPage,
  }

  function onDrop(e: ReactDragEvent) {
    const type = e.dataTransfer.getData(MIME) as CanvasNodeType
    if (!type || !NODE_SPECS[type]) return
    e.preventDefault()
    const p = local(e)
    const w = screenToWorld(viewRef.current, p.x, p.y)
    addNode(type, w.x, w.y)
  }
  function onDoubleClick(e: ReactMouseEvent) {
    if ((e.target as HTMLElement).closest('[data-node], .cv-ui, [data-edge]')) return
    const p = local(e)
    const w = screenToWorld(viewRef.current, p.x, p.y)
    setMenu({ sx: p.x - 20, sy: p.y - 16, wx: w.x, wy: w.y })
  }

  // --- 右键菜单 -------------------------------------------------------------------------------------
  const closeCtx = () => setCtx(null)
  const ctxItems: MenuEntry[] = !ctx ? [] : ctx.kind === 'edge' ? [
    { label: '在中间插入规则', icon: GitBranchPlus, run: () => insertRule(ctx.id!) },
    'sep',
    { label: '删除连线', icon: Trash2, keys: 'Delete', danger: true, run: () => { mutate(d => ({ ...d, edges: d.edges.filter(e => e.id !== ctx.id) })); setSelectedEdge(null) } },
  ] : ctx.kind === 'node' ? [
    { label: '复制', icon: Copy, keys: 'Ctrl C', run: () => { clipboard.current = copySelection() } },
    { label: '创建副本', icon: CopyPlus, keys: 'Ctrl D', run: () => paste(copySelection()) },
    selectedNodes.some(n => !n.collapsed)
      ? { label: '折叠', icon: ChevronsDownUp, run: () => collapseSelection(true) }
      : { label: '展开', icon: ChevronsUpDown, run: () => collapseSelection(false) },
    { label: '让 AI 修改', icon: Sparkles, disabled: !selectedNodes.some(n => n.type !== 'note'), run: () => setPanel('ai') },
    { label: '聚焦所选', icon: Scan, keys: 'F', run: () => fit(selRef.current) },
    'sep',
    { label: selectedNodes.length > 1 ? `删除 ${selectedNodes.length} 个节点` : '删除', icon: Trash2, keys: 'Delete', danger: true, run: () => removeNodes(selRef.current) },
  ] : [
    { label: '添加节点…', icon: Plus, run: () => setMenu({ sx: ctx.sx, sy: ctx.sy, wx: ctx.wx, wy: ctx.wy }) },
    { label: '在这里添加便签', icon: StickyNote, run: () => addNode('note', ctx.wx + NODE_SPECS.note.width / 2, ctx.wy + 20) },
    { label: '粘贴到这里', icon: ClipboardPaste, keys: 'Ctrl V', disabled: !clipboard.current?.nodes.length, run: () => paste(clipboard.current!, { x: ctx.wx, y: ctx.wy }) },
    'sep',
    { label: '全选', icon: SquareDashedMousePointer, keys: 'Ctrl A', disabled: !doc.nodes.length, run: () => setSelection(new Set(docRef.current.nodes.map(n => n.id))) },
    { label: '整理布局', icon: Network, keys: 'Ctrl O', disabled: doc.nodes.length < 2, run: organizeAll },
    { label: '适配视图', icon: Maximize, keys: 'Ctrl 1', disabled: !doc.nodes.length, run: () => fit() },
  ]

  return (
    <div className={'cv-editor' + (resizing ? ' resizing' : '')} style={{ '--cv-side-w': `${sideW}px` } as CSSProperties}>
      <aside className="cv-palette cv-ui" aria-label="节点">
        {NODE_GROUPS.map(group => (
          <div key={group.label} className="cv-palette-group"><span>{group.label}</span>
            {group.types.map(type => {
              const Icon = NODE_ICONS[type]
              return <button key={type} draggable title={`${NODE_SPECS[type].desc}（点击添加，或拖到画布）`}
                onDragStart={e => { e.dataTransfer.setData(MIME, type); e.dataTransfer.effectAllowed = 'copy' }} onClick={() => addAtCenter(type)}>
                <Icon size={16} /><strong>{NODE_SPECS[type].label}</strong></button>
            })}
          </div>
        ))}
        <div className="cv-palette-group"><span>游戏</span>
          <button disabled={!!busy} onClick={requestExtract}>
            {busy === 'extract' ? <LoaderCircle size={16} className="spin" /> : <Download size={16} />}<strong>从游戏读取</strong></button>
        </div>
      </aside>

      <div ref={stage} className={`cv-stage tool-${spaceDown ? 'pan' : tool}`} onPointerDown={onPointerDown} onDoubleClick={onDoubleClick}
        onDragOver={e => { if (e.dataTransfer.types.includes(MIME)) { e.preventDefault(); e.dataTransfer.dropEffect = 'copy' } }} onDrop={onDrop}
        onContextMenu={onContextMenu}>
        <div className="cv-grid" style={{ backgroundSize: `${minor}px ${minor}px, ${major}px ${major}px`, backgroundPosition: `${viewport.x}px ${viewport.y}px, ${viewport.x}px ${viewport.y}px` }} />
        <div className="cv-world" style={{ transform: `translate(${viewport.x}px, ${viewport.y}px) scale(${viewport.zoom})` }}>
          <svg className="cv-edges" width="1" height="1">
            {doc.edges.map((edge: CanvasEdge) => {
              const a = byId.get(edge.from), b = byId.get(edge.to)
              if (!a || !b) return null
              const s = outputAnchor(a), t = inputAnchor(b)
              const path = edgePath(s.x, s.y, t.x, t.y)
              return <g key={edge.id} className={`cv-edge ${selectedEdge === edge.id ? 'selected' : ''} ${selection.has(a.id) || selection.has(b.id) ? 'active' : ''}`} data-edge={edge.id}>
                <path className="cv-edge-hit" d={path} /><path className="cv-edge-line" d={path} /><path className="cv-edge-flow" d={path} />
              </g>
            })}
            {pendingLink && (() => { const a = byId.get(pendingLink.from); if (!a) return null; const s = outputAnchor(a); return <path className="cv-edge-pending" d={edgePath(s.x, s.y, pendingLink.x, pendingLink.y)} /> })()}
          </svg>
          {doc.nodes.map(node => (
            <NodeCard key={node.id} node={node} selected={selection.has(node.id)} dirty={dirtyOf[node.id] ?? 0} proposed={proposed.has(node.id)}
              runState={nodeRun[node.id]} retry={() => void retryNodes([node.id])}
              inputLinked={targets.has(node.id)} outputLinked={sources.has(node.id)} connecting={!!pendingLink && pendingLink.from !== node.id}
              set={(patch, key) => updateNode(node.id, patch, key)}
              setApproval={approval => mutate(d => ({ ...d, nodes: d.nodes.map(n => n.id === node.id ? { ...n, exec: { ...n.exec, approval } } : n) }))}
              setReview={review_after => mutate(d => ({ ...d, nodes: d.nodes.map(n => n.id === node.id ? { ...n, exec: { ...n.exec, review_after } } : n) }))}
              setBudget={max_stage_tokens => mutate(d => ({ ...d, nodes: d.nodes.map(n => n.id === node.id ? { ...n, exec: { ...n.exec, max_stage_tokens } } : n) }))}
              rename={name => mutate(d => ({ ...d, nodes: d.nodes.map(n => n.id === node.id ? { ...n, name } : n) }))}
              remove={() => removeNodes(new Set([node.id]))}
              toggle={() => mutate(d => ({ ...d, nodes: d.nodes.map(n => n.id === node.id ? { ...n, collapsed: !n.collapsed } : n) }))}
              measure={measure(node.id)} />
          ))}
          {(() => {
            // 选中连线时在中点给出「插入规则」按钮；对称控制点的贝塞尔中点正好是两端中点。
            const edge = selectedEdge ? doc.edges.find(e => e.id === selectedEdge) : null
            const a = edge && byId.get(edge.from), b = edge && byId.get(edge.to)
            if (!edge || !a || !b) return null
            const s = outputAnchor(a), t = inputAnchor(b)
            return <button type="button" className="cv-edge-insert cv-ui" style={{ left: (s.x + t.x) / 2, top: (s.y + t.y) / 2 }} title="在中间插入规则"
              aria-label="在连线中间插入规则" onClick={() => insertRule(edge.id)}><Plus size={13} /></button>
          })()}
          {guides.length > 0 && (
            <svg className="cv-edges cv-guides" width="1" height="1" aria-hidden="true">
              {guides.map((g, i) => <line key={i} x1={g.vertical ? g.at : g.from} x2={g.vertical ? g.at : g.to} y1={g.vertical ? g.from : g.at} y2={g.vertical ? g.to : g.at} />)}
            </svg>
          )}
        </div>
        {marquee && <div className="cv-marquee" style={{ left: marquee.x, top: marquee.y, width: marquee.w, height: marquee.h }} />}
        {ctx && (
          <FloatingMenu x={ctx.sx} y={ctx.sy} bounds={stageSize} onClose={closeCtx}
            label={ctx.kind === 'edge' ? '连线操作' : ctx.kind === 'node' ? '节点操作' : '画布操作'}>
            {ctx.kind === 'node' && selection.size > 1 && <AlignGrid count={selection.size} onAlign={mode => { closeCtx(); align(mode) }} />}
            <MenuItems items={ctxItems} close={closeCtx} />
          </FloatingMenu>
        )}
        {menu && (
          <FloatingMenu x={menu.sx} y={menu.sy} bounds={stageSize} className="cv-add-menu" label={menu.from ? '连接到新节点' : '添加节点'} onClose={() => setMenu(null)}>
            <div className="cv-add-head"><span>{menu.from ? '连接到新节点' : '添加节点'}</span><button aria-label="关闭" onClick={() => setMenu(null)}><X size={14} /></button></div>
            {NODE_GROUPS.map(group => {
              const types = group.types.filter(t => !menuTypes || menuTypes.includes(t))
              return types.length ? <div key={group.label}><small>{group.label}</small>
                {types.map(type => {
                  const Icon = NODE_ICONS[type]
                  return <button key={type} role="menuitem" onClick={() => addNode(type, menu.wx, menu.wy, menu.from)}><Icon size={15} />
                    <span><strong>{NODE_SPECS[type].label}</strong><em>{NODE_SPECS[type].desc}</em></span></button>
                })}
              </div> : null
            })}
          </FloatingMenu>
        )}
        {!doc.nodes.length && (
          <div className="cv-empty">
            <div className="cv-empty-disc"><Workflow size={22} /></div>
            <strong>把「{project.name}」变成一张规则工作流</strong>
            <p>读取游戏源码，自动整理出数值表、角色、关卡与规则节点；改完数值一键写回游戏，文字规则交给专家实现。</p>
            <div>
              <button className="btn primary cv-ui" disabled={!!busy} onClick={extract}>{busy === 'extract' ? <LoaderCircle size={15} className="spin" /> : <Download size={15} />}从游戏读取</button>
              <button className="btn cv-ui" onClick={startFromTemplate}><Plus size={15} />从空白模板开始</button>
            </div>
          </div>
        )}
        <div className="cv-toolbar cv-ui" role="toolbar" aria-label="画布工具">
          <div className="cv-seg">
            <button aria-pressed={tool === 'select'} className={tool === 'select' ? 'active' : ''} title="框选工具 (V)" onClick={() => setTool('select')}><MousePointer2 size={15} /></button>
            <button aria-pressed={tool === 'pan'} className={tool === 'pan' ? 'active' : ''} title="平移工具 (H)，按住 Shift 框选" onClick={() => setTool('pan')}><Hand size={15} /></button>
          </div>
          <button title="缩小 (Ctrl -)" aria-label="缩小" onClick={() => zoomBy(1 / BUTTON_STEP)}><Minus size={15} /></button>
          <span className="cv-zoom-wrap">
            <button className="cv-zoom" title="缩放选项" aria-haspopup="menu" aria-expanded={zoomOpen} onClick={() => setZoomOpen(o => !o)}>{Math.round(viewport.zoom * 100)}%</button>
            {zoomOpen && <ZoomMenu zoom={viewport.zoom} onClose={() => setZoomOpen(false)} onStep={dir => zoomBy(dir > 0 ? BUTTON_STEP : 1 / BUTTON_STEP)}
              onZoom={z => { zoomTo(z); setZoomOpen(false) }} onFit={() => { fit(); setZoomOpen(false) }} />}
          </span>
          <button title="放大 (Ctrl +)" aria-label="放大" onClick={() => zoomBy(BUTTON_STEP)}><Plus size={15} /></button>
          <button title="适配视图 (F)" aria-label="适配视图" onClick={() => fit(selection)}><Maximize size={15} /></button>
          <button title="整理布局 (Ctrl+O)" aria-label="整理布局" disabled={doc.nodes.length < 2} onClick={organizeAll}><Network size={15} /></button>
          <button title={minimap ? '隐藏小地图' : '显示小地图'} aria-label="小地图" aria-pressed={minimap} className={minimap ? 'on' : ''} onClick={() => setMinimap(!minimap)}><MapIcon size={15} /></button><i />
          <button title="撤销 (Ctrl+Z)" aria-label="撤销" disabled={!canUndo} onClick={undo}><Undo2 size={15} /></button>
          <button title="重做 (Ctrl+Shift+Z)" aria-label="重做" disabled={!canRedo} onClick={redo}><Redo2 size={15} /></button>
          <button title="删除所选 (Delete)" aria-label="删除所选" disabled={!selection.size && !selectedEdge} onClick={removeSelection}><Trash2 size={15} /></button><i />
          <button title="操作说明" aria-label="操作说明" aria-expanded={help} onClick={() => setHelp(!help)}><CircleHelp size={15} /></button>
          <SaveBadge state={save} />
        </div>
        {help && (
          <div className="cv-help cv-ui">
            <strong>画布操作</strong>
            <p><kbd>双击</kbd> 空白处添加节点 · 从右侧圆点拖出连线，松开在空白处可直接新建 · <kbd>右键</kbd> 节点、连线或空白处查看更多操作</p>
            <p><kbd>滚轮</kbd> 缩放 · <kbd>空格</kbd>/中键拖动 平移 · <kbd>Shift</kbd>+拖动 框选 · <kbd>Shift 1</kbd>/<kbd>Shift 5</kbd> 缩放到 100%/50%</p>
            <p><kbd>Ctrl Z</kbd> 撤销 · <kbd>Ctrl C/V/D</kbd> 复制/粘贴/再制 · <kbd>Delete</kbd> 删除 · <kbd>F</kbd> 聚焦所选 · <kbd>Ctrl 1</kbd> 适配全部</p>
            <p>拖动节点会吸附对齐（按住 <kbd>Alt</kbd> 关闭）· <kbd>方向键</kbd> 微移 · <kbd>Ctrl O</kbd> 整理布局 · 多选后右键可对齐与等距分布</p>
            <p>数值旁的 <Link2 size={11} /> 链接图标表示可直接写回源码；其他改动在同步时交给专家。</p>
          </div>
        )}
        {minimap && doc.nodes.length > 0 && stageSize.w >= 520 && stageSize.h >= 360 && (
          <Minimap nodes={doc.nodes} rectOf={rectOf} selection={selection} viewport={viewport} stage={stageSize} onViewport={setViewport} />
        )}
        {save === 'conflict' && (
          <div className="cv-conflict cv-ui" role="alert"><AlertCircle size={14} />画布已在其他窗口修改，当前修改不会再保存。
            <button onClick={onReload}><RefreshCw size={13} />重新加载</button></div>
        )}
      </div>

      <aside ref={side} className="cv-side cv-ui" aria-label="AI、同步与预览">
        <div className="cv-side-resize" role="separator" aria-orientation="vertical" aria-label="调整侧栏宽度" aria-valuenow={sideW}
          tabIndex={0} title="拖动调整宽度，双击恢复默认" onPointerDown={startResize} onDoubleClick={() => resizeSide(SIDE_DEFAULT)} onKeyDown={resizeKey} />
        <div className="cv-side-tabs" role="tablist">
          <button role="tab" aria-selected={panel === 'ai'} className={panel === 'ai' ? 'active' : ''} onClick={() => setPanel('ai')}><Sparkles size={14} />AI 助手</button>
          <button role="tab" aria-selected={panel === 'sync'} className={panel === 'sync' ? 'active' : ''} onClick={() => setPanel('sync')}><Send size={14} />待同步{pendingTotal ? <b>{pendingTotal}</b> : null}</button>
          <button role="tab" aria-selected={panel === 'preview'} className={panel === 'preview' ? 'active' : ''} onClick={() => setPanel('preview')}>
            <MonitorPlay size={14} />预览台{watch.running ? <i className="cv-tab-live" title="专家正在修改游戏" /> : null}</button>
        </div>
        {notice && (
          <div className={'cv-notice' + (notice.run || notice.extract ? ' run' : '')}>
            <span>{notice.text}</span>
            {notice.run && <button onClick={() => onOpenProject(project.id, 'team')}>查看进度</button>}
            {notice.retry?.length ? <button disabled={!!busy} onClick={() => void retryNodes(notice.retry!)}>重跑失败节点</button> : null}
            {notice.extract && <button disabled={!!busy} onClick={() => { setNotice(null); requestExtract() }}>从游戏读取</button>}
            <button aria-label="关闭提示" onClick={() => setNotice(null)}><X size={13} /></button>
          </div>
        )}
        {panel === 'preview' ? (
          // 工程台打开时卸载侧栏试玩，避免同一个游戏跑两份（声音、性能、错误重复上报）。
          stageOpen ? null : (
            <PreviewPane project={project} watch={watch} pendingTotal={pendingTotal} busy={!!busy} wide={wide}
              onWide={() => resizeSide(wide ? SIDE_DEFAULT : SIDE_WIDE)} onSync={() => setSyncing(true)} onFix={fixFromPreview}
              onOpenProject={openProjectPage} onOpenStage={() => setStageOpen(true)} />
          )
        ) : panel === 'ai' ? (
          <div className="cv-side-body">
            {proposal ? (
              <ProposalView proposal={proposal} onAccept={acceptProposal} onDiscard={() => setProposal(null)} />
            ) : aiNodes.length ? (
              <>
                <p className="cv-side-lead">让 AI 修改选中的 <b>{aiNodes.length}</b> 个节点</p>
                <label className="cv-model">
                  <span>模型</span>
                  <select value={modelPolicy} disabled={!!busy} onChange={e => setModelPolicy(e.target.value as CanvasModelPolicy)}>
                    <option value="fast">快速 · 省用量</option>
                    <option value="balanced">均衡 · 推荐</option>
                    <option value="quality">高质量 · 复杂规则</option>
                  </select>
                  <small>画布模型可在设置 → 大语言模型 → 按角色选择模型中指定。</small>
                </label>
                <div className="cv-chosen">{aiNodes.slice(0, 8).map(n => { const Icon = NODE_ICONS[n.type]; return <span key={n.id}><Icon size={12} />{n.name}</span> })}
                  {aiNodes.length > 8 && <span>+{aiNodes.length - 8}</span>}</div>
                <div className="cv-quick">{QUICK.map(q => <button key={q} className={instruction === q ? 'active' : ''} onClick={() => setInstruction(q)}>{q}</button>)}</div>
                <textarea className="cv-instruction" rows={4} maxLength={1000} value={instruction} placeholder="描述你想要的效果，例如：敌人前期慢一点，30 秒后逐渐加速"
                  onChange={e => setInstruction(e.target.value)} onKeyDown={e => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) askAI() }} />
                <button className="btn primary block" disabled={!!busy || !instruction.trim()} onClick={askAI}>
                  {busy === 'assist' ? <LoaderCircle size={15} className="spin" /> : <Wand2 size={15} />}生成修改建议</button>
                <p className="cv-hint">建议先在画布上预览，采纳后再同步到游戏。</p>
                <div className="cv-or"><span>或</span></div>
                <button className="btn block" disabled={!!busy || !instruction.trim()} onClick={() => runDirect('expert')}>
                  {busy === 'run' ? <LoaderCircle size={15} className="spin" /> : <Send size={15} />}直接让专家按要求改游戏</button>
              </>
            ) : (
              <div className="cv-side-empty">
                <Sparkles size={22} />
                <strong>选中节点，让 AI 帮你改</strong>
                <p>点击或框选（<kbd>Shift</kbd>+拖动）数值表、角色、关卡或规则节点，描述想要的效果，AI 会给出修改建议供你逐项确认。</p>
              </div>
            )}
          </div>
        ) : (
          <div className="cv-side-body">
            {pending.length ? (
              <>
                <PendingList pending={pending} />
                <button className="btn primary block" disabled={!!busy} onClick={() => setSyncing(true)}>
                  {busy === 'sync' ? <LoaderCircle size={15} className="spin" /> : <Send size={15} />}同步到游戏</button>
              </>
            ) : (
              <div className="cv-side-empty">
                <Check size={22} />
                <strong>画布与游戏一致</strong>
                <p>修改数值、规则或增删节点后，这里会列出待同步的改动。</p>
              </div>
            )}
          </div>
        )}
      </aside>

      {stageOpen && <PreviewFullView context={stageContext} close={() => setStageOpen(false)} />}
      {confirmExtract && (
        <Modal title="从游戏重新读取" onClose={() => setConfirmExtract(false)}
          footer={<><button className="btn" onClick={() => setConfirmExtract(false)}>取消</button><button className="btn primary" onClick={extract}>重新读取</button></>}>
          <p className="cv-modal-text">将根据当前游戏源码重新生成节点，替换画布上除便签外的所有节点{pendingTotal ? `，其中 ${pendingTotal} 处尚未同步的修改会丢失` : ''}。可以用撤销恢复。</p>
        </Modal>
      )}
      {syncing && <SyncDialog project={project} pending={pending} busy={busy === 'sync'} onClose={() => setSyncing(false)} onSync={sync} />}
    </div>
  )
}

function SaveBadge({ state }: { state: SaveState }) {
  const label = { saved: '已保存', pending: '未保存', saving: '保存中', error: '保存失败', conflict: '已停止保存' }[state]
  return <span className={`cv-save cv-save-${state}`} role="status">{state === 'saving' ? <LoaderCircle size={12} className="spin" /> : state === 'saved' ? <Check size={12} /> : <i />}{label}</span>
}

const show = (v: unknown, unit?: string) => typeof v === 'boolean' ? (v ? '开启' : '关闭') : `${String(v)}${unit ? ' ' + unit : ''}`

function DiffLine({ d }: { d: Diff }) {
  if (d.kind === 'value') return <li><span>{d.item.label}</span><del>{show(d.from, d.item.unit)}</del><ins>{show(d.item.value, d.item.unit)}</ins>{d.item.binding && <em title="可直接写入源码">直写</em>}</li>
  if (d.kind === 'item-added') return <li><span>新增 {d.item.label}</span><ins>{show(d.item.value, d.item.unit)}</ins></li>
  if (d.kind === 'item-removed') return <li><span>移除 {d.item.label}</span></li>
  return <li className="text"><span>{d.label}</span><del>{d.from || '（空）'}</del><ins>{d.to || '（空）'}</ins></li>
}

function PendingList({ pending }: { pending: Pending[] }) {
  return (
    <ul className="cv-pending">
      {pending.map(p => {
        if (p.kind === 'removed') return <li key={'r' + p.removed.name}><strong>删除 {p.removed.name}</strong></li>
        const Icon = NODE_ICONS[p.node.type]
        return <li key={p.node.id}>
          <strong><Icon size={13} />{p.node.name}{p.kind === 'added' && <small>新增</small>}</strong>
          {p.kind === 'node' && <ul className="cv-diff">{p.diffs.map((d, i) => <DiffLine key={i} d={d} />)}</ul>}
        </li>
      })}
    </ul>
  )
}

function ProposalView({ proposal, onAccept, onDiscard }: { proposal: CanvasProposal & { base: Record<string, CanvasNode> }; onAccept: () => void; onDiscard: () => void }) {
  return (
    <div className="cv-proposal">
      <p className="cv-side-lead"><Sparkles size={14} />AI 建议</p>
      {proposal.summary && <p className="cv-proposal-summary">{proposal.summary}</p>}
      {proposal.usage && <p className="cv-hint">
        模型 {proposal.usage.model || '默认'} · {((proposal.usage.prompt_tokens ?? 0) + (proposal.usage.completion_tokens ?? 0))} tokens · {(proposal.usage.elapsed_ms / 1000).toFixed(1)} 秒
      </p>}
      <ul className="cv-pending">
        {proposal.changes.map(c => {
          const base = proposal.base[c.id]
          if (!base) return null
          const diffs = diffData(base.data, c.data)
          return <li key={c.id}><strong>{c.name !== base.name ? `${base.name} → ${c.name}` : base.name}</strong>
            {diffs.length ? <ul className="cv-diff">{diffs.map((d, i) => <DiffLine key={i} d={d} />)}</ul> : <p className="cv-hint">只调整了显示信息</p>}</li>
        })}
        {proposal.new_nodes.map((n, i) => <li key={'n' + i}><strong>新增{NODE_SPECS[n.type].label}「{n.name}」</strong>
          <p className="cv-hint">{nodeSummary({ ...createNode(n.type, 0, 0, n.name, n.data) }).replace(/^\[[^\]]+\] [^：]+：/, '')}</p></li>)}
      </ul>
      <div className="cv-proposal-actions">
        <button className="btn" onClick={onDiscard}>放弃</button>
        <button className="btn primary" onClick={onAccept}><Check size={15} />采纳到画布</button>
      </div>
    </div>
  )
}

function SyncDialog({ project, pending, busy, onClose, onSync }: {
  project: Project
  pending: Pending[]
  busy: boolean
  onClose: () => void
  onSync: (options: SyncOptions) => void
}) {
  const [mode, setMode] = useState<RunMode>('expert')
  const [extra, setExtra] = useState('')
  const [teamId, setTeamId] = useState('')
  const [skillIds, setSkillIds] = useState<string[]>([])
  const [quality, setQuality] = useState<GameQuality>(project.quality ?? 'high')
  const [workflow, setWorkflow] = useState<WorkflowMode>('auto')
  const [workflowSteps, setWorkflowSteps] = useState<string[]>(['viewer'])
  const [knowledge, setKnowledge] = useState(true)
  const [reviewPlan, setReviewPlan] = useState(false)
  const [teams, setTeams] = useState<TeamProfile[]>([])
  const [skills, setSkills] = useState<Skill[]>([])
  const [compile, setCompile] = useState<CanvasCompile | null>(null)
  const [compileError, setCompileError] = useState('')
  const direct = directChanges(pending).length
  const rest = pendingCount(pending) - direct
  const availableTeams = teams.filter(team => team.enabled && team.engine === project.engine)
  const availableSkills = skills.filter(skill => skill.enabled && (!skill.engines.length || skill.engines.includes(project.engine)))
  const toggleSkill = (id: string) => setSkillIds(current => current.includes(id) ? current.filter(item => item !== id) : [...current, id])
  const toggleStep = (id: string) => setWorkflowSteps(current => current.includes(id) ? current.filter(item => item !== id) : [...current, id])
  const invalid = workflow === 'custom' && !workflowSteps.length

  useEffect(() => {
    let live = true
    Promise.all([api.teams(), api.skills()])
      .then(([teamList, skillList]) => { if (live) { setTeams(teamList); setSkills(skillList) } })
      .catch(() => undefined)
    const ids = pending.flatMap(item => item.kind === 'removed' ? [] : [item.node.id]).slice(0, 200)
    api.compileCanvas(project.id, ids)
      .then(result => { if (live) { setCompile(result); setCompileError('') } })
      .catch(error => { if (live) setCompileError(errMsg(error)) })
    return () => { live = false }
  }, [project.id])

  return (
    <Modal title="同步到游戏" onClose={onClose} footer={<>
      <button className="btn" onClick={onClose} disabled={busy}>取消</button>
      <button className="btn primary" disabled={busy || invalid}
        onClick={() => onSync({ mode, extra, teamId: mode === 'team' ? teamId || undefined : undefined, skillIds, quality,
          workflow, workflowSteps, knowledgeEnabled: knowledge, reviewPlan })}>
        {busy ? <LoaderCircle size={15} className="spin" /> : <Send size={15} />}开始同步</button>
    </>}>
      <div className="cv-sync">
        <div className="cv-sync-stats">
          <div><b>{direct}</b><span>个数值直接写入源码<br /><small>立即生效，并记录一个版本</small></span></div>
          <div><b>{rest}</b><span>处改动交给专家<br /><small>规则、描述与未关联源码的数值</small></span></div>
        </div>
        {rest > 0 && <>
          <div className="cv-sync-mode" role="radiogroup" aria-label="由谁修改">
            <label className={mode === 'expert' ? 'active' : ''}><input type="radio" checked={mode === 'expert'} onChange={() => setMode('expert')} />
              <span><strong>工程师快速修改</strong><small>适合调规则、改数值，几分钟完成</small></span></label>
            <label className={mode === 'team' ? 'active' : ''}><input type="radio" checked={mode === 'team'} onChange={() => setMode('team')} />
              <span><strong>专家团完整制作</strong><small>新增较大玩法时使用，含试玩与验收</small></span></label>
          </div>
          <div className="cv-sync-grid">
            {mode === 'team' && <label className="cv-sync-field">
              <span>专家团</span>
              <select value={teamId} onChange={event => setTeamId(event.target.value)}>
                <option value="">默认专家团</option>
                {availableTeams.map(team => <option key={team.id} value={team.id}>{team.name}</option>)}
              </select>
            </label>}
            {project.engine === 'web' && <label className="cv-sync-field">
              <span>制作质量</span>
              <select value={quality} onChange={event => setQuality(event.target.value as GameQuality)}>
                <option value="high">高 · 精致成品</option>
                <option value="medium">中 · 完整体验</option>
                <option value="low">低 · 快速原型</option>
              </select>
            </label>}
            <label className="cv-sync-field">
              <span>制作流程</span>
              <select value={workflow} onChange={event => setWorkflow(event.target.value as WorkflowMode)}>
                <option value="auto">自动安排</option>
                <option value="default">默认流程</option>
                <option value="custom">自定义步骤</option>
              </select>
            </label>
          </div>
          {workflow === 'custom' && <div className="cv-sync-steps" role="group" aria-label="自定义制作步骤">
            {[['design', '设计规格'], ['model', project.production_route === 'html' ? '程序化 3D 模型' : '3D 模型'],
              ['viewer', 'HTML 展示'], ['audio', '音频模块']].map(([id, label]) => <label key={id} className="cv-check">
              <input type="checkbox" checked={workflowSteps.includes(id)} onChange={() => toggleStep(id)} />{label}
            </label>)}
          </div>}
          <div className="cv-sync-checks">
            <label className="cv-check"><input type="checkbox" checked={knowledge} onChange={event => setKnowledge(event.target.checked)} />使用知识库与长期记忆</label>
            {mode === 'team' && <label className="cv-check"><input type="checkbox" checked={reviewPlan} onChange={event => setReviewPlan(event.target.checked)} />先确认计划再制作</label>}
          </div>
          <details className="cv-sync-skills">
            <summary>技能（已选 {skillIds.length} 个）</summary>
            {availableSkills.length ? <div className="cv-sync-skill-list">
              {availableSkills.slice(0, 60).map(skill => <label key={skill.id} className="cv-check" title={skill.description}>
                <input type="checkbox" checked={skillIds.includes(skill.id)} onChange={() => toggleSkill(skill.id)} />
                <span>{skill.name}{skill.plugin_name ? ` · ${skill.plugin_name}` : ''}</span>
              </label>)}
            </div> : <p className="cv-hint">没有适用于当前引擎的 Skill。</p>}
            <p className="cv-hint">不选则由系统自动匹配；选中的 Skill 会随本次任务冻结。</p>
          </details>
          <div className="cv-sync-plan">
            <div className="cv-sync-plan-head"><strong>工作流预览</strong>
              <span>{compile ? `${compile.tasks.length} 个任务 · ${compile.groups.length} 组` : '编译中…'}</span></div>
            {compileError && <p className="cv-hint">{compileError}</p>}
            {compile?.warnings.map((warning, index) => <p className="cv-hint" key={index}>{warning}</p>)}
            {compile && <details><summary>查看任务与依赖</summary>
              <ul>{compile.tasks.map(task => <li key={task.id}>
                <b>{task.title}</b><small>{task.role}{task.depends_on.length ? ` · 依赖 ${task.depends_on.length} 项` : ' · 无前置任务'}</small>
              </li>)}</ul>
            </details>}
            <p className="cv-hint">{mode === 'team' ? '本次同步会按这份任务图执行。' : '工程师快速模式会合并成一次修改；专家团模式按这份任务图执行。'}</p>
          </div>
          <textarea rows={3} maxLength={1000} value={extra} placeholder="补充要求（可选），例如：新规则要有提示文字" onChange={e => setExtra(e.target.value)} />
        </>}
        <PendingList pending={pending} />
      </div>
    </Modal>
  )
}
