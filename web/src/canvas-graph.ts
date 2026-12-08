import { edgePath, inputAnchor, nodeSummary, outputAnchor } from './canvas.ts'
import { resolveReference, ruleReferences } from './canvas-rules.ts'
import type { CanvasDoc, CanvasEdge, CanvasNode } from './types.ts'

export type GraphView = 'all' | 'influence' | 'dependency' | 'story'
export type PathDirection = 'off' | 'upstream' | 'downstream' | 'both'
type StoryEdge = Omit<CanvasEdge, 'kind'> & { kind: 'story' }
type GraphEdge = CanvasEdge | StoryEdge
export const edgeInView = (edge: GraphEdge, view: GraphView) =>
  view === 'all' || edge.kind === view || (view !== 'story' && (edge.kind ?? 'legacy') === 'legacy')

/** The quest list owns story order. These edges are display-only. */
export function storyEdges(nodes: CanvasNode[]): StoryEdge[] {
  const quests = nodes.filter(node => node.type === 'rule' && node.data.quest)
  const ids = new Set(quests.map(node => node.id))
  return quests.flatMap(node => node.type === 'rule' && node.data.quest
    ? node.data.quest.next.filter(to => ids.has(to)).map(to => ({ id: `story:${node.id}:${to}`, from: node.id, to, kind: 'story' as const }))
    : [])
}

/** Reference links affect design impact, never task scheduling or saved edges. */
export function referenceEdges(nodes: CanvasNode[]): CanvasEdge[] {
  return nodes.flatMap(n => n.type === 'rule' && n.data.structure && n.data.enabled ? [...new Set(ruleReferences(n.data.structure).map(r => r.node_id))].map(from => ({ id: `ref:${from}:${n.id}`, from, to:n.id, kind:'influence' as const })) : [])
}

/** Directional traversal, including cycles, visits each node once per direction. */
export function relatedPath(edges: GraphEdge[], seeds: Set<string>, direction: PathDirection, view: GraphView = 'all') {
  const nodes = new Set(seeds), links = new Set<string>()
  for (const backwards of direction === 'both' ? [true, false] : direction === 'off' ? [] : [direction === 'upstream']) {
    const adjacency = new Map<string, GraphEdge[]>()
    for (const e of edges.filter(e => edgeInView(e, view))) {
      const key = backwards ? e.to : e.from
      adjacency.set(key, [...(adjacency.get(key) ?? []), e])
    }
    const seen = new Set(seeds), queue = [...seeds]
    for (let i = 0; i < queue.length; i++) for (const e of adjacency.get(queue[i]) ?? []) {
      const id = backwards ? e.from : e.to
      links.add(e.id); nodes.add(id)
      if (!seen.has(id)) { seen.add(id); queue.push(id) }
    }
  }
  return { nodes, edges: links }
}

export function routedPath(edge: GraphEdge, from: CanvasNode, to: CanvasNode) {
  const points = [outputAnchor(from), ...(edge.points ?? []), inputAnchor(to)]
  return points.slice(1).map((p, i) => {
    const segment = edgePath(points[i].x, points[i].y, p.x, p.y)
    return i ? segment.replace(/^M[^C]+/, '') : segment
  }).join(' ')
}

export function moveRoutePoints(edges: CanvasEdge[], before: CanvasEdge[], moved: Record<string, { x: number; y: number }>, dx: number, dy: number) {
  if (!edges.some(e => moved[e.from] && moved[e.to] && e.points?.length)) return edges
  const originals = new Map(before.map(e => [e.id, e.points]))
  return edges.map(e => {
    const points = originals.get(e.id)
    return moved[e.from] && moved[e.to] && points?.length ? { ...e, points: points.map(p => ({ x: Math.round(p.x + dx), y: Math.round(p.y + dy) })) } : e
  })
}

/** Priority context is bounded on whole lines, with explicit omission reporting. */
export function canvasAIContext(doc: CanvasDoc, selected: Set<string>, limit = 6000) {
  const relevant = relatedPath([...doc.edges, ...referenceEdges(doc.nodes)], selected, 'both').nodes
  const labels = new Map(doc.nodes.map(n => [n.id, n.name]))
  const lines = ['关系使用稳定 ID。玩法影响说明设计关系；任务依赖才控制专家执行先后。引用必须保留 node_id / item_id，不得按名称猜测。']
  const edges = selected.size
    ? doc.edges.filter(e => relevant.has(e.from) || relevant.has(e.to)).sort((a, b) => Number(selected.has(b.from) || selected.has(b.to)) - Number(selected.has(a.from) || selected.has(a.to)))
    : doc.edges
  const edgeLines = edges.map(e => `${e.kind ?? 'legacy'}: ${e.from}「${labels.get(e.from) ?? '缺失'}」 → ${e.to}「${labels.get(e.to) ?? '缺失'}」`)
  if (selected.size) lines.push(...edgeLines)
  const referenceLines: string[] = []
  for (const n of doc.nodes.filter(n => relevant.has(n.id))) if (n.type === 'rule' && n.data.structure) for (const r of ruleReferences(n.data.structure)) {
    const target = resolveReference(doc.nodes, r)
    referenceLines.push(`引用 ${n.id} → ${JSON.stringify(r)}：${target?.label ?? '缺失引用'}${target?.item ? ` [${target.item.kind}] = ${String(target.item.value)}` : ''}`)
    relevant.add(r.node_id)
  }
  for (const n of doc.nodes) {
    if (n.type === 'entity' && n.data.character) for (const r of n.data.character.relations) {
      if (selected.has(n.id) || selected.has(r.target)) referenceLines.push(`人物：${n.name} → ${labels.get(r.target) ?? r.target}（${r.label}）`)
    }
    if (n.type === 'rule' && n.data.quest) for (const target of n.data.quest.next) {
      if (selected.has(n.id) || selected.has(target)) referenceLines.push(`后续剧情：${n.name} → ${labels.get(target) ?? target}`)
    }
  }
  lines.splice(1, 0, ...referenceLines)
  lines.push(...doc.nodes.filter(n => n.type !== 'note' && !selected.has(n.id)).sort((a,b) => Number(relevant.has(b.id)) - Number(relevant.has(a.id))).map(n => `[id=${n.id}] ${nodeSummary(n)}`))
  if (!selected.size) lines.push(...edgeLines)
  let result = '', omitted = 0
  for (const line of lines) {
    if (result.length + line.length + 80 <= limit) result += line + '\n'
    else omitted++
  }
  return result + (omitted ? `（另有 ${omitted} 项上下文未包含，请勿推断省略项的关系。）` : '')
}
