import { useEffect, useMemo, useRef } from 'react'
import { findCanvasNodes } from '../../canvas-workbench'
import type { CanvasNode } from '../../types'
import type { DocumentState, ViewState } from './canvas-stores'

/** Selection, visibility and drag hit testing must all use the same filtered graph. */
export function useCanvasScope(document: DocumentState, view: ViewState, nodeRun: Record<string, string>) {
  const { doc, viewport, selection, setSelection, setSelectedEdge } = document
  const { query, scope, filter } = view
  const docRef = useRef(doc), viewRef = useRef(viewport), selRef = useRef(selection)
  docRef.current = doc; viewRef.current = viewport; selRef.current = selection
  const interactionFilter = useRef({ scope, query, filter, nodeRun })
  interactionFilter.current = { scope, query, filter, nodeRun }
  function interactionNodes() {
    const current = interactionFilter.current
    return findCanvasNodes(docRef.current.nodes.filter(n => !current.scope || n.layout_group === current.scope), current.query, current.filter, current.nodeRun)
  }
  function interactionGraph() {
    const nodes = interactionNodes(), ids = new Set(nodes.map(n => n.id))
    return { nodes, edges: docRef.current.edges.filter(e => ids.has(e.from) && ids.has(e.to)) }
  }
  function selectedInScope() {
    return new Set(interactionNodes().filter(n => selRef.current.has(n.id)).map(n => n.id))
  }
  const matchingNodes = useMemo(() => findCanvasNodes(doc.nodes.filter(n => !scope || n.layout_group === scope), query, filter, nodeRun), [doc.nodes, query, filter, nodeRun, scope])
  const selectedNodes = matchingNodes.filter(n => selection.has(n.id))
  const aiNodes = selectedNodes.filter(n => n.type !== 'note')
  useEffect(() => {
    const ids = new Set(matchingNodes.map(n => n.id))
    setSelection(current => {
      const next = new Set([...current].filter(id => ids.has(id)))
      return next.size === current.size ? current : next
    })
    setSelectedEdge(current => doc.edges.some(e => e.id === current && ids.has(e.from) && ids.has(e.to)) ? current : null)
  }, [matchingNodes, doc.edges])
  const collapsedGroups = new Map<string, CanvasNode[]>()
  for (const node of matchingNodes) {
    const name = node.layout_group
    if (!name || !node.group_collapsed) continue
    const members = collapsedGroups.get(name)
    if (members) members.push(node)
    else collapsedGroups.set(name, [node])
  }
  const cardMemberIds = (card: HTMLElement) => collapsedGroups.get(card.dataset.group ?? '')?.map(n => n.id) ?? [card.dataset.node!]
  const groupedNodes = matchingNodes.filter(n => !n.layout_group || !n.group_collapsed || collapsedGroups.get(n.layout_group)?.[0].id === n.id)
  const representatives = new Map(matchingNodes.map(n => [n.id, n.layout_group && n.group_collapsed ? collapsedGroups.get(n.layout_group)![0] : n]))
  const selectedCards = new Set(selectedNodes.map(n => representatives.get(n.id)!))
  const expandedGroups = new Map<string, CanvasNode[]>()
  for (const node of groupedNodes) {
    const name = node.layout_group
    if (!name || node.group_collapsed || name === scope) continue
    const members = expandedGroups.get(name)
    if (members) members.push(node)
    else expandedGroups.set(name, [node])
  }
  const group = selectedNodes[0]?.layout_group
  const activeGroup = group && expandedGroups.has(group) && selectedNodes.every(n => n.layout_group === group)
    && selectedNodes.length === doc.nodes.filter(n => n.layout_group === group).length ? group : null

  return {
    docRef, viewRef, selRef, interactionNodes, interactionGraph, selectedInScope,
    matchingNodes, selectedNodes, aiNodes, collapsedGroups, groupedNodes, expandedGroups,
    cardMemberIds, representatives, selectedCards, activeGroup,
  }
}
