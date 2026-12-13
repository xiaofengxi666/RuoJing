import { newId } from '../../canvas'
import { inputActions } from '../../canvas-rules'
import type { CanvasFieldRef, CanvasInputAction, CanvasNode, CanvasNodeData } from '../../types'

const keys = ['Space', 'Enter', 'Escape', 'ShiftLeft', 'ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown',
  ...Array.from('ABCDEFGHIJKLMNOPQRSTUVWXYZ', c => 'Key' + c), ...Array.from('0123456789', c => 'Digit' + c)]

export function InputPicker({ nodes, value, label, change }: { nodes: CanvasNode[]; value?: CanvasFieldRef | null; label: string; change: (ref: CanvasFieldRef | null) => void }) {
  const actions = inputActions(nodes)
  const key = (r: CanvasFieldRef) => r.node_id + '/' + r.item_id
  const selected = value ? key(value) : ''
  return <select aria-label={label} value={selected} onChange={e => change(actions.find(a => key(a.ref) === e.target.value)?.ref ?? null)}>
    <option value="">选择输入动作</option>
    {selected && !actions.some(a => key(a.ref) === selected) && <option value={selected}>动作已删除</option>}
    {actions.map(a => <option key={key(a.ref)} value={key(a.ref)}>{a.owner} / {a.label}</option>)}
  </select>
}

export function InputNode({ data, set }: { data: CanvasNodeData['input']; set: (actions: CanvasInputAction[]) => void }) {
  const actions = data.actions
  const change = (id: string, patch: Partial<CanvasInputAction>) => set(actions.map(a => a.id === id ? { ...a, ...patch } : a))
  return <div className="cv-rule-editor cv-runtime-editor">
    {actions.map(a => <fieldset key={a.id}><legend>{a.label}</legend>
      <label>动作名<input maxLength={60} value={a.label} onChange={e => change(a.id, { label: e.target.value })} /></label>
      <label>键盘<select value={a.key} onChange={e => change(a.id, { key: e.target.value })}><option value="">无</option>{keys.map(k => <option key={k}>{k}</option>)}</select></label>
      <label>鼠标<select value={a.mouse ?? ''} onChange={e => change(a.id, { mouse: (e.target.value || null) as CanvasInputAction['mouse'] })}><option value="">无</option><option value="left">左键</option><option value="right">右键</option></select></label>
      <label>手柄按钮<select value={a.gamepad ?? ''} onChange={e => change(a.id, { gamepad: e.target.value === '' ? null : Number(e.target.value) })}><option value="">无</option>{Array.from({ length: 32 }, (_, i) => <option key={i} value={i}>{i}</option>)}</select></label>
      <label className="cv-check"><input type="checkbox" checked={a.touch} onChange={e => change(a.id, { touch: e.target.checked })} />显示触屏按钮</label>
      <button onClick={() => set(actions.filter(other => other.id !== a.id))}>移除动作</button>
    </fieldset>)}
    <button disabled={actions.length >= 24} onClick={() => set([...actions, { id: newId('act'), label: '动作 ' + (actions.length + 1), key: '', mouse: null, gamepad: null, touch: true }])}>添加输入动作</button>
  </div>
}
