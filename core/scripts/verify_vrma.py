"""Real Blender -> independent VRMA export; all assets are clearly labelled test fixtures."""
import argparse
import asyncio
import hashlib
import json
import shutil
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ruojing.avatar_animations import ExportMotions, export_motions
from ruojing.engines.base import run_process
from ruojing.modeling.gltf import read_glb, write_glb
from ruojing.modeling.vrm import AvatarConfig, AvatarMeta, inspect_avatar, export_avatar, validate_avatar
from ruojing.modeling.vrma import inspect_vrma
from ruojing.services import Services


async def verify(output, blender):
    output.mkdir(parents=True, exist_ok=True)
    blend, glb = output/'source.blend', output/'source.glb'
    fixture = Path(__file__).with_name('avatar_blender_fixture.py')
    script = output/'make_motion_fixture.py'
    script.write_text(f'''import bpy, runpy
runpy.run_path({str(fixture)!r})['create']({str(blend)!r})
rig = bpy.data.objects['SyntheticRig']
action = bpy.data.actions['walk']
rig.animation_data.action = action
if hasattr(rig.animation_data, 'action_slot') and action.slots:
    rig.animation_data.action_slot = action.slots[0]
hips = rig.pose.bones['hips']
for frame, position in [(0,(0,0,0)),(6,(.1,.05,0)),(18,(.25,.05,0)),(24,(.35,0,0))]:
    hips.location = position
    hips.keyframe_insert(data_path='location', frame=frame)
rig.animation_data.action = None
bpy.context.scene.frame_set(0)
bpy.context.preferences.filepaths.save_version = 0
bpy.ops.wm.save_as_mainfile(filepath={str(blend)!r}, compress=False)
''', 'utf-8')
    code, log = await run_process([str(blender), '--background', '--factory-startup', '--disable-autoexec', '--python-exit-code', '1', '--python', str(script)], timeout=120)
    (output/'blender.log').write_text(log, 'utf-8')
    assert code == 0, log[-4000:]
    svc = Services.create(output/'state')
    svc.settings.update({'engines': {'blender_path': str(blender)}})
    await svc.blender.call('avatar_source', path=str(blend), out_glb=str(glb))
    inspection = inspect_avatar(glb.read_bytes())
    config = AvatarConfig(humanoid=inspection['suggested_humanoid'],
        expressions=[dict(preset=m['target'], node=m['node'], target=m['target']) for m in inspection['morphs'] if m['effective']],
        springs=[dict(name='Synthetic ribbon', joints=['accessoryRoot','accessoryTip'], colliders=[0])],
        colliders=[dict(node='head', offset=[0,.15,0], radius=.12)])
    vrm, _ = export_avatar(glb.read_bytes(), AvatarMeta(name='Synthetic VRMA source', authors=['Isolated fixture']), config)
    (output/'source.vrm').write_bytes(vrm)
    doc, raw = read_glb(vrm)
    for node in doc['nodes']:
        node['name'] = 'DifferentAvatar_'+node['name']
    root = len(doc['nodes'])
    doc['nodes'].append(dict(name='DifferentAvatarScale', scale=[1.35,1.35,1.35], children=doc['scenes'][doc.get('scene',0)]['nodes']))
    doc['scenes'][doc.get('scene',0)]['nodes'] = [root]
    alternate = write_glb(doc, raw)
    validate_avatar(alternate)
    (output/'tall.vrm').write_bytes(alternate)
    project = svc.storage.create_project(name='Isolated real VRMA export', engine='web', dimension='3d')
    pid = project['id']
    def register(kind, source):
        target = svc.storage.new_asset_path(pid, kind, source.suffix, 'synthetic_motion_source')
        shutil.copyfile(source, target)
        return svc.storage.add_asset(pid, kind, target, name='Synthetic '+source.name, source='isolated_fixture')
    model, working = register('model', output/'source.vrm'), register('file', blend)
    before = hashlib.sha256(blend.read_bytes()).hexdigest()
    result = await export_motions(svc, pid, ExportMotions(source_asset_id=model['id'], working_asset_id=working['id'], clip_names=['idle','walk']))
    for asset in result['assets']:
        shutil.copyfile(svc.storage.asset_path(pid,asset), output/asset['name'])
    # Explicitly synthetic import-only fixture: exercise expression and STEP semantics independently.
    motion_doc, motion_raw = read_glb((output/'walk.vrma').read_bytes())
    expression_node = len(motion_doc['nodes'])
    motion_doc['nodes'].append(dict(name='SyntheticBlink', translation=[0,0,0]))
    motion_doc['scenes'][0]['nodes'].append(expression_node)
    extension = motion_doc['extensions']['VRMC_vrm_animation']
    extension['expressions'] = dict(preset=dict(blink=dict(node=expression_node)))
    animation = motion_doc['animations'][0]
    time_accessor = animation['samplers'][0]['input']
    count = motion_doc['accessors'][time_accessor]['count']
    values = [v for i in range(count) for v in ((.8 if 6 <= i < 18 else 0),0,0)]
    raw = bytearray(motion_raw); raw.extend(b'\0'*(-len(raw)%4)); offset = len(raw)
    raw.extend(struct.pack('<'+'f'*len(values),*values))
    motion_doc['bufferViews'].append(dict(buffer=0,byteOffset=offset,byteLength=len(raw)-offset))
    motion_doc['accessors'].append(dict(bufferView=len(motion_doc['bufferViews'])-1,componentType=5126,count=count,type='VEC3'))
    animation['samplers'].append(dict(input=time_accessor,output=len(motion_doc['accessors'])-1,interpolation='STEP'))
    animation['channels'].append(dict(sampler=len(animation['samplers'])-1,target=dict(node=expression_node,path='translation')))
    leg = extension['humanoid']['humanBones']['leftUpperLeg']['node']
    for channel in animation['channels']:
        if channel['target'] == dict(node=leg,path='rotation'):
            animation['samplers'][channel['sampler']]['interpolation'] = 'STEP'
    motion_doc['buffers'][0]['byteLength'] = len(raw)
    expression_data = write_glb(motion_doc,bytes(raw))
    inspect_vrma(expression_data)
    (output/'expression-step.vrma').write_bytes(expression_data)
    assert hashlib.sha256(blend.read_bytes()).hexdigest() == before
    assert hashlib.sha256(svc.storage.asset_path(pid,working).read_bytes()).hexdigest() == before
    actual = await svc.blender.call('character_validate', working_file=str(blend), model=str(output/'source.vrm'), stage='avatar', height_m=1.7)
    assert actual['status'] == 'passed', actual
    report = dict(scope='Real Blender on explicitly synthetic humanoids; no generation services', source_preserved=True, source_mode='blender',
        blender=actual, motions=[asset['meta']['vrma'] for asset in result['assets']], alternate_scale=1.35)
    (output/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),'utf-8')
    print(json.dumps(dict(status='passed', output=str(output), clips=[a['name'] for a in result['assets']], source_preserved=True),ensure_ascii=True))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--blender', required=True, type=Path)
    args = parser.parse_args()
    asyncio.run(verify(args.output.resolve(), args.blender.resolve()))
