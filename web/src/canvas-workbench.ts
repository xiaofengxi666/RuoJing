import { createNode, defaultData, hasItems, isGenerationNode, newId, nodeSummary, NODE_SPECS, estimateHeight, intersects, organize, pendingChanges } from './canvas.ts'
import { mergeValues, same, type MergeChoices, type MergeConflict } from './canvas-reliability.ts'
import type { CanvasItem, CanvasDoc, CanvasDraftNode, CanvasExtract, CanvasNode, CanvasReference, CanvasRuleStructure, CanvasViewport, Run } from './types.ts'
import type { Rect } from './canvas.ts'
import { remapDesign } from './canvas-design.ts'
import { remapRuntime, resolveReference, resolveRule, runtimeReferences } from './canvas-rules.ts'

export const EVENT_LABELS = { custom: '自定义事件', start: '游戏开始', collision: '碰撞', timer: '计时触发', input: '玩家输入' }
export const ACTION_LABELS = { custom: '自定义动作', set: '设置数值', add: '增减数值', spawn: '生成对象', destroy: '移除对象', notify: '显示提示', chain: '执行规则' }
export function ruleStructure(when: string, then: string): CanvasRuleStructure {
  return { event: { kind: 'custom', subject: '', detail: when }, match: 'all', conditions: [], actions: [{ id: newId('a'), kind: 'custom', target: '', value: then }] }
}
export function ruleText(structure: CanvasRuleStructure, nodes?: CanvasNode[]) {
  if (nodes) structure = resolveRule(structure, nodes)
  const e = structure.event
  const event = [e.kind === 'custom' ? '' : EVENT_LABELS[e.kind], e.subject, e.detail].filter(Boolean).join(' · ')
  const conditions = structure.conditions.map(c => `${c.field} ${c.operator} ${c.value}`).join(structure.match === 'all' ? ' 且 ' : ' 或 ')
  const describe = (actions: CanvasRuleStructure['actions']) => actions.map(a => [a.delay_ms && ('等待 ' + a.delay_ms + ' ms'), a.kind === 'custom' ? '' : ACTION_LABELS[a.kind], a.target, a.value].filter(Boolean).join(' · ')).join('；')
  const then = describe(structure.actions) + (structure.else_actions?.length ? '；否则：' + describe(structure.else_actions) : '')
  return { when: (event + (conditions ? `；满足${structure.match === 'all' ? '全部' : '任一'}条件：${conditions}` : '')).slice(0, 600), then: then.slice(0, 1200) }
}

/** Refresh current display text only; the last applied snapshot remains historical. */
export function refreshRuleReferences(nodes: CanvasNode[]) {
  let changed = false
  const next = nodes.map(n => {
    if (n.type !== 'rule' || !n.data.structure || !runtimeReferences(n).length) return n
    const structure = resolveRule(n.data.structure, nodes)
    const data = { ...n.data, structure, ...ruleText(structure) }
    if (same(data, n.data)) return n
    changed = true
    return { ...n, data }
  })
  return changed ? next : nodes
}

function itemKey(item: Pick<CanvasItem, 'key' | 'binding'>) {
  const { binding } = item
  if (!binding) return `key:${item.key}`
  if ('target' in binding) return `dsl:${binding.target}`
  if ('parameter' in binding) return `${binding.file}:${binding.parameter}`
  return `${binding.file}:${item.key || binding.anchor.replace(/(?:-?\d+(?:\.\d+)?|true|false)\s*$/i, '#')}`
}
const sourceFile = (key?: string | null) => key?.match(/^(?:json|code):([^:]+):/)?.[1]
function sourceKey(node: CanvasDraftNode) {
  if (node.source_key) return node.source_key
  if (node.type === 'game') return 'game'
  const files = 'items' in node.data ? node.data.items.map(i => i.binding?.file).filter(Boolean) : []
  return `${node.type}:${node.name}:${[...new Set(files)].sort().join('|')}`.slice(0, 300)
}

function obsoleteDependencyNodes(doc: CanvasDoc, directories: string[]) {
  const byId = new Map(doc.nodes.map(node => [node.id, node]))
  const referenced = new Set(doc.nodes.flatMap(runtimeReferences))
  return doc.nodes.filter(node => {
    if (node.type !== 'params' || !node.synced || !same(node.data, node.synced) || node.exec || node.evidence ||
      node.layout_group || referenced.has(node.id) || !node.data.items.length) return false
    const file = node.data.items[0].binding?.file
    if (!file || node.name !== file.split('/').at(-1)?.slice(0, 40) ||
      node.source_key !== `params:${node.name}:${file}`.slice(0, 300)) return false
    if (!file.toLowerCase().split('/').slice(0, -1).some(part => directories.includes(part)) ||
      !node.data.items.every(item => item.binding?.file === file)) return false
    const links = doc.edges.filter(edge => edge.from === node.id || edge.to === node.id)
    return links.length <= 1 && links.every(edge => edge.from === node.id && byId.get(edge.to)?.type === 'game' &&
      (edge.kind === 'influence' || edge.kind === 'legacy') && !edge.points?.length)
  })
}

/** Refresh known source data without treating an absent object as a deletion. */
export function mergeExtraction(current: CanvasDoc, extraction: CanvasExtract, choices: MergeChoices = {}, projectBrief?: string, cleanDependencies = true) {
  const obsolete = extraction.dependency_dirs?.length ? obsoleteDependencyNodes(current, extraction.dependency_dirs) : []
  const cleaned = new Set(cleanDependencies ? obsolete.map(node => node.id) : [])
  const existing = current.nodes.filter(node => !cleaned.has(node.id))
  const nodes = [...existing], edges = current.edges.filter(edge => !cleaned.has(edge.from) && !cleaned.has(edge.to))
  const conflicts: MergeConflict[] = []
  const matched = new Set<string>(), mapping = new Map<number, string>(), added: string[] = [], updated: string[] = []
  const requestedKeys = new Set(extraction.nodes.map(sourceKey))
  const right = Math.max(0, ...nodes.map(n => n.x + NODE_SPECS[n.type].width)) + (nodes.length ? 120 : 0)
  const top = nodes.find(n => n.type === 'game')?.y ?? Math.min(0, ...nodes.map(n => n.y))
  const columns = Math.min(5, Math.max(1, Math.ceil(Math.sqrt(extraction.nodes.length))))
  const nextY = Array<number>(columns).fill(top)
  extraction.nodes.forEach((draft, index) => {
    const key = sourceKey(draft)
    const available = existing.filter(n => n.type === draft.type && !matched.has(n.id))
    let candidates = available.filter(n => n.id === draft.id)
    if (!candidates.length) candidates = available.filter(n => n.source_key === key)
    // An earlier new row can share a bound field (e.g. hp) with a later, already matched source identity.
    const unmatched = available.filter(n => !n.source_key || !requestedKeys.has(n.source_key))
    if (!candidates.length && 'items' in draft.data) {
      const keys = new Set(draft.data.items.filter(i => i.binding).map(itemKey))
      candidates = unmatched.filter(n => hasItems(n) && n.data.items.some(i => i.binding && keys.has(itemKey(i)))
        && (!draft.source_key?.startsWith('json:') || !n.source_key?.startsWith('json:')))
    }
    if (!candidates.length && draft.type === 'game') candidates = unmatched.filter(n => !!n.synced || projectBrief !== undefined)
    const file = sourceFile(draft.source_key)
    if (!candidates.length) candidates = unmatched.filter(n => n.name === draft.name
      && (projectBrief !== undefined || (!!n.synced && (!n.source_key || (file && file === sourceFile(n.source_key))))))
    const old = candidates.length === 1 ? candidates[0] : undefined
    if (!old) {
      // Do not resurrect a deliberately deleted source node.
      if (current.removed.some(r => (draft.id && r.id === draft.id) || (r.type === draft.type && r.name === draft.name))) return
      const column = added.length % columns
      const node = createNode(draft.type, right + column * 370, nextY[column], draft.name, draft.data)
      nextY[column] += estimateHeight(node) + 56
      if (draft.id && !nodes.some(n => n.id === draft.id)) node.id = draft.id
      node.synced = structuredClone(node.data) as typeof node.synced; node.source_key = key
      nodes.push(node); added.push(node.id); mapping.set(index, node.id); matched.add(node.id)
      return
    }
    // Before the first source read, the project brief and any edits are local design input.
    const initialGame = defaultData('game')
    if (projectBrief !== undefined && old.source_key === 'game') initialGame.summary = Array.from(projectBrief.trim()).slice(0, 2000).join('')
    const baseline = structuredClone(old.synced ?? (old.type === 'game' ? initialGame : defaultData(old.type)))
    const incoming = { ...structuredClone(baseline), ...structuredClone(draft.data) }
    if ('when' in incoming && !('structure' in draft.data)) delete incoming.structure
    if ('items' in incoming && 'items' in baseline) {
      incoming.items = incoming.items.map(item => {
        const previous = baseline.items.filter(i => itemKey(i) === itemKey(item) && (item.binding || item.key))
        if (previous.length === 1) return { ...item, id: previous[0].id }
        if (item.key && old.source_key === key && file) {
          const previousField = baseline.items.filter(i => i.key === item.key && (!item.binding || !i.binding))
          if (previousField.length === 1) return { ...item, id: previousField[0].id }
        }
        if (!old.synced && hasItems(old) && item.key) {
          const manual = old.data.items.filter(i => i.key === item.key)
          if (manual.length === 1) return { ...item, id: manual[0].id }
        }
        const preferred = item.id
        const used = baseline.items.some(i => i.id === preferred) || ('items' in old.data && old.data.items.some(i => i.id === preferred))
        return { ...item, id: used ? newId('i') : preferred }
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
    const replaceFilename = old.type === 'params' && /\.(?:[cm]?js|tsx?|gd)$/i.test(old.name) && old.source_key?.startsWith(`params:${old.name}:`)
    const next = { ...old, name: replaceFilename ? draft.name : old.name, data: result.value, synced: incoming, source_key: key } as CanvasNode
    nodes[nodes.findIndex(n => n.id === old.id)] = next
    if (next.name !== old.name || !same(old.data, next.data) || !same(old.synced, next.synced)) updated.push(old.id)
    mapping.set(index, old.id); matched.add(old.id)
  })
  for (const [from, to] of extraction.edges) {
    const a = mapping.get(from), b = mapping.get(to)
    if (a && b && a !== b && !edges.some(e => e.from === a && e.to === b)) {
      const sourceId = extraction.source_revision && `ge_${extraction.source_revision.slice(0, 20)}_${from}_${to}`
      const id = sourceId && !edges.some(e => e.id === sourceId) ? sourceId : newId('e')
      edges.push({ id, from: a, to: b, kind: 'influence' })
    }
  }
  const doc = { ...current, nodes, edges }
  if (extraction.source_revision) doc.game_source_revision = extraction.source_revision
  const initialLayout = projectBrief !== undefined && !current.game_source_revision && !current.removed.length
    && current.nodes.every(n => n.type === 'game' && n.source_key === 'game' && !n.synced && !n.x && !n.y)
  if (initialLayout) {
    const positions = organize(nodes, edges, n => ({ w: NODE_SPECS[n.type].width, h: estimateHeight(n) }))
    doc.nodes = nodes.map(n => ({ ...n, ...positions[n.id] }))
    doc.viewport = null
  }
  return { doc, conflicts, added, updated, initialLayout, obsolete, cleaned: cleaned.size, retained: existing.filter(n => !matched.has(n.id)).length }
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
  return nodes.filter(n => keep.has(n.id) || intersects({ x: n.x, y: n.y, w: n.frame?.width ?? NODE_SPECS[n.type].width, h: n.frame ? estimateHeight(n) : sizes[n.id] || estimateHeight(n) }, view))
}

export type TemplateParameter = { label: string; ref: CanvasReference }
export type CanvasTemplate = { id: string; name: string; doc: CanvasDoc; parameters?: TemplateParameter[] }
export const parameterKey = (p: TemplateParameter) => `${p.ref.node_id}:${p.ref.item_id}`
export function templateParameters(doc: CanvasDoc, raw: unknown): TemplateParameter[] {
  if (!Array.isArray(raw)) return []
  const seen = new Set<string>()
  return raw.filter((p): p is TemplateParameter => {
    if (!p || typeof p.label !== 'string' || !p.label.trim() || p.label.length > 100 || typeof p.ref?.node_id !== 'string' || typeof p.ref?.item_id !== 'string') return false
    const key = parameterKey(p)
    if (seen.has(key) || !resolveReference(doc.nodes, p.ref)?.item) return false
    seen.add(key); return true
  }).slice(0, 20)
}
export function applyTemplateParameters(doc: CanvasDoc, parameters: TemplateParameter[], values: Record<string, string>): CanvasDoc {
  const next = structuredClone(doc)
  for (const p of templateParameters(doc, parameters)) {
    const item = resolveReference(next.nodes, p.ref)!.item!, raw = values[parameterKey(p)] ?? String(item.value)
    if (item.kind === 'number') {
      const value = Number(raw)
      if (!raw.trim() || !Number.isFinite(value) || item.min != null && value < item.min || item.max != null && value > item.max) throw Error(`${p.label}：请输入范围内的有效数字`)
      item.value = value
    } else if (item.kind === 'boolean') {
      if (!['true', 'false'].includes(raw)) throw Error(`${p.label}：请选择开启或关闭`)
      item.value = raw === 'true'
    } else {
      if (raw.length > 500) throw Error(`${p.label}：文字不能超过 500 字`)
      item.value = raw
    }
  }
  return next
}
export function appendGraph(target: CanvasDoc, source: CanvasDoc, at: { x: number; y: number }): CanvasDoc {
  if (target.nodes.length + source.nodes.length > 400 || target.edges.length + source.edges.length > 1200) throw Error('超过画布上限：400 个节点 / 1200 条连线')
  const ids = new Map(source.nodes.map(n => [n.id, newId()]))
  const itemIds = new Map(source.nodes.flatMap(n => hasItems(n) ? n.data.items.map(i => [`${n.id}:${i.id}`, newId('i')] as const) : []))
  const external = new Map([...new Set(source.nodes.flatMap(runtimeReferences))].filter(id => !ids.has(id)).map(id => [id, newId('missing')]))
  const copyGroups = (names: (string | null | undefined)[], occupied: (string | null | undefined)[]) => {
    const used = new Set(occupied), result = new Map<string, string>()
    for (const name of new Set(names)) if (name) {
      let index = 1, candidate: string
      do { candidate = `${name.slice(0, 45)}（副本 ${index++}）` } while (used.has(candidate))
      used.add(candidate); result.set(name, candidate)
    }
    return result
  }
  const groups = copyGroups(source.nodes.map(n => n.layout_group), target.nodes.map(n => n.layout_group))
  const taskGroups = copyGroups(source.nodes.map(n => n.exec?.group), target.nodes.map(n => n.exec?.group))
  const x = Math.min(0, ...source.nodes.map(n => n.x)), y = Math.min(0, ...source.nodes.map(n => n.y))
  const nodes = source.nodes.map(n => {
    const node = { ...structuredClone(n), id: ids.get(n.id)!, x: n.x - x + at.x, y: n.y - y + at.y,
      synced: null, source_key: null, evidence: null, group_collapsed: false } as CanvasNode
    if (isGenerationNode(node)) node.data = { ...node.data, job_id: null, applied_job_id: null }
    if (node.layout_group) node.layout_group = groups.get(node.layout_group)
    if (node.exec?.group) node.exec = { ...node.exec, group: taskGroups.get(node.exec.group) }
    if (hasItems(node)) node.data.items = node.data.items.map(i => ({ ...i, id: itemIds.get(`${n.id}:${i.id}`)!, binding: null }))
    remapRuntime(node, ids, itemIds, external)
    return remapDesign(node, id => ids.get(id))
  })
  return { ...target, nodes: refreshRuleReferences([...target.nodes, ...nodes]), edges: [...target.edges, ...source.edges.filter(e => ids.has(e.from) && ids.has(e.to)).map(e => ({ ...e, id: newId('e'), from: ids.get(e.from)!, to: ids.get(e.to)!, ...(e.points ? { points: e.points.map(p => ({ x: p.x - x + at.x, y: p.y - y + at.y })) } : {}) }))] }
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
