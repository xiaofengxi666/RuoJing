import { ACTION_LABELS, EVENT_LABELS, ruleStructure, ruleText } from '../canvas-workbench'
import { newId } from '../canvas'
import type { CanvasNodeData, CanvasRuleStructure } from '../types'

export default function CanvasRuleEditor({ data, set }: { data: CanvasNodeData['rule']; set: (value: Partial<CanvasNodeData['rule']>) => void }) {
  const structure = data.structure
  const update = (next: CanvasRuleStructure) => set({ structure: next, ...ruleText(next) })
  return <div className="cv-rule-editor">
    <label className="cv-field"><span>规则表达</span><select aria-label="规则表达" value={structure ? 'structured' : 'text'} onChange={e => {
      if (e.target.value === 'text') set({ structure: null })
      else update(ruleStructure(data.when, data.then))
    }}><option value="text">当 / 则文字</option><option value="structured">事件 / 条件 / 动作</option></select></label>
    {structure && <>
      <fieldset><legend>事件</legend>
        <select aria-label="事件类型" value={structure.event.kind} onChange={e => update({ ...structure, event: { ...structure.event, kind: e.target.value as CanvasRuleStructure['event']['kind'] } })}>
          {Object.entries(EVENT_LABELS).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </select>
        <input aria-label="事件对象" placeholder="对象，例如：玩家" maxLength={100} value={structure.event.subject} onChange={e => update({ ...structure, event: { ...structure.event, subject: e.target.value } })} />
        <input aria-label="事件说明" placeholder="事件说明" maxLength={400} value={structure.event.detail} onChange={e => update({ ...structure, event: { ...structure.event, detail: e.target.value } })} />
      </fieldset>
      <fieldset><legend>条件</legend><select aria-label="条件匹配" value={structure.match} onChange={e => update({ ...structure, match: e.target.value as 'all' | 'any' })}><option value="all">全部满足</option><option value="any">任一满足</option></select>
        {structure.conditions.map(c => <div key={c.id} className="cv-rule-row">
          <input aria-label="条件字段" placeholder="字段" maxLength={100} value={c.field} onChange={e => update({ ...structure, conditions: structure.conditions.map(v => v.id === c.id ? { ...v, field: e.target.value } : v) })} />
          <select aria-label="比较方式" value={c.operator} onChange={e => update({ ...structure, conditions: structure.conditions.map(v => v.id === c.id ? { ...v, operator: e.target.value as typeof c.operator } : v) })}>{['==','!=','>','>=','<','<='].map(op => <option key={op}>{op}</option>)}</select>
          <input aria-label="条件值" placeholder="值" maxLength={200} value={c.value} onChange={e => update({ ...structure, conditions: structure.conditions.map(v => v.id === c.id ? { ...v, value: e.target.value } : v) })} />
          <button aria-label="移除条件" onClick={() => update({ ...structure, conditions: structure.conditions.filter(v => v.id !== c.id) })}>×</button>
        </div>)}
        <button disabled={structure.conditions.length >= 20} onClick={() => update({ ...structure, conditions: [...structure.conditions, { id: newId('c'), field: '', operator: '>=', value: '1' }] })}>添加条件</button>
      </fieldset>
      <fieldset><legend>动作（按顺序执行）</legend>
        {structure.actions.map(a => <div key={a.id} className="cv-rule-action">
          <select aria-label="动作类型" value={a.kind} onChange={e => update({ ...structure, actions: structure.actions.map(v => v.id === a.id ? { ...v, kind: e.target.value as typeof a.kind } : v) })}>{Object.entries(ACTION_LABELS).map(([key,label]) => <option key={key} value={key}>{label}</option>)}</select>
          <input aria-label="动作目标" placeholder="目标，例如：分数" maxLength={100} value={a.target} onChange={e => update({ ...structure, actions: structure.actions.map(v => v.id === a.id ? { ...v, target: e.target.value } : v) })} />
          <input aria-label="动作值" placeholder="值或动作说明" maxLength={400} value={a.value} onChange={e => update({ ...structure, actions: structure.actions.map(v => v.id === a.id ? { ...v, value: e.target.value } : v) })} />
          <button aria-label="移除动作" onClick={() => update({ ...structure, actions: structure.actions.filter(v => v.id !== a.id) })}>移除</button>
        </div>)}
        <button disabled={structure.actions.length >= 20} onClick={() => update({ ...structure, actions: [...structure.actions, { id: newId('a'), kind: 'add', target: '', value: '1' }] })}>添加动作</button>
      </fieldset>
      <p className="cv-hint">当 {data.when}，则 {data.then || '（待添加动作）'}。同步后由专家实现。</p>
    </>}
  </div>
}
