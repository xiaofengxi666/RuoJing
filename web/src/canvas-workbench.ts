import { createNode, hasItems, newId, nodeSummary, NODE_SPECS, estimateHeight, intersects, pendingChanges } from './canvas.ts'
import { mergeValues, same, type MergeChoices, type MergeConflict } from './canvas-reliability.ts'
import type { CanvasDoc, CanvasDraftNode, CanvasExtract, CanvasNode, CanvasRuleStructure, CanvasViewport, Run } from './types.ts'
import type { Rect } from './canvas.ts'

export const EVENT_LABELS = { custom: '自定义事件', start: '游戏开始', collision: '碰撞', timer: '计时触发', input: '玩家输入' }
export const ACTION_LABELS = { custom: '自定义动作', set: '设置数值', add: '增减数值', spawn: '生成对象', destroy: '移除对象', notify: '显示提示' }
export function ruleStructure(when: string, then: string): CanvasRuleStructure {
  return { event: { kind: 'custom', subject: '', detail: when }, match: 'all', conditions: [], actions: [{ id: newId('a'), kind: 'custom', target: '', value: then }] }
}
export function ruleText(structure: CanvasRuleStructure) {
  const e = structure.event
  const event = [e.kind === 'custom' ? '' : EVENT_LABELS[e.kind], e.subject, e.detail].filter(Boolean).join(' · ')
  const conditions = structure.conditions.map(c => `${c.field} ${c.operator} ${c.value}`).join(structure.match === 'all' ? ' 且 ' : ' 或 ')
  const then = structure.actions.map(a => [a.kind === 'custom' ? '' : ACTION_LABELS[a.kind], a.target, a.value].filter(Boolean).join(' · ')).join('；')
  return { when: (event + (conditions ? `；满足${structure.match === 'all' ? '全部' : '任一'}条件：${conditions}` : '')).slice(0, 600), then: then.slice(0, 1200) }
}

const itemKey = (item: { key: string; binding?: { file: string; anchor: string } | null }) =>
  item.binding ? `${item.binding.file}:${item.key || item.binding.anchor.replace(/(?:-?\d+(?:\.\d+)?|true|false)\s*$/i, '#')}` : `key:${item.key}`
const sourceKey = (node: CanvasDraftNode) => node.type === 'game' ? 'game' : `${node.type}:${node.name}:` + ('items' in node.data ? [...new Set(node.data.items.map(i => i.binding?.file).filter(Boolean))].sort().join('|') : '')

/** Conservative source refresh: never delete absent nodes/items or overwrite unrelated local fields. */
export function mergeExtraction(current: CanvasDoc, extraction: CanvasExtract, choices: MergeChoices = {}) {
  const nodes = [...current.nodes], edges = [...current.edges], conflicts: MergeConflict[] = []
  const matched = new Set<string>(), mapping = new Map<number, string>(), added: string[] = [], updated: string[] = []
  const right = Math.max(0, ...nodes.map(n => n.x + NODE_SPECS[n.type].width)) + (nodes.length ? 120 : 0)
  extraction.nodes.forEach((draft, index) => {
    const key = sourceKey(draft).slice(0, 300)
    let candidates = nodes.filter(n => n.type === draft.type && !matched.has(n.id) && n.source_key === key)
    if (!candidates.length && 'items' in draft.data) {
      const keys = new Set(draft.data.items.filter(i => i.binding).map(itemKey))
      candidates = nodes.filter(n => n.type === draft.type && !matched.has(n.id) && hasItems(n) && n.data.items.some(i => i.binding && keys.has(itemKey(i))))
    }
    if (!candidates.length && draft.type === 'game') candidates = nodes.filter(n => n.type === 'game' && !!n.synced)
    if (!candidates.length) candidates = nodes.filter(n => n.type === draft.type && n.name === draft.name && !!n.synced && !n.source_key && !matched.has(n.id))
    const old = candidates.length === 1 ? candidates[0] : undefined
    if (!old) {
      // Do not resurrect a deliberately deleted source node.
      if (current.removed.some(r => r.type === draft.type && r.name === draft.name)) return
      const node = createNode(draft.type, right + Math.floor(added.length / 6) * 370, (added.length % 6) * 550, draft.name, draft.data)
      node.synced = structuredClone(node.data) as typeof node.synced; node.source_key = key
      nodes.push(node); added.push(node.id); mapping.set(index, node.id); matched.add(node.id)
      return
    }
    const baseline = structuredClone(old.synced ?? old.data)
    const incoming = structuredClone(draft.data)
    if ('items' in incoming && 'items' in baseline) {
      incoming.items = incoming.items.map(item => {
        const previous = baseline.items.filter(i => itemKey(i) === itemKey(item) && (item.binding || item.key))
        return { ...item, id: previous.length === 1 ? previous[0].id : newId('i') }
      })
      // Extraction can omit fields; absence is not an instruction to delete them.
      incoming.items.push(...baseline.items.filter(i => !incoming.items.some(v => v.id === i.id)))
    }
    const result = mergeValues(baseline, old.data, incoming, choices, `${old.id}.data`)
    // A text-only extraction cannot prove that a structured rule has been removed.
    // Keep the expression, or ask the creator to choose the complete rule to avoid
    // mixing source prose with an unrelated executable expression.
    if (old.type === 'rule' && old.data.structure && 'when' in incoming && !incoming.structure) {
      const unchanged = 'when' in baseline && baseline.when === incoming.when && baseline.then === incoming.then && baseline.enabled === incoming.enabled
      if (unchanged) {
        if ('structure' in baseline) incoming.structure = baseline.structure
        result.value = structuredClone(old.data)
        result.conflicts = []
      } else {
        const path = `${old.id}.data`
        result.conflicts = [{ path, base: baseline, local: old.data, incoming }]
        result.value = structuredClone(choices[path] === 'incoming' ? incoming : old.data)
      }
    }
    conflicts.push(...result.conflicts)
    const next = { ...old, data: result.value, synced: incoming, source_key: key } as CanvasNode
    nodes[nodes.findIndex(n => n.id === old.id)] = next
    if (!same(old.data, next.data) || !same(old.synced, next.synced)) updated.push(old.id)
    mapping.set(index, old.id); matched.add(old.id)
  })
  for (const [from, to] of extraction.edges) {
    const a = mapping.get(from), b = mapping.get(to)
    if (a && b && a !== b && !edges.some(e => e.from === a && e.to === b)) edges.push({ id: newId('e'), from: a, to: b, kind: 'influence' })
  }
  return { doc: { ...current, nodes, edges }, conflicts, added, updated, retained: current.nodes.filter(n => !matched.has(n.id)).length }
}

export type CanvasFilter = 'all' | 'pending' | 'running' | 'failed' | 'applied'
export function canvasStatus(node: CanvasNode, run?: string): Exclude<CanvasFilter, 'all'> {
  if (run && ['failed', 'incomplete', 'cancelled', 'skipped'].includes(run)) return 'failed'
  if (run && !['completed'].includes(run)) return 'running'
  return pendingChanges({ version: 1, nodes: [node], edges: [], removed: [] }).length ? 'pending' : 'applied'
}
export function findCanvasNodes(nodes: CanvasNode[], query: string, filter: CanvasFilter, runs: Record<string, string>) {
  const text = query.trim().toLocaleLowerCase()
  return nodes.filter(n => (!text || `${n.name} ${n.layout_group ?? ''} ${nodeSummary(n)}`.toLocaleLowerCase().includes(text)) && (filter === 'all' || canvasStatus(n, runs[n.id]) === filter))
}
export function viewportNodes(nodes: CanvasNode[], viewport: CanvasViewport, stage: { w: number; h: number }, sizes: Record<string, number>, keep = new Set<string>()) {
  if (nodes.length < 80 || !stage.w || !stage.h) return nodes
  const margin = 200 / viewport.zoom
  const view: Rect = { x: -viewport.x / viewport.zoom - margin, y: -viewport.y / viewport.zoom - margin,
    w: stage.w / viewport.zoom + margin * 2, h: stage.h / viewport.zoom + margin * 2 }
  return nodes.filter(n => keep.has(n.id) || intersects({ x: n.x, y: n.y, w: NODE_SPECS[n.type].width, h: sizes[n.id] || estimateHeight(n) }, view))
}

export type CanvasTemplate = { id: string; name: string; doc: CanvasDoc }
export function appendGraph(target: CanvasDoc, source: CanvasDoc, at: { x: number; y: number }): CanvasDoc {
  if (target.nodes.length + source.nodes.length > 400 || target.edges.length + source.edges.length > 1200) throw Error('超过画布上限：400 个节点 / 1200 条连线')
  const ids = new Map(source.nodes.map(n => [n.id, newId()]))
  const x = Math.min(0, ...source.nodes.map(n => n.x)), y = Math.min(0, ...source.nodes.map(n => n.y))
  const nodes = source.nodes.map(n => {
    const node = { ...structuredClone(n), id: ids.get(n.id)!, x: n.x - x + at.x, y: n.y - y + at.y,
      synced: null, source_key: null, evidence: null, group_collapsed: false } as CanvasNode
    if (hasItems(node)) node.data.items = node.data.items.map(i => ({ ...i, id: newId('i'), binding: null }))
    return node
  })
  return { ...target, nodes: [...target.nodes, ...nodes], edges: [...target.edges, ...source.edges.filter(e => ids.has(e.from) && ids.has(e.to)).map(e => ({ ...e, id: newId('e'), from: ids.get(e.from)!, to: ids.get(e.to)! }))] }
}

/** Verification is tied to evidence and the current source, never just a completed task. */
export function verificationState(run: Run, currentRevision: string, dirty: boolean): 'passed' | 'failed' | 'stale' | 'unverified' {
  const reports = run.tasks.filter(t => !t.superseded && (!run.final_playtest_id || t.id === run.final_playtest_id)).flatMap(t => t.experience ? [t.experience] : [])
  if (!reports.length) return 'unverified'
  if (dirty || reports.some(r => r.revision !== currentRevision)) return 'stale'
  const qa = run.tasks.find(t => t.id === run.final_qa_id && !t.superseded)?.qa
  if (qa && (!qa.passed || qa.issues?.some(i => ['blocker','major'].includes(i.severity)) || qa.acceptance_results?.some(r => r.status === 'failed'))) return 'failed'
  if (qa?.acceptance_results?.some(r => r.revision !== currentRevision)) return 'stale'
  if (reports.some(r => !r.passed || r.evidence.some(e => !e.ok || e.errors.length))) return 'failed'
  return run.status === 'completed' && !!qa && !qa.acceptance_results?.some(r => r.status === 'unverified') && reports.every(r => !r.unverified.length && r.evidence.length > 0 && r.evidence.every(e => e.revision === currentRevision)) ? 'passed' : 'unverified'
}
