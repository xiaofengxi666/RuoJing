import type { CanvasNode, CanvasReference, CanvasRuleStructure } from './types.ts'

export function resolveReference(nodes: CanvasNode[], ref: CanvasReference) {
  const node = nodes.find(n => n.id === ref.node_id)
  if (!node || !['params', 'entity', 'level'].includes(node.type)) return null
  const item = ref.item_id && 'items' in node.data ? node.data.items.find(i => i.id === ref.item_id) : undefined
  if (ref.item_id && !item) return null
  return { node, item, label: (item ? `${node.name} / ${item.label}` : node.name).slice(0, 100) }
}

export function ruleReferences(s: CanvasRuleStructure): CanvasReference[] {
  return [s.event.subject_ref, ...s.conditions.map(c => c.field_ref), ...s.actions.map(a => a.target_ref)].filter((r): r is CanvasReference => !!r)
}

export function resolveRule(s: CanvasRuleStructure, nodes: CanvasNode[]): CanvasRuleStructure {
  const label = (ref: CanvasReference | null | undefined, fallback: string) => ref ? resolveReference(nodes, ref)?.label ?? `缺失引用 (${ref.node_id}${ref.item_id ? '/' + ref.item_id : ''})`.slice(0, 100) : fallback
  return { ...s, event: { ...s.event, subject: label(s.event.subject_ref, s.event.subject) },
    conditions: s.conditions.map(c => ({ ...c, field: label(c.field_ref, c.field) })),
    actions: s.actions.map(a => ({ ...a, target: label(a.target_ref, a.target) })) }
}

export type RuleIssue = { key: string; field: string; message: string }
export function ruleReferenceIssues(s: CanvasRuleStructure, nodes: CanvasNode[]): RuleIssue[] {
  const issues: RuleIssue[] = []
  const check = (ref: CanvasReference | null | undefined, kind: 'object' | 'field' | 'number' | 'entity', key: string, field: string) => {
    if (!ref) return null // Legacy text remains editable; no name-based guessing.
    const resolved = resolveReference(nodes, ref)
    if (!resolved) issues.push({ key, field, message: '引用的对象或属性已删除，请重新选择' })
    else if ((kind === 'object' && (!!resolved.item || resolved.node.type === 'params')) || (kind === 'entity' && (!!resolved.item || resolved.node.type !== 'entity')))
      issues.push({ key, field, message: kind === 'entity' ? '该动作必须引用角色 / 道具对象' : '事件必须引用角色或关卡对象' })
    else if (['field', 'number'].includes(kind) && (!resolved.item || (kind === 'number' && resolved.item.kind !== 'number')))
      issues.push({ key, field, message: kind === 'number' ? '增减动作必须引用数字属性' : '请选择一个属性，而不是整个对象' })
    return resolved
  }
  const valueError = (kind: string, value: string) => kind === 'number' ? !/^[+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?$/i.test(value.trim()) || !Number.isFinite(Number(value))
    : kind === 'boolean' ? !['true', 'false'].includes(value.trim()) : false
  check(s.event.subject_ref, 'object', 'event', '事件对象引用')
  for (const [index, c] of s.conditions.entries()) {
    const r = check(c.field_ref, 'field', c.id, `条件字段引用 ${index + 1}`)
    if (!r?.item) continue
    if (!['==', '!='].includes(c.operator) && r.item.kind !== 'number') issues.push({ key: c.id + ':op', field: `比较方式 ${index + 1}`, message: '大小比较只适用于数字属性' })
    if (valueError(r.item.kind, c.value)) issues.push({ key: c.id + ':value', field: `条件值 ${index + 1}`, message: `条件值必须是${r.item.kind === 'number' ? '有限数字' : 'true 或 false'}` })
  }
  for (const [index, a] of s.actions.entries()) {
    const r = check(a.target_ref, a.kind === 'add' ? 'number' : a.kind === 'set' ? 'field' : ['spawn', 'destroy'].includes(a.kind) ? 'entity' : 'object', a.id, `动作目标引用 ${index + 1}`)
    if (r?.item && ['set', 'add'].includes(a.kind) && valueError(r.item.kind, a.value)) issues.push({ key: a.id + ':value', field: `动作值 ${index + 1}`, message: `动作值必须是${r.item.kind === 'number' ? '有限数字' : 'true 或 false'}` })
  }
  return issues
}

/** Copy/import uses IDs for both levels; labels never determine identity. */
export function remapRule(s: CanvasRuleStructure, nodeIds: Map<string, string>, itemIds: Map<string, string>, external?: Map<string, string>): CanvasRuleStructure {
  const ref = (r: CanvasReference | null | undefined) => {
    if (!r) return r
    return { node_id: nodeIds.get(r.node_id) ?? external?.get(r.node_id) ?? r.node_id,
      ...(r.item_id ? { item_id: itemIds.get(`${r.node_id}:${r.item_id}`) ?? r.item_id } : {}) }
  }
  return { ...s, event: { ...s.event, subject_ref: ref(s.event.subject_ref) }, conditions: s.conditions.map(c => ({ ...c, field_ref: ref(c.field_ref) })), actions: s.actions.map(a => ({ ...a, target_ref: ref(a.target_ref) })) }
}
