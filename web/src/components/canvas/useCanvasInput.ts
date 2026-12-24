import { useCallback, useEffect, useRef, useState } from 'react'
import type { MouseEvent as ReactMouseEvent, PointerEvent as ReactPointerEvent } from 'react'
import { BUTTON_STEP, SNAP_PX, intersects, normalizeRect, screenToWorld, snapMove, unionRects } from '../../canvas'
import type { Guide, Rect } from '../../canvas'
import { same } from '../../canvas-reliability'
import { moveRoutePoints } from '../../canvas-graph'
import type { CanvasViewport, Project } from '../../types'
import type { RefObject } from 'react'
import type { useCanvasCommands } from './useCanvasCommands'
import type { CanvasDocument as Doc, DocumentState, ViewState } from './canvas-stores'
import type { useCanvasScope } from './useCanvasScope'
import type { useCanvasViewport } from './useCanvasViewport'
import type { useCanvasHistory } from './useCanvasHistory'

type Drag =
  | { kind: 'pan'; x: number; y: number; start: CanvasViewport; clearOnClick: boolean }
  | { kind: 'nodes'; x: number; y: number; origin: Record<string, { x: number; y: number }>; box: Rect; others: Rect[]; before: Doc; moved: boolean; clearOnClick: boolean }
  | { kind: 'connect'; from: string }
  | { kind: 'route'; edge: string; index: number; before: Doc }
  | { kind: 'frame'; id: string; x: number; y: number; width: number; height: number; before: Doc }
  | { kind: 'marquee'; x: number; y: number; additive: Set<string> }
type Menu = { sx: number; sy: number; wx: number; wy: number; from?: string; extend?: { ids: Set<string>; group: string | null } }
/** 右键菜单：空白处、节点（作用于当前选区）或连线。 */
type ContextMenu = { sx: number; sy: number; wx: number; wy: number; kind: 'pane' | 'node' | 'edge'; id?: string }

export const editable = (target: EventTarget | null) => target instanceof HTMLElement && (target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName))

/** State shared by the input handlers, autosave and the floating menus. */
export function useCanvasTools() {
  const [tool, setTool] = useState<'select' | 'pan'>(() => window.matchMedia('(pointer: coarse)').matches ? 'pan' : 'select')
  const [menu, setMenu] = useState<Menu | null>(null)
  const [ctx, setCtx] = useState<ContextMenu | null>(null)
  const [zoomOpen, setZoomOpen] = useState(false)
  const clipboard = useRef<Doc | null>(null)
  const drag = useRef<Drag | null>(null)
  const isDragging = useCallback(() => drag.current !== null, [])
  return { tool, setTool, menu, setMenu, ctx, setCtx, zoomOpen, setZoomOpen, clipboard, drag, isDragging }
}

type Options = {
  project: Project
  document: DocumentState
  view: ViewState
  graph: ReturnType<typeof useCanvasScope>
  geometry: ReturnType<typeof useCanvasViewport>
  changes: ReturnType<typeof useCanvasHistory>
  commands: ReturnType<typeof useCanvasCommands>
  tools: ReturnType<typeof useCanvasTools>
  stage: RefObject<HTMLDivElement | null>
  compactCommands: boolean
  mobileCommands: boolean
  stageOpen: boolean
  setStageOpen: (open: boolean) => void
  setChatOpen: (open: boolean) => void
  setMobileChatOpen: (open: boolean) => void
}

export function useCanvasInput({
  project, document: state, view, graph, geometry, changes, commands, tools, stage, compactCommands,
  mobileCommands, stageOpen, setStageOpen, setChatOpen, setMobileChatOpen,
}: Options) {
  const { setSelectedEdge, setSelection, setViewport, selection, selectedEdge } = state
  const { focusMode, sideVisibility, graphView, setPanel, setSideVisibility, setFocusMode, setMobileLibrary } = view
  const { docRef, viewRef, selRef, interactionNodes, selectedInScope, cardMemberIds, groupedNodes,
    representatives, expandedGroups } = graph
  const { rectOf, local, fit, zoomBy, zoomTo } = geometry
  const { fullDoc, saver, remember, setDoc, undo, redo } = changes
  const { removeSelection, paste, copySelection, organizeAll, nudge, link } = commands
  const { tool, setTool, menu, setMenu, ctx, setCtx, zoomOpen, setZoomOpen, clipboard, drag } = tools
  const [guides, setGuides] = useState<Guide[]>([])
  const [pendingLink, setPendingLink] = useState<{ from: string; x: number; y: number } | null>(null)
  const [linkTarget, setLinkTarget] = useState<string | null>(null)
  const [marquee, setMarquee] = useState<Rect | null>(null)
  const [spaceDown, setSpaceDown] = useState(false)
  const moveFrame = useRef<number | undefined>(undefined), pendingMove = useRef<PointerEvent | null>(null), dragDraftAt = useRef(0)
  const pointer = useRef({ x: 0, y: 0 })

  // The drag can begin on any render. Keep the matching cleanup until pointerup or unmount.
  const release = useRef<(() => void) | null>(null)
  useEffect(() => () => { release.current?.() }, [])

  // 指针交互
  function onPointerDown(e: ReactPointerEvent<HTMLDivElement>) {
    const target = e.target as HTMLElement
    if (target.closest('.cv-ui') || e.button === 2) return
    setMenu(null)
    pointer.current = local(e)
    const portOut = graphView === 'story' ? null : target.closest<HTMLElement>('[data-port-out]')
    const head = target.closest<HTMLElement>('[data-node-drag]')
    const card = target.closest<HTMLElement>('[data-node]')
    const edge = target.closest<SVGElement>('[data-edge]')
    const additiveClick = e.shiftKey || e.ctrlKey || e.metaKey
    const onSelectionFrame = !additiveClick && target.classList.contains('cv-selection-frame')
    const groupFrame = !additiveClick && target.closest<HTMLElement>('[data-canvas-group]')
    const start = (next: Drag) => {
      if (drag.current) return
      drag.current = next
      window.addEventListener('pointermove', onPointerMove)
      window.addEventListener('pointerup', onPointerUp, { once: true })
      window.addEventListener('pointercancel', onPointerUp, { once: true })
      release.current = () => {
        if (moveFrame.current !== undefined) cancelAnimationFrame(moveFrame.current)
        moveFrame.current = undefined
        pendingMove.current = null
        window.removeEventListener('pointermove', onPointerMove)
        window.removeEventListener('pointerup', onPointerUp)
        window.removeEventListener('pointercancel', onPointerUp)
        release.current = null
      }
    }
    if (e.button === 1 || spaceDown || (!onSelectionFrame && !groupFrame && !portOut && !card && !edge && tool === 'pan' && !e.shiftKey)) {
      e.preventDefault()
      start({ kind: 'pan', x: e.clientX, y: e.clientY, start: viewRef.current, clearOnClick: !spaceDown && e.button === 0 })
      return
    }
    if (portOut) {
      e.preventDefault()
      const p = local(e)
      setPendingLink({ from: portOut.dataset.portOut!, ...screenToWorld(viewRef.current, p.x, p.y) })
      setLinkTarget(null)
      start({ kind: 'connect', from: portOut.dataset.portOut! })
      return
    }
    const route = target.closest<SVGElement>('[data-route]')
    if (route && edge) { e.preventDefault(); start({ kind: 'route', edge: edge.dataset.edge!, index: Number(route.dataset.route), before: docRef.current }); return }
    const resize = target.closest<HTMLElement>('[data-frame-resize]')
    if (resize) {
      const node = docRef.current.nodes.find(n => n.id === resize.dataset.frameResize)
      if (node?.frame) { e.preventDefault(); start({ kind: 'frame', id: node.id, x: e.clientX, y: e.clientY, ...node.frame, before: docRef.current }) }
      return
    }
    if (edge) { setSelectedEdge(edge.dataset.edge!); setSelection(new Set()); setPanel('inspect'); return }
    if (card || onSelectionFrame || groupFrame) {
      let ids = selectedInScope()
      if (groupFrame) {
        ids = new Set(expandedGroups.get(groupFrame.dataset.canvasGroup!)!.map(n => n.id))
        setSelection(ids); setSelectedEdge(null)
      } else if (card) {
        const id = card.dataset.node!
        const members = cardMemberIds(card)
        if (additiveClick) {
          const remove = members.every(member => ids.has(member))
          for (const member of members) {
            if (remove) ids.delete(member)
            else ids.add(member)
          }
        } else if (!ids.has(id)) ids = new Set(members)
        setSelection(ids); setSelectedEdge(null)
        if (ids.size === 1 && !additiveClick) {
          setPanel(current => current === 'preview' && project.engine === 'dsl' ? current : 'inspect')
          if (mobileCommands) { setMobileChatOpen(false); setMobileLibrary(false) }
        }
        if (!head || !ids.has(id) || target.closest('button, input')) return
      }
      e.preventDefault()
      const d = docRef.current
      const moving = d.nodes.filter(n => ids.has(n.id))
      const box = unionRects(groupedNodes.filter(n => ids.has(n.id)).map(rectOf))
      if (!box) return
      start({ kind: 'nodes', x: e.clientX, y: e.clientY, origin: Object.fromEntries(moving.map(n => [n.id, { x: n.x, y: n.y }])),
        box, others: groupedNodes.filter(n => !ids.has(n.id)).map(rectOf), before: d, moved: false, clearOnClick: onSelectionFrame })
      return
    }
    e.preventDefault()
    const additive = additiveClick ? selectedInScope() : new Set<string>()
    if (!additive.size) setSelection(new Set())
    setSelectedEdge(null)
    const p = local(e)
    start({ kind: 'marquee', x: p.x, y: p.y, additive })
  }
  function onPointerMove(e: PointerEvent) {
    pendingMove.current = e
    if (moveFrame.current === undefined) moveFrame.current = requestAnimationFrame(() => {
      moveFrame.current = undefined
      const next = pendingMove.current; pendingMove.current = null
      if (next) applyPointerMove(next)
    })
  }
  function applyPointerMove(e: PointerEvent) {
    const d = drag.current
    if (!d || !stage.current) return
    const p = local(e)
    pointer.current = p
    if (d.kind === 'pan') {
      const dx = e.clientX - d.x, dy = e.clientY - d.y
      if (Math.hypot(dx, dy) >= 3) d.clearOnClick = false
      setViewport({ ...d.start, x: d.start.x + dx, y: d.start.y + dy })
    }
    else if (d.kind === 'route') {
      const world = screenToWorld(viewRef.current, p.x, p.y)
      const point = { x: Math.max(-1e6, Math.min(1e6, Math.round(world.x))), y: Math.max(-1e6, Math.min(1e6, Math.round(world.y))) }
      setDoc({ ...docRef.current, edges: docRef.current.edges.map(edge => edge.id === d.edge ? { ...edge, points: edge.points?.map((v, i) => i === d.index ? point : v) } : edge) }, false)
    } else if (d.kind === 'frame') {
      setDoc({ ...docRef.current, nodes: docRef.current.nodes.map(n => n.id === d.id ? { ...n, frame: { ...n.frame!, width: Math.min(4000, Math.max(240, Math.round(d.width + (e.clientX - d.x) / viewRef.current.zoom))), height: Math.min(4000, Math.max(140, Math.round(d.height + (e.clientY - d.y) / viewRef.current.zoom))) } } : n) }, false)
    }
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
      setDoc({ ...docRef.current, nodes: docRef.current.nodes.map(n => d.origin[n.id] ? { ...n, x: Math.round(d.origin[n.id].x + dx), y: Math.round(d.origin[n.id].y + dy) } : n),
        edges: moveRoutePoints(docRef.current.edges, d.before.edges, d.origin, dx, dy) }, false)
      if (Date.now() - dragDraftAt.current >= 250) { dragDraftAt.current = Date.now(); saver.update(fullDoc()) }
    } else if (d.kind === 'connect') {
      setPendingLink(old => old && { ...old, ...screenToWorld(viewRef.current, p.x, p.y) })
      setLinkTarget(connectionTarget(e)?.id ?? null)
    }
    else if (d.kind === 'marquee') {
      const rect = normalizeRect(d.x, d.y, p.x, p.y)
      setMarquee(rect)
      const v = viewRef.current
      const world = { x: (rect.x - v.x) / v.zoom, y: (rect.y - v.y) / v.zoom, w: rect.w / v.zoom, h: rect.h / v.zoom }
      const hit = new Set(groupedNodes.filter(n => intersects(rectOf(n), world)).map(n => n.id))
      setSelection(new Set(interactionNodes().filter(n => d.additive.has(n.id) || hit.has(representatives.get(n.id)?.id ?? n.id)).map(n => n.id)))
    }
  }
  function connectionTarget(e: PointerEvent) {
    const p = local(e), world = screenToWorld(viewRef.current, p.x, p.y)
    const hit = (document.elementFromPoint(e.clientX, e.clientY) as HTMLElement | null)?.closest<HTMLElement>('[data-node]')
    const nodes = interactionNodes()
    return hit ? nodes.find(n => n.id === hit.dataset.node)
      : [...nodes].reverse().find(n => intersects({ x: world.x - 16, y: world.y - 16, w: 32, h: 32 }, rectOf(n)))
  }
  function onPointerUp(e: PointerEvent) {
    const lastMove = pendingMove.current
    release.current?.()
    if (lastMove) applyPointerMove(lastMove)
    const d = drag.current
    drag.current = null
    if (!d || !stage.current) return
    if (d.kind === 'pan') {
      if (d.clearOnClick && e.type === 'pointerup') { setSelection(new Set()); setSelectedEdge(null) }
      saver.update(fullDoc())
    }
    if (d.kind === 'route' || d.kind === 'frame') {
      if (e.type === 'pointercancel') setDoc(d.before)
      else if (!same(d.before, docRef.current)) { remember(d.before); saver.update(fullDoc()) }
    }
    if (d.kind === 'nodes') {
      setGuides([])
      if (d.moved) { remember(d.before); saver.update(fullDoc()) }
      else if (d.clearOnClick && e.type === 'pointerup') setSelection(new Set())
      else if (e.type === 'pointerup' && compactCommands && !focusMode && sideVisibility === 'auto' && selRef.current.size === 1) setSideVisibility('open')
    }
    if (d.kind === 'marquee') {
      setMarquee(null)
      if (e.type === 'pointercancel') setSelection(d.additive)
    }
    if (d.kind !== 'connect') return
    setPendingLink(null); setLinkTarget(null)
    if (e.type === 'pointercancel') return
    const p = local(e)
    const world = screenToWorld(viewRef.current, p.x, p.y)
    // 松开在卡片上（或附近）即连到该节点；松开在空白处弹出可接收的节点类型。
    const target = connectionTarget(e)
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
    const groupFrame = target.closest<HTMLElement>('[data-canvas-group]')
    setMenu(null); setZoomOpen(false)
    if (edge) {
      setSelectedEdge(edge.dataset.edge!); setSelection(new Set()); setPanel('inspect')
      setCtx({ sx: p.x, sy: p.y, wx: w.x, wy: w.y, kind: 'edge', id: edge.dataset.edge })
    } else if (card || groupFrame || target.classList.contains('cv-selection-frame')) {
      // 右键不在选区内的节点时改为只选它；在选区内则作用于整个选区。
      if (card && !selRef.current.has(card.dataset.node!)) {
        setSelection(new Set(cardMemberIds(card)))
      } else if (groupFrame) setSelection(new Set(expandedGroups.get(groupFrame.dataset.canvasGroup!)!.map(n => n.id)))
      setSelectedEdge(null)
      setCtx({ sx: p.x, sy: p.y, wx: w.x, wy: w.y, kind: 'node' })
    } else setCtx({ sx: p.x, sy: p.y, wx: w.x, wy: w.y, kind: 'pane' })
  }
  // 键盘
  useEffect(() => {
    const down = (e: KeyboardEvent) => {
      if (editable(e.target) || document.querySelector('.modal-backdrop, .confirm-dialog[open]') || (e.target instanceof Element && e.target.closest('.cv-generation-content, .cv-effect-content'))) return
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
      if (mod && k === 'a') { e.preventDefault(); setSelectedEdge(null); setSelection(new Set(interactionNodes().map(n => n.id))); return }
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
      else if (k === 'escape') {
        if (drag.current?.kind === 'marquee') { release.current?.(); drag.current = null; setMarquee(null) }
        if (selection.size || selectedEdge || menu || ctx || zoomOpen) {
          setSelection(new Set()); setSelectedEdge(null); setMenu(null); setCtx(null); setZoomOpen(false)
        } else if (focusMode) {
          setFocusMode(false); setChatOpen(true)
        }
      }
      else if (k === 'f') fit(selRef.current)
      else if (k === 'v') setTool('select')
      else if (k === 'h') setTool('pan')
    }
    const up = (e: KeyboardEvent) => { if (e.key === ' ') setSpaceDown(false) }
    addEventListener('keydown', down)
    addEventListener('keyup', up)
    return () => { removeEventListener('keydown', down); removeEventListener('keyup', up) }
  })
  function onDoubleClick(e: ReactMouseEvent) {
    if ((e.target as HTMLElement).closest('[data-node], .cv-ui, [data-edge], [data-canvas-group]')) return
    const p = local(e)
    const w = screenToWorld(viewRef.current, p.x, p.y)
    setMenu({ sx: p.x - 20, sy: p.y - 16, wx: w.x, wy: w.y })
  }

  return { onPointerDown, onContextMenu, onDoubleClick, guides, pendingLink, linkTarget, marquee, spaceDown }
}
