import { createNode, emptyDoc } from './canvas.ts'
import { ruleText } from './canvas-workbench.ts'
import type { CanvasDoc, CanvasNodeData, CanvasRuleAction, CanvasRuleStructure } from './types.ts'

export const dialogueTemplateName = '分支对话 · 渡口问路'

/** The library inserts this ordinary subgraph with fresh node and field IDs for each copy. */
export function dialogueTemplate(): CanvasDoc {
  const field = (item_id: string) => ({ node_id: 'dialogue', item_id })
  const write = (id: string, item: string, value: string): CanvasRuleAction => ({ id, kind: 'set', target: item === 'line' ? '台词' : '已经问路', target_ref: field(item), value })
  const choose = (item_id: string): CanvasRuleStructure['event'] => ({ kind: 'input', subject: '', detail: '', input_ref: { node_id: 'choices', item_id } })
  const rule = (structure: CanvasRuleStructure): CanvasNodeData['rule'] => ({ ...ruleText(structure), enabled: true, structure })
  const nodes = [
    { ...createNode('params', 0, 0, '摆渡人对话', { items: [
      { id: 'line', key: 'line', label: '台词', kind: 'text', value: '摆渡人：天快黑了，你要去哪里？', runtime: true, persist: true },
      { id: 'asked', key: 'asked', label: '已经问路', kind: 'boolean', value: false, runtime: true, persist: true },
    ] }), id: 'dialogue' },
    { ...createNode('input', 0, 330, '对话选项', { actions: [
      { id: 'ask', label: '询问渡口', key: 'Digit1', mouse: null, gamepad: 0, touch: true },
      { id: 'leave', label: '告别', key: 'Digit2', mouse: null, gamepad: 1, touch: true },
    ] }), id: 'choices' },
    { ...createNode('rule', 380, 0, '询问渡口', rule({ event: choose('ask'), match: 'all',
      conditions: [{ id: 'first', field: '已经问路', field_ref: field('asked'), operator: '==', value: 'false' }],
      actions: [write('reply', 'line', '摆渡人：沿着芦苇走，灯亮处就是渡口。'), { id: 'remember', kind: 'chain', rule_id: 'met', target: '记住相遇', value: '' }],
      else_actions: [write('again', 'line', '摆渡人：还记得那盏灯吗？我在渡口等你。')] })), id: 'askRule' },
    { ...createNode('rule', 380, 330, '告别', rule({ event: choose('leave'), match: 'all', conditions: [],
      actions: [write('bye', 'line', '摆渡人：一路平安。')] })), id: 'leaveRule' },
    { ...createNode('rule', 380, 625, '记住相遇', rule({ event: { kind: 'custom', subject: '记住相遇', detail: '' }, match: 'all', conditions: [],
      actions: [write('remembered', 'asked', 'true')] })), id: 'met' },
    { ...createNode('game', 760, 120, '渡口问路', { summary: '显示摆渡人的当前台词。玩家用数字键 1、2 或屏幕选项询问渡口、告别。再次询问时使用已经问路的回应。', goal: '找到渡口方向，刷新后保留已读进度。', save_on: 'change' }), id: 'story' },
    { ...createNode('playtest', 1090, 120, '对话输入验收'), id: 'verify' },
  ]
  const links = [['choices', 'askRule'], ['choices', 'leaveRule'], ['dialogue', 'askRule'], ['askRule', 'story'], ['leaveRule', 'story'], ['story', 'verify']]
  return { ...emptyDoc(), nodes: nodes.map(n => ({ ...n, layout_group: dialogueTemplateName })),
    edges: links.map(([from, to], i) => ({ id: 'link' + i, from, to, kind: 'influence' })) }
}
