import type { CanvasFieldRef, CanvasNode, CanvasReference, CanvasRuleAction, CanvasRuleStructure } from './types.ts'

export function fieldBinding(value: unknown): CanvasFieldRef | undefined {
  if (!value || typeof value !== 'object' || Object.keys(value).length !== 1 || !('$ref' in value)) return
  const r = value.$ref
  if (r && typeof r === 'object' && 'node_id' in r && typeof r.node_id === 'string' && 'item_id' in r && typeof r.item_id === 'string') return { node_id: r.node_id, item_id: r.item_id }
}
export function ruleBinding(value: unknown): string | undefined {
  if (value && typeof value === 'object' && Object.keys(value).length === 1 && '$rule' in value && typeof value.$rule === 'string') return value.$rule
}
export const inputActions = (nodes: CanvasNode[]) => nodes.flatMap(n => n.type === 'input' ? n.data.actions.map(a =>
  ({ ref: { node_id: n.id, item_id: a.id }, label: a.label, owner: n.name })) : [])
export const ruleActions = (s: CanvasRuleStructure) => [...s.actions, ...(s.else_actions ?? [])]

function parameterSets(node: CanvasNode) {
  return node.type === 'page' ? node.data.slots.map(s => s.params) : node.type === 'component' ? [node.data.params] : []
}
export function runtimeReferences(node: CanvasNode): string[] {
  const ids = parameterSets(node).flatMap(p => Object.values(p).map(v => fieldBinding(v)?.node_id ?? ruleBinding(v)))
  if (node.type === 'animation') ids.push(...node.data.transitions.map(t => ('input_ref' in t ? t.input_ref : t.condition.field_ref).node_id))
  if (node.type === 'rule' && node.data.structure) {
    const s = node.data.structure
    ids.push(...ruleReferences(s).map(r => r.node_id), s.event.input_ref?.node_id, ...ruleActions(s).map(a => a.rule_id ?? undefined))
  }
  return ids.filter((id): id is string => !!id)
}
export function usesCanvasRuntime(node: CanvasNode) {
  if (node.type === 'input' || node.type === 'animation') return true
  if (node.type === 'game') return !!node.data.save_on
  if ('items' in node.data) return node.data.items.some(i => i.runtime != null || i.persist)
  if (node.type === 'rule') {
    const s = node.data.structure
    return !!s && (!!s.event.input_ref || !!s.else_actions?.length || ruleActions(s).some(a => a.kind === 'chain' || a.delay_ms))
  }
  return runtimeReferences(node).length > 0
}

export function resolveReference(nodes: CanvasNode[], ref: CanvasReference) {
  const node = nodes.find(n => n.id === ref.node_id)
  if (!node || !['params', 'entity', 'level'].includes(node.type)) return null
  const item = ref.item_id && 'items' in node.data ? node.data.items.find(i => i.id === ref.item_id) : undefined
  if (ref.item_id && !item) return null
  return { node, item, label: (item ? `${node.name} / ${item.label}` : node.name).slice(0, 100) }
}

export function ruleReferences(s: CanvasRuleStructure): CanvasReference[] {
  return [s.event.subject_ref, ...s.conditions.map(c => c.field_ref), ...ruleActions(s).map(a => a.target_ref)].filter((r): r is CanvasReference => !!r)
}

export function resolveRule(s: CanvasRuleStructure, nodes: CanvasNode[]): CanvasRuleStructure {
  const label = (ref: CanvasReference | null | undefined, fallback: string) => ref ? resolveReference(nodes, ref)?.label ?? `缺失引用 (${ref.node_id}${ref.item_id ? '/' + ref.item_id : ''})`.slice(0, 100) : fallback
  const input = s.event.input_ref
  const subject = input ? inputActions(nodes).find(a => a.ref.node_id === input.node_id && a.ref.item_id === input.item_id)?.label ?? '缺失输入动作' : label(s.event.subject_ref, s.event.subject)
  const action = (a: CanvasRuleAction) => ({ ...a, target: a.rule_id ? nodes.find(n => n.type === 'rule' && n.id === a.rule_id)?.name ?? '缺失规则' : label(a.target_ref, a.target) })
  return { ...s, event: { ...s.event, subject },
    conditions: s.conditions.map(c => ({ ...c, field: label(c.field_ref, c.field) })),
    actions: s.actions.map(action), ...(s.else_actions && { else_actions: s.else_actions.map(action) }) }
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
  if (s.event.input_ref && !inputActions(nodes).some(a => a.ref.node_id === s.event.input_ref!.node_id && a.ref.item_id === s.event.input_ref!.item_id))
    issues.push({ key: 'input', field: '输入动作', message: '输入动作已删除，请重新选择' })
  for (const [index, c] of s.conditions.entries()) {
    const r = check(c.field_ref, 'field', c.id, `条件字段引用 ${index + 1}`)
    if (!r?.item) continue
    if (!['==', '!='].includes(c.operator) && r.item.kind !== 'number') issues.push({ key: c.id + ':op', field: `比较方式 ${index + 1}`, message: '大小比较只适用于数字属性' })
    if (valueError(r.item.kind, c.value)) issues.push({ key: c.id + ':value', field: `条件值 ${index + 1}`, message: `条件值必须是${r.item.kind === 'number' ? '有限数字' : 'true 或 false'}` })
  }
  for (const [index, a] of ruleActions(s).entries()) {
    if (a.kind === 'chain' && !nodes.some(n => n.type === 'rule' && n.id === a.rule_id && n.data.structure)) issues.push({ key: a.id, field: '规则链', message: '请选择一条结构化规则' })
    const r = check(a.target_ref, a.kind === 'add' ? 'number' : a.kind === 'set' ? 'field' : ['spawn', 'destroy'].includes(a.kind) ? 'entity' : 'object', a.id, `动作目标引用 ${index + 1}`)
    if (r?.item && ['set', 'add'].includes(a.kind) && valueError(r.item.kind, a.value)) issues.push({ key: a.id + ':value', field: `动作值 ${index + 1}`, message: `动作值必须是${r.item.kind === 'number' ? '有限数字' : 'true 或 false'}` })
    if (r?.item?.runtime === false && ['set', 'add'].includes(a.kind)) issues.push({ key: a.id + ':static', field: '动作目标', message: '静态配置不能由动作修改' })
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
  const action = (a: CanvasRuleAction) => ({ ...a, target_ref: ref(a.target_ref), ...(a.rule_id && { rule_id: nodeIds.get(a.rule_id) ?? external?.get(a.rule_id) ?? a.rule_id }) })
  const input = s.event.input_ref
  return { ...s, event: { ...s.event, subject_ref: ref(s.event.subject_ref), ...(input && { input_ref: { ...input, node_id: nodeIds.get(input.node_id) ?? external?.get(input.node_id) ?? input.node_id } }) },
    conditions: s.conditions.map(c => ({ ...c, field_ref: ref(c.field_ref) })), actions: s.actions.map(action), ...(s.else_actions && { else_actions: s.else_actions.map(action) }) }
}

/** Apply to a cloned node. Input actions and animation states have owner-local IDs. */
export function remapRuntime(node: CanvasNode, ids: Map<string, string>, items: Map<string, string>, external?: Map<string, string>) {
  const owner = (id: string) => ids.get(id) ?? external?.get(id) ?? id
  if (node.type === 'rule' && node.data.structure) node.data.structure = remapRule(node.data.structure, ids, items, external)
  if (node.type === 'animation') for (const t of node.data.transitions) {
    if ('input_ref' in t) t.input_ref = { ...t.input_ref, node_id: owner(t.input_ref.node_id) }
    else {
      const ref = t.condition.field_ref
      t.condition.field_ref = { node_id: owner(ref.node_id), item_id: items.get(ref.node_id + ':' + ref.item_id) ?? ref.item_id }
    }
  }
  for (const params of parameterSets(node)) for (const [key, value] of Object.entries(params)) {
    const ref = fieldBinding(value), rule = ruleBinding(value)
    if (ref) params[key] = { $ref: { node_id: owner(ref.node_id), item_id: items.get(ref.node_id + ':' + ref.item_id) ?? ref.item_id } }
    if (rule) params[key] = { $rule: owner(rule) }
  }
}
