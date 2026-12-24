import { useCallback, useRef, useState } from 'react'
import { diffData, editSourceKey } from '../../canvas'
import type { CanvasEditSource, CanvasEditSources } from '../../canvas'
import { useCanvasPersistence } from './useCanvasPersistence'
import { refreshRuleReferences } from '../../canvas-workbench'
import { reconcilePortraits } from '../../canvas-design'
import type { CanvasDoc, CanvasNode, CanvasNodeData, CanvasNodeType } from '../../types'
import { useToast } from '../../ui'
import type { CanvasDocument as Doc, CanvasNotice, DocumentState } from './canvas-stores'
import type { useCanvasScope } from './useCanvasScope'
import type { useCanvasViewport } from './useCanvasViewport'
import type { useCanvasEdits } from './useCanvasEdits'

type Options = {
  pid: string
  initial: CanvasDoc
  revision: string | null
  document: DocumentState
  graph: Pick<ReturnType<typeof useCanvasScope>, 'docRef' | 'viewRef'>
  edits: Pick<ReturnType<typeof useCanvasEdits>, 'editSourcesRef' | 'updateEditSources'>
  lastFit: ReturnType<typeof useCanvasViewport>['lastFit']
  isDragging: () => boolean
  setNotice: (notice: CanvasNotice) => void
}

export function useCanvasHistory({ pid, initial, revision, document, graph, edits, lastFit, isDragging, setNotice }: Options) {
  const toast = useToast()
  const { doc, viewport, setDocState, setViewport } = document
  const { docRef, viewRef } = graph
  const { editSourcesRef, updateEditSources } = edits
  const [, setTick] = useState(0)
  const history = useRef<{
    past: { doc: Doc; sources: CanvasEditSources; key?: string; at: number }[]
    future: { doc: Doc; sources: CanvasEditSources }[]
  }>({ past: [], future: [] })
  const fullDoc = useCallback((): CanvasDoc => ({ version: 1, ...docRef.current, viewport: viewRef.current }), [])
  const persistence = useCanvasPersistence({
    pid, initial, revision, doc, viewport, readDocument: fullDoc, isDragging,
    onMerged: mergedDoc => {
      setDoc(mergedDoc, false)
      viewRef.current = mergedDoc.viewport ?? { x: 0, y: 0, zoom: 1 }
      setViewport(viewRef.current)
      clearHistory()
    },
    onMergeError: text => setNotice({ text }),
  })
  // 文档与撤销
  const { saver, recovering } = persistence
  function clearHistory() {
    history.current = { past: [], future: [] }
    setTick(t => t + 1)
  }
  function remember(before: Doc, key?: string) {
    const h = history.current
    const last = h.past.at(-1)
    // 连续输入同一字段合并为一步撤销。
    if (key && last?.key === key && Date.now() - last.at < 1200) { last.at = Date.now(); return }
    h.past.push({ doc: before, sources: editSourcesRef.current, key, at: Date.now() })
    if (h.past.length > 120) h.past.shift()
    h.future = []
    setTick(t => t + 1)
  }
  function setDoc(next: Doc, persist = true) {
    if (next.nodes !== docRef.current.nodes) lastFit.current = null
    docRef.current = next; setDocState(next)
    if (persist && !recovering.current) saver.update({ version: 1, ...next, viewport: viewRef.current })
  }
  function mutate(fn: (d: Doc) => Doc, key?: string) {
    const before = docRef.current
    let next = fn(before)
    if (next === before) return
    next = reconcilePortraits(before, next)
    const refreshed = refreshRuleReferences(next.nodes)
    if (refreshed !== next.nodes) next = { ...next, nodes: refreshed }
    if (next.nodes.length > 400 || next.edges.length > 1200) { toast('画布最多支持 400 个节点、1200 条连线'); return }
    remember(before, key)
    setDoc(next)
  }
  function undo() {
    const h = history.current, last = h.past.pop()
    if (!last) return
    h.future.push({ doc: docRef.current, sources: editSourcesRef.current })
    setDoc({ ...last.doc, game_source_revision: docRef.current.game_source_revision })
    updateEditSources(last.sources)
    setTick(t => t + 1)
  }
  function redo() {
    const h = history.current, next = h.future.pop()
    if (!next) return
    h.past.push({ doc: docRef.current, sources: editSourcesRef.current, at: 0 })
    setDoc({ ...next.doc, game_source_revision: docRef.current.game_source_revision })
    updateEditSources(next.sources)
    setTick(t => t + 1)
  }
  const updateNode = useCallback((id: string, patch: Partial<CanvasNodeData[CanvasNodeType]>, key?: string, source: CanvasEditSource = 'user') => {
    const node = docRef.current.nodes.find(candidate => candidate.id === id)
    let nextSources: CanvasEditSources | null = null
    if (node) {
      const nextData = { ...node.data, ...patch } as CanvasNode['data']
      const changed = diffData(node.data, nextData).map(editSourceKey)
      const pending = (node.synced ? diffData(node.synced, nextData) : diffData(node.data, nextData)).map(editSourceKey)
      if (changed.length) nextSources = ((current: CanvasEditSources) => {
        const fields = { ...(current[id] ?? {}) }
        const pendingKeys = new Set(pending)
        for (const field of changed) {
          if (pendingKeys.has(field)) fields[field] = source
          else delete fields[field]
        }
        const next = { ...current }
        if (Object.keys(fields).length) next[id] = fields
        else delete next[id]
        return next
      })(editSourcesRef.current)
    }
    mutate(d => ({ ...d, nodes: d.nodes.map(n => n.id === id ? { ...n, data: { ...n.data, ...patch } } as CanvasNode : n) }), key ? `${id}:${key}` : undefined)
    if (nextSources) updateEditSources(nextSources)
  }, [])
  function editNode(id: string, fn: (node: CanvasNode) => CanvasNode) { mutate(d => ({ ...d, nodes: d.nodes.map(n => n.id === id ? fn(n) : n) }), `inspect:${id}`) }
  const canUndo = history.current.past.length > 0, canRedo = history.current.future.length > 0

  return {
    ...persistence, canUndo, canRedo, undo, redo, remember, clearHistory,
    fullDoc, setDoc, mutate, updateNode, editNode,
  }
}
