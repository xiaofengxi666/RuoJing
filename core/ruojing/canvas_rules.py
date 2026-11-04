"""Stable canvas references. Invalid drafts can be saved, but cannot be executed."""
import math
import re

EVENTS = {'custom': '自定义事件', 'start': '游戏开始', 'collision': '碰撞', 'timer': '计时触发', 'input': '玩家输入'}
ACTIONS = {'custom': '自定义动作', 'set': '设置数值', 'add': '增减数值', 'spawn': '生成对象', 'destroy': '移除对象', 'notify': '显示提示'}


def resolve_reference(nodes, ref):
    node = next((n for n in nodes if n['id'] == ref['node_id']), None)
    if not node or node['type'] not in ('params', 'entity', 'level'):
        return None
    item = next((i for i in node['data'].get('items', []) if i['id'] == ref.get('item_id')), None)
    if ref.get('item_id') and not item:
        return None
    return node, item


def references(structure):
    return [r for r in [structure['event'].get('subject_ref'),
            *(c.get('field_ref') for c in structure['conditions']),
            *(a.get('target_ref') for a in structure['actions'])] if r]


def refresh_rule(data, nodes):
    s = data.get('structure')
    if not s or not references(s):
        return
    for part, key, ref_key in [(s['event'], 'subject', 'subject_ref'),
                               *((c, 'field', 'field_ref') for c in s['conditions']),
                               *((a, 'target', 'target_ref') for a in s['actions'])]:
        ref = part.get(ref_key)
        if not ref:
            continue
        resolved = resolve_reference(nodes, ref)
        if resolved:
            node, item = resolved
            part[key] = (node['name'] + (' / ' + item['label'] if item else ''))[:100]
        else:
            part[key] = f"缺失引用 ({ref['node_id']}{'/' + ref['item_id'] if ref.get('item_id') else ''})"[:100]
    e = s['event']
    event = ' · '.join(p for p in [EVENTS[e['kind']] if e['kind'] != 'custom' else '', e['subject'], e['detail']] if p)
    conditions = (' 且 ' if s['match'] == 'all' else ' 或 ').join(f"{c['field']} {c['operator']} {c['value']}" for c in s['conditions'])
    data['when'] = (event + (f"；满足{'全部' if s['match'] == 'all' else '任一'}条件：{conditions}" if conditions else ''))[:600]
    data['then'] = '；'.join(' · '.join(p for p in [ACTIONS[a['kind']] if a['kind'] != 'custom' else '', a['target'], a['value']] if p) for a in s['actions'])[:1200]


def reference_errors(data, nodes):
    s = data.get('structure')
    if not s or not data.get('enabled', True):
        return []
    errors = []

    def check(ref, kind):
        if not ref:
            return None
        resolved = resolve_reference(nodes, ref)
        if not resolved:
            errors.append('引用的对象或属性已删除，请重新选择')
            return None
        node, item = resolved
        if kind == 'object' and (item or node['type'] == 'params'):
            errors.append('事件或动作必须引用角色或关卡对象')
        elif kind == 'entity' and (item or node['type'] != 'entity'):
            errors.append('该动作必须引用角色 / 道具对象')
        elif kind in ('field', 'number') and (not item or kind == 'number' and item['kind'] != 'number'):
            errors.append('增减动作必须引用数字属性' if kind == 'number' else '请选择一个属性，而不是整个对象')
        return item

    def value_error(item, value):
        if item['kind'] == 'number':
            return not re.fullmatch(r'[+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?', value.strip(), re.I) or not math.isfinite(float(value))
        return item['kind'] == 'boolean' and value.strip() not in ('true', 'false')

    check(s['event'].get('subject_ref'), 'object')
    for c in s['conditions']:
        item = check(c.get('field_ref'), 'field')
        if item and c['operator'] not in ('==', '!=') and item['kind'] != 'number':
            errors.append('大小比较只适用于数字属性')
        if item and value_error(item, c['value']):
            errors.append('条件值与属性类型不匹配')
    for a in s['actions']:
        kind = 'number' if a['kind'] == 'add' else 'field' if a['kind'] == 'set' else 'entity' if a['kind'] in ('spawn', 'destroy') else 'object'
        item = check(a.get('target_ref'), kind)
        if item and a['kind'] in ('set', 'add') and value_error(item, a['value']):
            errors.append('动作值与属性类型不匹配')
    return errors
