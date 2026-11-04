"""Recover only unambiguous authored expression/gaze channels for a VRMA export."""
from .gltf import read_glb
from .vrm import accessor_values


def semantic_channels(doc, binary, animation, avatar=None, look_at_node=''):
    reference = read_glb(avatar)[0] if avatar is not None else doc
    expressions = reference.get('extensions', {}).get('VRMC_vrm', {}).get('expressions', {})
    nodes, channels = doc.get('nodes', []), animation['channels']
    result, consumed, issues = [], set(), []
    by_target = {(channel['target']['node'], channel['target']['path']): (i, channel) for i, channel in enumerate(channels)}

    def read(entry):
        i, channel = entry
        sampler = animation['samplers'][channel['sampler']]
        interpolation = sampler.get('interpolation', 'LINEAR')
        if interpolation not in {'LINEAR', 'STEP'}:
            raise ValueError('表情或视线包含三次插值，请先在 Blender 烘焙为关键帧')
        times = accessor_values(doc, binary, sampler['input'])
        values = accessor_values(doc, binary, sampler['output'])
        return dict(input=times, values=values, interpolation=interpolation, channel=i)

    claims = {}
    for group in ('preset', 'custom'):
        for name, expression in expressions.get(group, {}).items():
            for bind in expression.get('morphTargetBinds', []):
                claims.setdefault((bind['node'], bind['index']), set()).add((group, name))
    for group in ('preset', 'custom'):
        for name, expression in expressions.get(group, {}).items():
            controls = [i for i, node in enumerate(nodes) if node.get('extras', {}).get('ruojing_vrma_expression') == name
                        and node.get('extras', {}).get('ruojing_vrma_expression_group', 'preset') == group
                        and (i, 'translation') in by_target]
            if len(controls) > 1:
                raise ValueError('存在多个同名表情控制对象：' + name)
            if controls:
                track = read(by_target[controls[0], 'translation'])
                result.append(dict(kind='expression', name=name, group=group, **track))
                consumed.add(track['channel'])
                continue
            tracks, missing, animated = [], [], False
            binds = expression.get('morphTargetBinds', [])
            for bind in binds:
                original = reference['nodes'][bind['node']]
                mesh = reference['meshes'][original['mesh']]
                target_names = mesh.get('extras', {}).get('targetNames', [])
                if bind['index'] >= len(target_names) or bind.get('weight', 0) <= 0:
                    missing.append('缺少唯一形态键名称或绑定权重'); continue
                target_name = target_names[bind['index']]
                candidates = [i for i, node in enumerate(nodes) if 'mesh' in node and original.get('name') and
                    node.get('name') == original['name'] and target_name in doc['meshes'][node['mesh']].get('extras', {}).get('targetNames', [])]
                if not candidates and mesh.get('name'):
                    candidates = [i for i, node in enumerate(nodes) if 'mesh' in node and doc['meshes'][node['mesh']].get('name') == mesh['name'] and
                        target_name in doc['meshes'][node['mesh']].get('extras', {}).get('targetNames', [])]
                if len(candidates) != 1:
                    animated |= any(channel['target']['path'] == 'weights' for channel in channels)
                    missing.append('网格或形态键映射不唯一'); continue
                index = candidates[0]
                entry = by_target.get((index, 'weights'))
                if not entry:
                    missing.append('部分绑定没有动画曲线'); continue
                animated = True
                track = read(entry)
                names = doc['meshes'][nodes[index]['mesh']]['extras']['targetNames']
                if len(track['values']) != len(track['input']) * len(names):
                    raise ValueError('形态键的采样数量与目标数量不一致')
                slot = names.index(target_name)
                track['values'] = [[track['values'][t * len(names) + slot][0] / bind['weight'], 0., 0.] for t in range(len(track['input']))]
                tracks.append(track)
            if not animated:
                continue
            if expression.get('isBinary') or any(len(claims.get((bind['node'], bind['index']), [])) > 1 for bind in binds):
                missing.append('二值或重叠绑定不能反推原始表情权重')
            if len({(bind['node'], bind['index']) for bind in binds}) != len(binds):
                missing.append('重复绑定需要独立控制曲线')
            if any(value not in (None, 'none') for key, value in expression.items() if key.startswith('override')):
                missing.append('带覆盖关系的表情需要独立控制曲线')
            if tracks:
                first = tracks[0]
                for other in tracks[1:]:
                    if first['input'] != other['input'] or first['interpolation'] != other['interpolation'] or any(
                            abs(a[0] - b[0]) > 1e-4 for a, b in zip(first['values'], other['values'])):
                        missing.append('同一表情的多个绑定曲线不一致')
                if any(not -1e-5 <= row[0] <= 1 + 1e-5 for row in first['values']):
                    missing.append('反推权重超出 0–1')
            if missing or not tracks:
                issues.append(dict(name=name, reason='；'.join(sorted(set(missing))) or '没有可逆曲线'))
                continue
            first['values'] = [[max(0., min(1., row[0])), 0., 0.] for row in first['values']]
            result.append(dict(kind='expression', name=name, group=group, **first))
            consumed.update(track['channel'] for track in tracks)

    gaze = [i for i, node in enumerate(nodes) if (node.get('extras', {}).get('ruojing_vrma_look_at') or
            (look_at_node and node.get('name') == look_at_node)) and (i, 'rotation') in by_target]
    if look_at_node and not gaze:
        raise ValueError('视线控制对象没有旋转曲线：' + look_at_node)
    if len(gaze) > 1:
        raise ValueError('视线控制对象不唯一，请仅保留一个明确的视线控制曲线')
    if gaze:
        track = read(by_target[gaze[0], 'rotation'])
        result.append(dict(kind='lookAt', name='lookAt', **track))
        consumed.add(track['channel'])
    return result, consumed, issues
