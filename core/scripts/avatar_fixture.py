"""Small explicitly synthetic GLB for VRM unit tests; real Blender is verified separately."""
import struct

from ruojing.modeling.gltf import read_glb, write_glb
from ruojing.modeling.vrm import AvatarConfig
from scripts.character_workflow_fixture import skinned_fixture


def avatar_fixture():
    doc, binary = read_glb(skinned_fixture())
    raw = bytearray(binary)
    nodes = doc['nodes']
    for index, node in enumerate(nodes):
        node.setdefault('name', f'SyntheticNode{index}')
    hips = doc['skins'][0]['joints'][0]
    nodes[hips]['name'] = 'hips'
    names = {'hips': hips}

    def bone(name, parent):
        index = len(nodes)
        nodes.append(dict(name=name, translation=[0, .1, 0]))
        nodes[names[parent]].setdefault('children', []).append(index)
        names[name] = index
        doc['skins'][0]['joints'].append(index)
    bone('spine', 'hips'); bone('head', 'spine')
    for side in ('left', 'right'):
        for child, parent in [('UpperArm', 'spine'), ('LowerArm', side+'UpperArm'), ('Hand', side+'LowerArm'),
                              ('UpperLeg', 'hips'), ('LowerLeg', side+'UpperLeg'), ('Foot', side+'LowerLeg')]:
            bone(side+child, parent)
    bone('accessoryRoot', 'head'); bone('accessoryTip', 'accessoryRoot')
    for mesh in doc['meshes']:
        mesh['extras'] = dict(targetNames=['blink', 'aa'])
        for primitive in mesh['primitives']:
            count = doc['accessors'][primitive['attributes']['POSITION']]['count']
            primitive['targets'] = []
            for axis in (0, 1):
                offset = len(raw)
                delta = [0.] * (count * 3); delta[axis] = .1
                raw.extend(struct.pack('<' + 'f'*len(delta), *delta))
                doc['bufferViews'].append(dict(buffer=0, byteOffset=offset, byteLength=len(raw)-offset))
                doc['accessors'].append(dict(bufferView=len(doc['bufferViews'])-1, componentType=5126, count=count, type='VEC3'))
                primitive['targets'].append(dict(POSITION=len(doc['accessors'])-1))
            accessor = doc['accessors'][primitive['attributes']['JOINTS_0']]
            offset = doc['bufferViews'][accessor['bufferView']]['byteOffset']
            struct.pack_into('<H', raw, offset, doc['skins'][0]['joints'].index(names['accessoryRoot']))
    doc['buffers'][0]['byteLength'] = len(raw)
    face = next(n['name'] for n in nodes if 'mesh' in n)
    config = AvatarConfig(humanoid={name: name for name in names if not name.startswith('accessory')},
        expressions=[dict(preset=name, node=face, target=name) for name in ('blink', 'aa')],
        springs=[dict(name='Synthetic spring', joints=['accessoryRoot', 'accessoryTip'], colliders=[0])],
        colliders=[dict(node='head', radius=.1)])
    return write_glb(doc, bytes(raw)), config
