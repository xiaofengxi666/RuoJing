import { ACTION_LABELS, EVENT_LABELS, ruleStructure, ruleText } from '../../canvas-workbench'
import { newId } from '../../canvas'
import { InputPicker } from './CanvasInputNode'
import { resolveReference, resolveRule, ruleReferenceIssues } from '../../canvas-rules'
import type { CanvasNode, CanvasNodeData, CanvasReference, CanvasRuleAction, CanvasRuleStructure } from '../../types'

function ReferencePicker({ nodes, value, text, label, mode, change }: {
  nodes: CanvasNode[]; value?: CanvasReference | null; text: string; label: string
  mode: 'object' | 'entity' | 'field' | 'number'
  change: (ref: CanvasReference | null, text: string) => void
}) {
  const options = nodes.flatMap(n => {
    if (!['params', 'entity', 'level'].includes(n.type)) return []
    if (mode === 'object' || mode === 'entity') return n.type === 'entity' || (mode === 'object' && n.type === 'level') ? [{ ref: { node_id: n.id } as CanvasReference, label: n.name }] : []
    return 'items' in n.data ? n.data.items.filter(i => mode !== 'number' || i.kind === 'number').map(i => ({ ref: { node_id: n.id, item_id: i.id }, label: `${n.name} / ${i.label} · ${i.kind}` })) : []
  })
  const key = (ref: CanvasReference) => `${ref.node_id}:${ref.item_id || ''}`
  const selected = value ? key(value) : ''
  return <div className="cv-reference-picker">
    <select aria-label={label} value={selected} onChange={e => {
      const option = options.find(o => key(o.ref) === e.target.value)
      change(option?.ref ?? null, option ? resolveReference(nodes, option.ref)!.label : text)
    }}>
      <option value="">文字描述（未绑定引用）</option>
      {value && !options.some(o => key(o.ref) === selected) && <option value={selected}>无效引用 · {text}</option>}
      {options.map(o => <option value={key(o.ref)} key={key(o.ref)}>{o.label}</option>)}
    </select>
    {!value && <input aria-label={label.replace('引用', '')} placeholder="输入描述，或选择引用" maxLength={100} value={text} onChange={e => change(null, e.target.value)} />}
  </div>
}

function Actions({ actions, nodes, otherwise, change }: { actions: CanvasRuleAction[]; nodes: CanvasNode[]; otherwise?: boolean; change: (list: CanvasRuleAction[]) => void }) {
  const edit = (id: string, patch: Partial<CanvasRuleAction>) => change(actions.map(a => a.id === id ? { ...a, ...patch } : a))
  return <fieldset><legend>{otherwise ? '否则（按顺序执行）' : '动作（按顺序执行）'}</legend>
    {actions.map((a, index) => <div key={a.id} className="cv-rule-action">
      <select aria-label="动作类型" value={a.kind} onChange={e => edit(a.id, { kind: e.target.value as CanvasRuleAction['kind'], rule_id: undefined, target_ref: undefined, target: '', value: '' })}>
        {Object.entries(ACTION_LABELS).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select>
      {a.kind === 'chain' ? <select aria-label="调用规则" value={a.rule_id ?? ''} onChange={e => edit(a.id, { rule_id: e.target.value || undefined })}>
        <option value="">选择结构化规则</option>{nodes.filter(n => n.type === 'rule' && n.data.structure).map(n => <option key={n.id} value={n.id}>{n.name}</option>)}</select> : <>
        <ReferencePicker nodes={nodes} value={a.target_ref} text={a.target} label={'动作目标引用 ' + (index + 1)} mode={a.kind === 'add' ? 'number' : a.kind === 'set' ? 'field' : ['spawn', 'destroy'].includes(a.kind) ? 'entity' : 'object'} change={(target_ref, target) => edit(a.id, { target_ref, target })} />
        <input aria-label={'动作值 ' + (index + 1)} placeholder="值或动作说明" maxLength={400} value={a.value} onChange={e => edit(a.id, { value: e.target.value })} />
      </>}
      <label>执行前等待（毫秒）<input type="number" min="0" max="60000" value={a.delay_ms ?? 0} onChange={e => edit(a.id, { delay_ms: Math.max(0, Math.min(60000, Math.trunc(Number(e.target.value)))) || undefined })} /></label>
      <button aria-label="移除动作" onClick={() => change(actions.filter(v => v.id !== a.id))}>移除</button>
    </div>)}
    <button disabled={actions.length >= 20} onClick={() => change([...actions, { id: newId('a'), kind: 'add', target: '', value: '1' }])}>{otherwise ? '添加否则动作' : '添加动作'}</button>
  </fieldset>
}

export default function CanvasRuleEditor({ data, nodes = [], set }: { data: CanvasNodeData['rule']; nodes?: CanvasNode[]; set: (value: Partial<CanvasNodeData['rule']>) => void }) {
  const structure = data.structure
  const update = (next: CanvasRuleStructure) => { const resolved = resolveRule(next, nodes); set({ structure: resolved, ...ruleText(resolved) }) }
  return <div className="cv-rule-editor">
    <label className="cv-field"><span>规则表达</span><select aria-label="规则表达" value={structure ? 'structured' : 'text'} onChange={e => {
      if (e.target.value === 'text') set({ structure: null })
      else update(ruleStructure(data.when, data.then))
    }}><option value="text">当 / 则文字</option><option value="structured">事件 / 条件 / 动作</option></select></label>
    {structure && <>
      <fieldset><legend>事件</legend>
        <select aria-label="事件类型" value={structure.event.kind} onChange={e => update({ ...structure, event: { ...structure.event, input_ref: undefined, subject: structure.event.input_ref ? '' : structure.event.subject, kind: e.target.value as CanvasRuleStructure['event']['kind'] } })}>
          {Object.entries(EVENT_LABELS).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </select>
        {structure.event.kind === 'input' && <InputPicker nodes={nodes} value={structure.event.input_ref} label="输入事件动作" change={input_ref => update({ ...structure, event: { ...structure.event, input_ref, subject_ref: undefined, subject: '' } })} />}
        {!structure.event.input_ref && <ReferencePicker nodes={nodes} value={structure.event.subject_ref} text={structure.event.subject} label="事件对象引用" mode="object" change={(subject_ref, subject) => update({ ...structure, event: { ...structure.event, subject_ref, subject } })} />}
        <input aria-label="事件说明" placeholder="事件说明" maxLength={400} value={structure.event.detail} onChange={e => update({ ...structure, event: { ...structure.event, detail: e.target.value } })} />
      </fieldset>
      <fieldset><legend>条件</legend><select aria-label="条件匹配" value={structure.match} onChange={e => update({ ...structure, match: e.target.value as 'all' | 'any' })}><option value="all">全部满足</option><option value="any">任一满足</option></select>
        {structure.conditions.map((c, index) => <div key={c.id} className="cv-rule-condition">
          <ReferencePicker nodes={nodes} value={c.field_ref} text={c.field} label={`条件字段引用 ${index + 1}`} mode="field" change={(field_ref, field) => update({ ...structure, conditions: structure.conditions.map(v => v.id === c.id ? { ...v, field_ref, field } : v) })} />
          <select aria-label={`比较方式 ${index + 1}`} value={c.operator} onChange={e => update({ ...structure, conditions: structure.conditions.map(v => v.id === c.id ? { ...v, operator: e.target.value as typeof c.operator } : v) })}>{['==','!=','>','>=','<','<='].map(op => <option key={op}>{op}</option>)}</select>
          <input aria-label={`条件值 ${index + 1}`} placeholder="值（开关用 true / false）" maxLength={200} value={c.value} onChange={e => update({ ...structure, conditions: structure.conditions.map(v => v.id === c.id ? { ...v, value: e.target.value } : v) })} />
          <button aria-label="移除条件" onClick={() => update({ ...structure, conditions: structure.conditions.filter(v => v.id !== c.id) })}>×</button>
        </div>)}
        <button disabled={structure.conditions.length >= 20} onClick={() => update({ ...structure, conditions: [...structure.conditions, { id: newId('c'), field: '', operator: '>=', value: '1' }] })}>添加条件</button>
      </fieldset>
      <Actions actions={structure.actions} nodes={nodes} change={actions => update({ ...structure, actions })} />
      <Actions otherwise actions={structure.else_actions ?? []} nodes={nodes} change={list => update({ ...structure, else_actions: list.length ? list : undefined })} />
      {ruleReferenceIssues(structure, nodes).map(i => <p key={i.key} className="cv-workbench-error" role="status">{i.message}</p>)}
      <p className="cv-hint">当 {data.when}，则 {data.then || '（待添加动作）'}。引用按 ID 保存，改名不会断开；同步后由专家实现。</p>
    </>}
  </div>
}
