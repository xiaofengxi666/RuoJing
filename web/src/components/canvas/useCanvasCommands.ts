import { useRef, useState } from 'react'
import { api, errMsg } from '../../api'
import {
  NODE_SPECS, alignRects, connectionError, createNode, isGenerationNode, estimateHeight, hasItems,
  insertOnEdge, intersects, newId, organize, projectGameNode, rememberRemoved, screenToWorld, unionRects,
} from '../../canvas'
import type { AlignMode } from '../../canvas'
import { appendGraph } from '../../canvas-workbench'
import { remapRuntime } from '../../canvas-rules'
import { remapDesign } from '../../canvas-design'
import { useCanvasTemplates } from './CanvasLibrary'
import type { CanvasDoc, CanvasDraftNode, CanvasNode, CanvasNodeType, CanvasViewport, Project } from '../../types'
import { useToast } from '../../ui'
import type { useCanvasMedia } from './useCanvasMedia'
import type { CanvasDocument as Doc, DocumentState, ViewState } from './canvas-stores'
import type { useCanvasScope } from './useCanvasScope'
import type { useCanvasViewport } from './useCanvasViewport'
import type { useCanvasHistory } from './useCanvasHistory'

type Options = {
  project: Project
  document: DocumentState
  view: ViewState
  graph: ReturnType<typeof useCanvasScope>
  geometry: ReturnType<typeof useCanvasViewport>
  changes: ReturnType<typeof useCanvasHistory>
  media: ReturnType<typeof useCanvasMedia>
  closeMenu: () => void
}

export function useCanvasCommands({ project, document: state, view, graph, geometry, changes, media, closeMenu }: Options) {
  const toast = useToast()
  const { setSelection, selectedEdge, setSelectedEdge } = state
  const { edgeKind, query, scope, setPanel, setScope, setQuery, setFilter } = view
  const { docRef, viewRef, selRef, interactionNodes, interactionGraph, selectedInScope, activeGroup } = graph
  const { rectOf, stageRect, fit } = geometry
  const { fullDoc, mutate } = changes
  const templateStore = useCanvasTemplates()
  const [assetName, setAssetName] = useState<string | null>(null)
  const [downloadingSelection, setDownloadingSelection] = useState(false)
  const rootViewport = useRef<CanvasViewport | null>(null)
  const edgeKindRef = useRef(edgeKind); edgeKindRef.current = edgeKind
  function removeNodes(ids: Set<string>) {
    ids = new Set(interactionNodes().filter(n => ids.has(n.id)).map(n => n.id))
    if (!ids.size) return
    const retained = (id: string) => ids.has(id) ? undefined : id
    mutate(d => ({ ...d, nodes: d.nodes.filter(n => !ids.has(n.id)).map(n => remapDesign(n, retained)), edges: d.edges.filter(e => !ids.has(e.from) && !ids.has(e.to)),
      removed: rememberRemoved({ version: 1, ...d }, ids) }))
    setSelection(new Set())
  }
  function removeSelection() {
    if (selectedEdge) {
      if (interactionGraph().edges.some(e => e.id === selectedEdge)) mutate(d => ({ ...d, edges: d.edges.filter(e => e.id !== selectedEdge) }))
      setSelectedEdge(null); return
    }
    removeNodes(selRef.current)
  }
  function paste(source: Doc, at?: { x: number; y: number }) {
    if (!source.nodes.length) return
    const bounds = unionRects(source.nodes.map(rectOf))!
    const dx = at ? at.x - bounds.x : 40, dy = at ? at.y - bounds.y : 40
    const ids = new Map(source.nodes.map(n => [n.id, newId()]))
    // 副本是新节点：不带同步状态，也不占用原数值的源码位置。
    const nodes = source.nodes.map(n => {
      const copy = { ...structuredClone(n), id: ids.get(n.id)!, x: Math.round(n.x + dx), y: Math.round(n.y + dy), synced: null, source_key: null, evidence: null } as CanvasNode
      if (isGenerationNode(copy)) copy.data = { ...copy.data, job_id: null, applied_job_id: null }
      if (scope) { copy.layout_group = scope; copy.group_collapsed = false }
      if (hasItems(copy)) copy.data.items = copy.data.items.map(i => ({ ...i, binding: null }))
      remapRuntime(copy, ids, new Map())
      return remapDesign(copy, id => ids.get(id))
    })
    const edges = source.edges.filter(e => ids.has(e.from) && ids.has(e.to)).map(e => ({ ...e, id: newId('e'), from: ids.get(e.from)!, to: ids.get(e.to)!, ...(e.points ? { points: e.points.map(p => ({ x: p.x + dx, y: p.y + dy })) } : {}) }))
    mutate(d => ({ ...d, nodes: [...d.nodes, ...nodes], edges: [...d.edges, ...edges] }))
    setSelection(new Set(nodes.map(n => n.id)))
  }
  const copySelection = (): Doc => {
    const ids = selectedInScope(), d = docRef.current
    return { nodes: d.nodes.filter(n => ids.has(n.id)), edges: d.edges.filter(e => ids.has(e.from) && ids.has(e.to)), removed: [] }
  }

  function enterGroup(name: string) {
    if (!scope) rootViewport.current = viewRef.current
    mutate(d => ({ ...d, nodes: d.nodes.map(n => n.layout_group === name ? { ...n, group_collapsed:false } : n) }))
    setScope(name); setQuery(''); setFilter('all'); setSelection(new Set()); setSelectedEdge(null)
    requestAnimationFrame(() => fit(undefined, docRef.current.nodes.filter(n => n.layout_group === name)))
  }
  function insertSubgraph(source: CanvasDoc) {
    const before = new Set(docRef.current.nodes.map(n => n.id))
    const r = stageRect()
    const next = appendGraph(fullDoc(), source, screenToWorld(viewRef.current, r.width / 2, r.height / 2))
    const added = new Set(next.nodes.filter(n => !before.has(n.id)).map(n => n.id))
    if (scope) next.nodes = next.nodes.map(n => added.has(n.id) ? { ...n, layout_group: scope, group_collapsed: false } : n)
    mutate(() => next)
    setSelection(added)
    requestAnimationFrame(() => fit())
  }
  // 整理与对齐
  function moveTo(pos: Record<string, { x: number; y: number }>, key?: string) {
    const allowed = new Set(interactionNodes().map(n => n.id))
    mutate(d => {
      let changed = false
      const nodes = d.nodes.map(n => {
        const p = pos[n.id]
        if (!allowed.has(n.id) || !p || (p.x === n.x && p.y === n.y)) return n
        changed = true
        return { ...n, x: p.x, y: p.y }
      })
      return changed ? { ...d, nodes } : d
    }, key)
  }
  function organizeAll() {
    const d = interactionGraph()
    if (d.nodes.length < 2) return
    moveTo(organize(d.nodes, d.edges, rectOf))
    requestAnimationFrame(() => fit())
  }
  function organizeSelection() {
    const selected = copySelection()
    if (selected.nodes.length > 1) moveTo(organize(selected.nodes, selected.edges, rectOf))
  }
  function align(mode: AlignMode) {
    const ids = selectedInScope()
    moveTo(alignRects(docRef.current.nodes.filter(n => ids.has(n.id)).map(n => ({ id: n.id, rect: rectOf(n) })), mode))
  }
  function groupSelection(name: string) {
    const ids = selectedInScope()
    mutate(d => ({ ...d, nodes: d.nodes.map(n => ids.has(n.id) ? { ...n, layout_group: name || null, group_collapsed: false } : n) }))
  }
  function createSelectionGroup() {
    const names = new Set(docRef.current.nodes.map(n => n.layout_group))
    let index = 1
    while (names.has('分组' + index)) index++
    groupSelection('分组' + index)
    if (scope) setScope(null)
    if (query.trim()) setQuery('')
  }
  function saveSelectionAsset() {
    const name = assetName?.trim()
    if (!name) return
    if (templateStore.templates.length >= 20) { toast('子图模板已满，请先移除不用的模板'); return }
    const template = { id: newId('tpl'), name, doc: { version: 1 as const, ...copySelection(), viewport: null } }
    try {
      templateStore.write([...templateStore.templates, template])
      setAssetName(null); toast('已存为组合资产，可在「子图模板」中插入')
    } catch { toast('本机模板空间不足，组合资产未保存') }
  }
  async function downloadSelection() {
    const selected = { version: 1 as const, ...copySelection(), viewport: null }
    if (!selected.nodes.length || downloadingSelection) return
    setDownloadingSelection(true)
    try {
      const { downloadCanvasSelection } = await import('../../canvas-selection-download')
      await downloadCanvasSelection(selected, media.store.getSnapshot().assets, activeGroup ?? '画布选区')
    } catch (error) { toast('批量下载失败：' + errMsg(error)) }
    finally { setDownloadingSelection(false) }
  }
  /** 方向键微移；连续按键合并为一步撤销。 */
  function nudge(dx: number, dy: number) {
    const ids = selectedInScope()
    moveTo(Object.fromEntries(docRef.current.nodes.filter(n => ids.has(n.id)).map(n => [n.id, { x: n.x + dx, y: n.y + dy }])), 'nudge')
  }
  function collapseSelection(collapsed: boolean) {
    const ids = selectedInScope()
    mutate(d => ({ ...d, nodes: d.nodes.map(n => ids.has(n.id) ? { ...n, collapsed } : n) }))
  }
  function insertRule(edgeId: string) {
    // 下游被右移的节点高度不变，按原 id 量取即可。
    const graph = interactionGraph()
    const result = insertOnEdge(graph, edgeId, rectOf)
    if (!result) return
    if (scope) result.node.layout_group = scope
    const changed = new Map(result.nodes.map(n => [n.id, n])), replacedEdges = new Set(graph.edges.map(e => e.id))
    mutate(d => ({ ...d, nodes: [...d.nodes.map(n => changed.get(n.id) ?? n), result.node],
      edges: [...d.edges.filter(e => !replacedEdges.has(e.id)), ...result.edges] }))
    setSelection(new Set([result.node.id])); setSelectedEdge(null)
  }
  function addNode(type: CanvasNodeType, wx: number, wy: number, from?: string, design?: CanvasDraftNode, group = scope) {
    const x = wx - NODE_SPECS[type].width / 2, y = wy - 20
    const node = type === 'game' && !design && !docRef.current.nodes.length
      ? projectGameNode(project, x, y) : createNode(type, x, y, design?.name, design?.data)
    if (group) node.layout_group = group
    mutate(d => {
      const ok = from && !connectionError([...d.nodes, node], d.edges, from, node.id, edgeKindRef.current)
      return { ...d, nodes: [...d.nodes, node], edges: ok ? [...d.edges, { id: newId('e'), from: from!, to: node.id, kind: edgeKindRef.current }] : d.edges }
    })
    setSelection(new Set([node.id])); setSelectedEdge(null); closeMenu(); setPanel('inspect')
    return node
  }
  function addAtCenter(type: CanvasNodeType, design?: CanvasDraftNode) {
    const r = stageRect()
    const c = screenToWorld(viewRef.current, r.width / 2, r.height / 2)
    // 视野中心被占用时向右下错开，避免新节点盖住已有节点。
    const probe = createNode(type, 0, 0, design?.name, design?.data)
    const w = NODE_SPECS[type].width, h = estimateHeight(probe)
    const rects = interactionNodes().map(rectOf)
    let x = c.x, y = isGenerationNode(probe) ? c.y - h / 2 + 20 : c.y
    for (let i = 0; ; i++) {
      const bounds = { x: x - w / 2 - 20, y: y - 40, w: w + 40, h: h + 40 }
      const occupied = rects.find(b => intersects(bounds, b))
      if (!occupied) break
      if (i >= 40) {
        y = occupied.y + occupied.h + 40
      } else if (i % 8 === 7) {
        x = c.x
        y += 120
      } else {
        x += 60
      }
    }
    const added = addNode(type, x, y, undefined, design)
    if (isGenerationNode(added) || (type === 'game' && !rects.length)) requestAnimationFrame(() => fit(new Set([added.id])))
    return added
  }
  async function importOffice(rows: CanvasDraftNode[], current: () => boolean) {
    const before = docRef.current
    if (before.nodes.length + rows.length > 400) throw new Error('画布最多支持 400 个节点，请减少所选条目。')
    const visible = interactionNodes()
    const left = visible.length ? Math.max(...visible.map(n => n.x + NODE_SPECS[n.type].width)) + 80 : 0
    const nodes = rows.map((draft,i) => ({ ...createNode(draft.type, left + (i % 3)*360, Math.floor(i/3)*480, draft.name, draft.data), layout_group: scope }))
    await api.validateCanvas(project.id, {version:1, ...before, nodes:[...before.nodes, ...nodes], viewport:viewRef.current})
    if (!current()) return
    if (docRef.current !== before) throw new Error('画布已更新，请再次确认导入。')
    mutate(d => ({...d, nodes:[...d.nodes,...nodes]}))
    const ids = new Set(nodes.map(n => n.id))
    setSelection(ids); fit(ids,nodes); toast(`已导入 ${nodes.length} 个条目`)
  }
  function addFrame(x: number, y: number) {
    const node = { ...createNode('note', x, y, '注释框'), layout_group: scope, frame: { width: 600, height: 360, color: 'amber' as const } }
    mutate(d => ({ ...d, nodes: [...d.nodes, node] }))
    setSelection(new Set([node.id])); setSelectedEdge(null); setPanel('inspect')
  }
  function link(from: string, to: string) {
    const ids = new Set(interactionNodes().map(n => n.id))
    if (!ids.has(from) || !ids.has(to)) return
    const error = connectionError(docRef.current.nodes, docRef.current.edges, from, to, edgeKindRef.current)
    if (error) { if (error !== '已经连接') toast(error); return }
    mutate(d => ({ ...d, edges: [...d.edges, { id: newId('e'), from, to, kind: edgeKindRef.current }] }))
  }

  return {
    removeNodes, removeSelection, copySelection, paste, enterGroup, insertSubgraph, rootViewport,
    organizeAll, organizeSelection, align, groupSelection, createSelectionGroup, collapseSelection, nudge,
    templateStore, assetName, setAssetName, saveSelectionAsset, downloadSelection, downloadingSelection,
    addNode, addAtCenter, addFrame, insertRule, importOffice, link,
  }
}
