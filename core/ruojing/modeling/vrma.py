"""Standalone VRM Animation 1.0: humanoid, expression and gaze animation samples."""
import copy
import math
import struct

from .gltf import read_glb, write_glb
from .validation import _document
from .vrm import BONES, accessor_values
from .vrma_channels import semantic_channels

EXTENSION = 'VRMC_vrm_animation'


def node_transforms(nodes):
    """glTF world matrices in row-major form, plus the actual parent graph."""
    parents = {}
    for i, node in enumerate(nodes):
        for child in node.get('children', []):
            if type(child) is not int or not 0 <= child < len(nodes) or child in parents:
                raise ValueError('动作骨架的父子关系无效')
            parents[child] = i
    worlds, pending = {}, [i for i in range(len(nodes)) if i not in parents]
    while pending:
        i = pending.pop()
        node = nodes[i]
        if 'matrix' in node:
            raw = node['matrix']
            if len(raw) != 16:
                raise ValueError('节点变换矩阵无效')
            local = [[raw[c*4+r] for c in range(4)] for r in range(4)]
        else:
            x, y, z, w = node.get('rotation', [0, 0, 0, 1])
            scale, translation = node.get('scale', [1, 1, 1]), node.get('translation', [0, 0, 0])
            rotation = [[1-2*y*y-2*z*z, 2*x*y-2*z*w, 2*x*z+2*y*w],
                        [2*x*y+2*z*w, 1-2*x*x-2*z*z, 2*y*z-2*x*w],
                        [2*x*z-2*y*w, 2*y*z+2*x*w, 1-2*x*x-2*y*y]]
            local = [[rotation[r][c]*scale[c] for c in range(3)]+[translation[r]] for r in range(3)]+[[0,0,0,1]]
        if any(not math.isfinite(value) for row in local for value in row):
            raise ValueError('骨架变换含无效数值')
        parent = worlds.get(parents.get(i))
        worlds[i] = [[sum(parent[r][k]*local[k][c] for k in range(4)) for c in range(4)] for r in range(4)] if parent else local
        pending.extend(node.get('children', []))
    if len(worlds) != len(nodes):
        raise ValueError('动作骨架存在循环关系')
    return worlds, parents


def _index(value, items, label):
    if type(value) is not int or not 0 <= value < len(items):
        raise ValueError(label+'引用不存在')
    return value


def inspect_vrma(data):
    _document(data)
    doc, binary = read_glb(data)
    extension = doc.get('extensions', {}).get(EXTENSION, {})
    if extension.get('specVersion') != '1.0' or EXTENSION not in doc.get('extensionsUsed', []):
        raise ValueError('请选择包含 VRMC_vrm_animation 1.0 的 .vrma 文件')
    if any(b.get('uri') for b in doc.get('buffers', [])) or any(doc.get(k) for k in ('meshes', 'skins', 'images')):
        raise ValueError('需要不含模型网格及外部依赖的独立 VRMA 动作文件')
    nodes = doc.get('nodes', [])
    worlds, _ = node_transforms(nodes)
    human = extension.get('humanoid', {}).get('humanBones', {})
    if not human or 'hips' not in human or set(human)-set(BONES):
        raise ValueError('动作需要标准人形映射，且包含 hips')
    mapped = {}
    for name, bone in human.items():
        index = _index(bone['node'], nodes, '人形骨骼')
        if index in mapped:
            raise ValueError('多个部位不能对应同一个动作节点')
        mapped[index] = ('bone', name)
    hips_height = worlds[human['hips']['node']][1][3]
    if hips_height < .001:
        raise ValueError('动作静止骨架的 hips 必须高于地面，供身高重定向使用')
    expressions = extension.get('expressions', {})
    for group in ('preset', 'custom'):
        for name, entry in expressions.get(group, {}).items():
            index = _index(entry['node'], nodes, '表情')
            if index in mapped:
                raise ValueError('表情与骨骼节点不能重用')
            mapped[index] = ('expression', name)
    if extension.get('lookAt'):
        index = _index(extension['lookAt']['node'], nodes, '视线')
        if index in mapped:
            raise ValueError('视线节点不能重用')
        mapped[index] = ('lookAt', 'lookAt')
    scene = doc.get('scenes', [])[_index(doc.get('scene', 0), doc.get('scenes', []), '默认场景')]
    reachable, pending = set(), list(scene.get('nodes', []))
    while pending:
        index = _index(pending.pop(), nodes, '场景节点')
        if index not in reachable:
            reachable.add(index); pending.extend(nodes[index].get('children', []))
    if set(mapped)-reachable:
        raise ValueError('动作映射必须位于默认场景中')
    clips, names = [], set()
    for ai, animation in enumerate(doc.get('animations', [])):
        name = animation.get('name') or f'动作 {ai+1}'
        if name in names:
            raise ValueError('请为每段动作设置不同名称')
        names.add(name)
        tracks, duration, animated = set(), 0., []
        for channel in animation.get('channels', []):
            target = channel['target']; node = _index(target.get('node'), nodes, '动画节点')
            path = target.get('path'); kind, part = mapped.get(node, ('', ''))
            permitted = ('rotation', 'translation') if kind == 'bone' and part == 'hips' else ('rotation',) if kind in ('bone', 'lookAt') else ('translation',) if kind == 'expression' else ()
            if path not in permitted or (node, path) in tracks:
                raise ValueError('VRMA 仅支持人形旋转、hips 位移、表情权重与视线；通道不可重复')
            tracks.add((node, path))
            sampler = animation['samplers'][_index(channel['sampler'], animation['samplers'], '采样器')]
            if sampler.get('interpolation', 'LINEAR') not in ('LINEAR', 'STEP'):
                raise ValueError('当前支持 LINEAR / STEP 插值，请先将三次曲线烘焙为关键帧')
            ia = _index(sampler['input'], doc['accessors'], '时间采样')
            oa = _index(sampler['output'], doc['accessors'], '动作采样')
            if doc['accessors'][ia]['type'] != 'SCALAR' or doc['accessors'][ia]['componentType'] != 5126:
                raise ValueError('动画时间必须是浮点标量')
            expected = 'VEC4' if path == 'rotation' else 'VEC3'
            if doc['accessors'][oa]['type'] != expected or doc['accessors'][oa]['componentType'] != 5126:
                raise ValueError('动作采样类型与通道不符')
            times, values = accessor_values(doc, binary, ia), accessor_values(doc, binary, oa)
            if not times or len(times) != len(values) or times[0][0] < 0 or any(a[0] >= b[0] for a,b in zip(times,times[1:])):
                raise ValueError('动作时间与采样数量不一致或时间未递增')
            if path == 'rotation' and any(abs(sum(v*v for v in row)-1) > .005 for row in values):
                raise ValueError('旋转采样必须是归一化四元数')
            if kind == 'expression' and any(not 0 <= row[0] <= 1 or abs(row[1])+abs(row[2]) > .00001 for row in values):
                raise ValueError('表情权重需保存在 X 分量，范围为 0–1')
            duration = max(duration, times[-1][0]); animated.append(part)
        if not tracks or duration <= 0:
            raise ValueError('动作缺少可播放的采样或有效时长')
        clips.append(dict(index=ai, name=name, duration=round(duration, 5), tracks=len(tracks), animated_parts=sorted(set(animated))))
    if not clips:
        raise ValueError('VRMA 文件中没有动作')
    return dict(format='vrma', spec_version='1.0', clips=clips, humanoid_bones=len(human), rest_hips_height=hips_height,
                expressions=[name for kind,name in mapped.values() if kind == 'expression'])


def avatar_bone_names(data):
    doc, _ = read_glb(data)
    extension = doc.get('extensions', {}).get('VRMC_vrm', {})
    if extension.get('specVersion') != '1.0':
        raise ValueError('请选择带标准人形映射的 VRM 1.0 模型作为导出来源')
    human = extension.get('humanoid', {}).get('humanBones', {})
    return {bone: doc['nodes'][entry['node']]['name'] for bone,entry in human.items()}


def export_vrma(data, humanoid, clip_name, *, avatar=None, look_at_node=''):
    """Preserve actual humanoid samples, strip meshes/textures, and pack only selected accessors."""
    doc, binary = read_glb(data)
    nodes = doc.get('nodes', [])
    names = [n.get('name', '') for n in nodes]
    if any(names.count(name) != 1 for name in humanoid.values()):
        raise ValueError('源工程的骨骼名与 VRM 人形映射不一致，请重新导出角色模型')
    human = {bone: names.index(name) for bone,name in humanoid.items()}
    if 'hips' not in human or set(human)-set(BONES):
        raise ValueError('缺少有效人形映射')
    _, parents = node_transforms(nodes)
    keep = set(human.values())
    for index in list(keep):
        while index in parents:
            index = parents[index]; keep.add(index)
    matches = [a for a in doc.get('animations', []) if a.get('name') == clip_name]
    if not matches:
        raise ValueError('源工程没有该动作：'+clip_name)
    if len(matches) != 1:
        raise ValueError('源工程有多个同名动作，请在 Blender 中重命名后再导出：'+clip_name)
    selected = matches[0]
    semantics, consumed, unexported = semantic_channels(doc, binary, selected, avatar, look_at_node)
    remap = {old: new for new,old in enumerate(sorted(keep))}
    output = dict(asset=dict(version='2.0', generator='RuoJing VRMA export'), scene=0,
        scenes=[dict(nodes=[remap[i] for i in sorted(keep) if parents.get(i) not in keep])], nodes=[],
        accessors=[], bufferViews=[], buffers=[], animations=[], extensionsUsed=[EXTENSION], extensionsRequired=[EXTENSION],
        extensions={EXTENSION: dict(specVersion='1.0', humanoid=dict(humanBones={bone: dict(node=remap[index]) for bone,index in human.items()}))})
    for old in sorted(keep):
        node = {key: copy.deepcopy(value) for key,value in nodes[old].items() if key in ('name', 'translation', 'rotation', 'scale', 'matrix')}
        children = [remap[i] for i in nodes[old].get('children', []) if i in keep]
        if children:
            node['children'] = children
        output['nodes'].append(node)
    raw = bytearray()

    def packed_rows(rows, kind):
        raw.extend(b'\0' * (-len(raw) % 4)); start = len(raw)
        values = [value for row in rows for value in row]
        raw.extend(struct.pack('<'+'f'*len(values), *values))
        output['bufferViews'].append(dict(buffer=0, byteOffset=start, byteLength=len(raw)-start))
        accessor = dict(bufferView=len(output['bufferViews'])-1, componentType=5126, count=len(rows), type=kind)
        if accessor['type'] == 'SCALAR':
            accessor.update(min=[min(values)], max=[max(values)])
        output['accessors'].append(accessor)
        return len(output['accessors'])-1

    def packed(index):
        return packed_rows(accessor_values(doc, binary, index), doc['accessors'][index]['type'])

    channels, samplers, omitted = [], [], set()
    reverse = {node: bone for bone,node in human.items()}
    for ci, channel in enumerate(selected['channels']):
        if ci in consumed:
            continue
        node, path = channel['target']['node'], channel['target']['path']
        sampler = selected['samplers'][channel['sampler']]
        part = reverse.get(node)
        allowed = part and (path == 'rotation' or (part == 'hips' and path == 'translation'))
        if not allowed:
            rows = accessor_values(doc, binary, sampler['output'])
            varying = any(any(abs(a-b) > .00001 for a,b in zip(rows[0], row)) for row in rows[1:])
            default = nodes[node].get(path, {'translation': [0,0,0], 'rotation': [0,0,0,1], 'scale': [1,1,1]}.get(path))
            changed = default is not None and any(abs(a-b) > .00001 for a,b in zip(rows[0], default))
            if path == 'rotation' and changed:
                changed = any(abs(a+b) > .00001 for a,b in zip(rows[0], default))
            if (varying or changed) and node in keep:
                raise ValueError('该动作包含人形缩放、非 hips 位移或上级节点运动，请在 Blender 烘焙为人形旋转与 hips 位移')
            if varying or changed:
                omitted.add(nodes[node].get('name', str(node)))
            continue
        samplers.append(dict(input=packed(sampler['input']), output=packed(sampler['output']), interpolation=sampler.get('interpolation', 'LINEAR')))
        channels.append(dict(sampler=len(samplers)-1, target=dict(node=remap[node], path=path)))
    extension = output['extensions'][EXTENSION]
    for track in semantics:
        index = len(output['nodes'])
        output['nodes'].append(dict(name=('Expression_' if track['kind'] == 'expression' else '') + track['name']))
        output['scenes'][0]['nodes'].append(index)
        if track['kind'] == 'expression':
            extension.setdefault('expressions', {}).setdefault(track['group'], {})[track['name']] = dict(node=index)
            path, kind = 'translation', 'VEC3'
        else:
            extension['lookAt'] = dict(node=index)
            path, kind = 'rotation', 'VEC4'
        samplers.append(dict(input=packed_rows(track['input'], 'SCALAR'), output=packed_rows(track['values'], kind), interpolation=track['interpolation']))
        channels.append(dict(sampler=len(samplers)-1, target=dict(node=index, path=path)))
    output['animations'] = [dict(name=clip_name, channels=channels, samplers=samplers)]
    output['buffers'] = [dict(byteLength=len(raw))]
    result = write_glb(output, bytes(raw))
    report = inspect_vrma(result)
    report['limitations'] = ['导出人形旋转、hips 位移及可明确映射的表情与视线；网格、贴图和配饰运动使用 VRM / GLB / FBX 交付']
    report['unexported_expressions'] = unexported
    report['look_at'] = 'lookAt' in extension
    if unexported:
        report['limitations'].append('以下表情需添加独立控制曲线后再导出：' + '、'.join(item['name'] for item in unexported))
    report['omitted_animated_nodes'] = sorted(omitted)
    return result, report
