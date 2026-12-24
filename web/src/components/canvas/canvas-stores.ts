import type { SetStateAction } from 'react'
import { createStore } from 'zustand/vanilla'
import type { GraphView, PathDirection } from '../../canvas-graph'
import { refreshRuleReferences, type CanvasFilter } from '../../canvas-workbench'
import type { CanvasDoc, CanvasViewport } from '../../types'

export type CanvasDocument = Pick<CanvasDoc, 'nodes' | 'edges' | 'removed' | 'game_source_revision'>
export type CanvasNotice = { text: string; run?: boolean; extract?: boolean; retry?: string[] } | null
export const MINIMAP_KEY = 'ruojing.canvasMinimap'
export const COMPACT_KEY = 'ruojing.canvasCompact'

const nextValue = <T,>(current: T, next: SetStateAction<T>): T => typeof next === 'function' ? (next as (value: T) => T)(current) : next

export type DocumentState = {
  doc: CanvasDocument
  viewport: CanvasViewport
  selection: Set<string>
  selectedEdge: string | null
  setDocState: (doc: CanvasDocument) => void
  setViewport: (value: SetStateAction<CanvasViewport>) => void
  setSelection: (value: SetStateAction<Set<string>>) => void
  setSelectedEdge: (id: SetStateAction<string | null>) => void
}

export function createCanvasDocumentStore(initial: CanvasDoc) {
  return createStore<DocumentState>()(set => ({
    doc: { nodes: refreshRuleReferences(initial.nodes), edges: initial.edges, removed: initial.removed,
      game_source_revision: initial.game_source_revision },
    viewport: initial.viewport?.zoom ? initial.viewport : { x: 0, y: 0, zoom: 1 },
    selection: new Set(), selectedEdge: null,
    setDocState: doc => set({ doc }),
    setViewport: next => set(s => ({ viewport: nextValue(s.viewport, next) })),
    setSelection: next => set(s => ({ selection: nextValue(s.selection, next) })),
    setSelectedEdge: next => set(s => ({ selectedEdge: nextValue(s.selectedEdge, next) })),
  }))
}

type Panel = 'sync' | 'preview' | 'inspect'
type EdgeKind = 'influence' | 'dependency'
export type ViewState = {
  focusMode: boolean
  sideVisibility: 'auto' | 'open' | 'closed'
  panel: Panel
  libraryOpen: boolean
  mobileLibrary: boolean
  minimap: boolean
  compact: boolean
  query: string
  filter: CanvasFilter
  edgeKind: EdgeKind
  graphView: GraphView
  pathDirection: PathDirection
  scope: string | null
  setFocusMode: (focusMode: boolean) => void
  toggleFocusMode: () => void
  openPanel: (panel: Panel) => void
  setPanel: (next: SetStateAction<Panel>) => void
  setSideVisibility: (sideVisibility: ViewState['sideVisibility']) => void
  setLibraryOpen: (next: SetStateAction<boolean>) => void
  setMobileLibrary: (next: SetStateAction<boolean>) => void
  setMinimap: (next: SetStateAction<boolean>) => void
  setCompact: (next: SetStateAction<boolean>) => void
  setQuery: (query: string) => void
  setFilter: (filter: CanvasFilter) => void
  setEdgeKind: (edgeKind: EdgeKind) => void
  setGraphView: (graphView: GraphView) => void
  setPathDirection: (pathDirection: PathDirection) => void
  setScope: (next: SetStateAction<string | null>) => void
}

export function createCanvasViewStore(storage: Pick<Storage, 'getItem'>) {
  return createStore<ViewState>()(set => ({
    focusMode: false, sideVisibility: 'auto', panel: 'inspect',
    libraryOpen: true, mobileLibrary: false, query: '', filter: 'all',
    minimap: storage.getItem(MINIMAP_KEY) !== 'off',
    compact: storage.getItem(COMPACT_KEY) !== 'off',
    edgeKind: 'influence', graphView: 'all', pathDirection: 'off', scope: null,
    setFocusMode: focusMode => set({ focusMode }),
    toggleFocusMode: () => set(s => ({ focusMode: !s.focusMode, mobileLibrary: false })),
    openPanel: panel => set({ panel, sideVisibility: 'open' }),
    setPanel: next => set(s => ({ panel: nextValue(s.panel, next) })),
    setSideVisibility: sideVisibility => set({ sideVisibility }),
    setLibraryOpen: next => set(s => ({ libraryOpen: nextValue(s.libraryOpen, next) })),
    setMobileLibrary: next => set(s => ({ mobileLibrary: nextValue(s.mobileLibrary, next) })),
    setMinimap: next => set(s => ({ minimap: nextValue(s.minimap, next) })),
    setCompact: next => set(s => ({ compact: nextValue(s.compact, next) })),
    setQuery: query => set({ query }),
    setFilter: filter => set({ filter }),
    setEdgeKind: edgeKind => set({ edgeKind }),
    setGraphView: graphView => set(s => ({
      graphView, edgeKind: graphView === 'influence' || graphView === 'dependency' ? graphView : s.edgeKind,
    })),
    setPathDirection: pathDirection => set({ pathDirection }),
    setScope: next => set(s => ({ scope: nextValue(s.scope, next) })),
  }))
}
