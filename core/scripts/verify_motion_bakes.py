"""Opt-in real Node/Blender verification on visibly synthetic avatar fixtures only."""
import argparse
import asyncio
import hashlib
import json
import math
import shutil
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ruojing.avatar_animations import ExportMotions, export_motions
from ruojing.avatar_motion_bakes import BakeMotion, start_bake, read_job, tasks
from ruojing.engines.base import run_process
from ruojing.modeling.gltf import read_glb, write_glb
from ruojing.modeling.vrm import AvatarConfig, AvatarMeta, LookAtConfig, inspect_avatar, export_avatar
from ruojing.modeling.vrma import inspect_vrma
from ruojing.services import Services


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def grounded_fixture(fixtures, output):
    """Labelled calibration motion: remove hips bob so stance/slide correction is exercised."""
    from ruojing.modeling.vrm import accessor_values
    doc, binary = read_glb((fixtures / 'walk.vrma').read_bytes())
    hips = doc['extensions']['VRMC_vrm_animation']['humanoid']['humanBones']['hips']['node']
    rest = doc['nodes'][hips]['translation'][1]
    animation = doc['animations'][0]
    channel = next(c for c in animation['channels'] if c['target'] == dict(node=hips, path='translation'))
    accessor = animation['samplers'][channel['sampler']]['output']
    values = [v for x, _, z in accessor_values(doc, binary, accessor) for v in (x, rest, z)]
    raw = bytearray(binary)
    raw.extend(b'\0' * (-len(raw) % 4))
    start = len(raw)
    raw.extend(struct.pack('<' + 'f' * len(values), *values))
    doc['bufferViews'].append(dict(buffer=0, byteOffset=start, byteLength=len(raw)-start))
    doc['accessors'][accessor] = dict(bufferView=len(doc['bufferViews'])-1, componentType=5126, count=len(values)//3, type='VEC3')
    doc['buffers'][0]['byteLength'] = len(raw)
    animation['name'] = 'Synthetic grounded sliding calibration'
    target = output / 'grounded-slide.vrma'
    target.write_bytes(write_glb(doc, bytes(raw)))
    inspect_vrma(target.read_bytes())
    return target


async def gaze_fixture(svc, fixtures, output, blender):
    source = fixtures / 'source.blend'
    target, glb = output / 'gaze-source.blend', output / 'gaze-source.glb'
    script = output / 'make-gaze-fixture.py'
    script.write_text(f'''import bpy
bpy.ops.wm.open_mainfile(filepath={str(source)!r}, load_ui=False, use_scripts=False)
rig = bpy.data.objects['SyntheticRig']
bpy.ops.object.select_all(action='DESELECT')
rig.select_set(True)
bpy.context.view_layer.objects.active = rig
bpy.ops.object.mode_set(mode='EDIT')
for side, sign in [('left',1),('right',-1)]:
    bone = rig.data.edit_bones.new(side+'Eye')
    bone.head = (.065*sign,-.127,1.59)
    bone.tail = (.065*sign,-.177,1.59)
    bone.parent = rig.data.edit_bones['head']
bpy.ops.object.mode_set(mode='OBJECT')
for object_name, bone_name in [('LeftEye','leftEye'),('RightEye','rightEye')]:
    ob = bpy.data.objects[object_name]
    ob.vertex_groups.clear()
    ob.vertex_groups.new(name=bone_name).add(list(range(len(ob.data.vertices))), 1, 'REPLACE')
bpy.context.scene.frame_set(0)
bpy.context.preferences.filepaths.save_version = 0
bpy.ops.wm.save_as_mainfile(filepath={str(target)!r}, compress=False)
''', 'utf-8')
    code, log = await run_process([str(blender), '--background', '--factory-startup', '--disable-autoexec', '--python-exit-code', '1', '--python', str(script)], timeout=120)
    (output / 'gaze-fixture.log').write_text(log, 'utf-8')
    assert code == 0, log[-3000:]
    await svc.blender.call('avatar_source', path=str(target), out_glb=str(glb))
    actual = inspect_avatar(glb.read_bytes())
    config = AvatarConfig(humanoid=actual['suggested_humanoid'],
        expressions=[dict(preset=m['target'], node=m['node'], target=m['target']) for m in actual['morphs'] if m['effective']],
        springs=[dict(name='Synthetic ribbon', joints=['accessoryRoot','accessoryTip'])],
        look_at=LookAtConfig())
    vrm, _ = export_avatar(glb.read_bytes(), AvatarMeta(name='Synthetic gaze fixture', authors=['Isolated verification']), config)
    vrm_path = output / 'gaze-source.vrm'
    vrm_path.write_bytes(vrm)
    doc, binary = read_glb((fixtures / 'expression-step.vrma').read_bytes())
    raw = bytearray(binary)
    def accessor(values, kind, size):
        raw.extend(b'\0' * (-len(raw) % 4))
        offset = len(raw)
        raw.extend(struct.pack('<' + 'f' * len(values), *values))
        doc['bufferViews'].append(dict(buffer=0, byteOffset=offset, byteLength=len(raw) - offset))
        item = dict(bufferView=len(doc['bufferViews'])-1, componentType=5126, count=len(values)//size, type=kind)
        if kind == 'SCALAR':
            item.update(min=[min(values)], max=[max(values)])
        doc['accessors'].append(item)
        return len(doc['accessors']) - 1
    index = len(doc['nodes'])
    doc['nodes'].append(dict(name='SyntheticGaze'))
    doc['scenes'][0]['nodes'].append(index)
    doc['extensions']['VRMC_vrm_animation']['lookAt'] = dict(node=index)
    animation = doc['animations'][0]
    values = [value for angle in [0, 30, -20, 0] for value in [0, math.sin(math.radians(angle)/2), 0, math.cos(math.radians(angle)/2)]]
    animation['samplers'].append(dict(input=accessor([0, .3, .7, 1], 'SCALAR', 1), output=accessor(values, 'VEC4', 4), interpolation='LINEAR'))
    animation['channels'].append(dict(sampler=len(animation['samplers'])-1, target=dict(node=index, path='rotation')))
    doc['buffers'][0]['byteLength'] = len(raw)
    motion = output / 'gaze.vrma'
    motion.write_bytes(write_glb(doc, bytes(raw)))
    inspect_vrma(motion.read_bytes())
    return vrm_path, target, motion


async def verify(fixtures, output, blender, node):
    output.mkdir(parents=True, exist_ok=True)
    assert not (output / 'report.json').exists(), 'Use a new output folder to retain previous evidence'
    originals = {path: sha(path) for path in [fixtures/'source.vrm', fixtures/'source.blend', fixtures/'tall.vrm', fixtures/'expression-step.vrma', fixtures/'walk.vrma']}
    svc = Services.create(output / 'state')
    svc.settings.update({'engines': {'blender_path': str(blender), 'node_path': str(node)}})
    project = svc.storage.create_project(name='Isolated synthetic motion bake verification', engine='web', dimension='3d')
    pid = project['id']
    def register(path, kind):
        target = svc.storage.new_asset_path(pid, kind, path.suffix, 'synthetic_bake_input')
        shutil.copyfile(path, target)
        return svc.storage.add_asset(pid, kind, target, name='Synthetic ' + path.name, source='isolated_verification')
    gaze_model, gaze_blend, gaze_motion = await gaze_fixture(svc, fixtures, output, blender)
    grounded = grounded_fixture(fixtures, output)
    cases = [
        ('expression', fixtures/'source.vrm', fixtures/'source.blend', fixtures/'expression-step.vrma', {}),
        ('corrected-tall', fixtures/'tall.vrm', None, grounded, dict(inPlace=True, heading=35, hipsOffset=-.03, plantFeet=True)),
        ('gaze', gaze_model, gaze_blend, gaze_motion, {}),
    ]
    results = []
    for name, source, working, motion, adjustment in cases:
        model_asset, motion_asset = register(source, 'model'), register(motion, 'file')
        working_asset = register(working, 'file') if working else None
        body = BakeMotion(request_id='synthetic-' + name, source_asset_id=model_asset['id'], motion_asset_id=motion_asset['id'],
            action_name='VRMA_' + name.replace('-', '_'), source_mode='working' if working else 'vrm',
            working_asset_id=working_asset['id'] if working_asset else None, adjustment=adjustment, export_fbx=True)
        first = await start_bake(svc, pid, body)
        again = await start_bake(svc, pid, body)
        assert first['id'] == again['id']
        await tasks(svc)[(pid, first['id'])]
        job = read_job(svc, pid, first['id'])
        case = output / name
        case.mkdir()
        (case / 'job.json').write_text(json.dumps(job, ensure_ascii=False, indent=2), 'utf-8')
        assert job['status'] == 'review' and job['validation']['status'] == 'passed', job
        if name == 'corrected-tall':
            assert job['sampling']['quality']['contact_intervals'] > 0, 'Fixture must actually exercise foot correction'
        for asset in job['assets']:
            shutil.copyfile(svc.storage.asset_path(pid, asset), case / ('baked' + Path(asset['path']).suffix))
        folder = svc.storage.game_dir(pid) / job['directory']
        shutil.copyfile(folder/'samples.json', case/'samples.json')
        by_suffix = {Path(asset['path']).suffix: asset for asset in job['assets']}
        exports = []
        for origin in ['vrm', 'blender']:
            exported = await export_motions(svc, pid, ExportMotions(source_asset_id=by_suffix['.vrm']['id'], clip_names=[body.action_name],
                working_asset_id=by_suffix['.blend']['id'] if origin == 'blender' else None))
            exported_asset = exported['assets'][0]
            exported_data = svc.storage.asset_path(pid, exported_asset).read_bytes()
            (case / (origin + '.vrma')).write_bytes(exported_data)
            report = exported_asset['meta']['vrma']
            assert 'blink' in report['expressions'] and not report['unexported_expressions'], report
            if name == 'gaze':
                assert report['look_at'], report
            exports.append(dict(origin=origin, report=report))
        assert (await start_bake(svc, pid, body))['assets'] == job['assets']
        results.append(dict(name=name, validation=job['validation'], sampling=job['sampling'], exports=exports))
        print(json.dumps(dict(case=name, status='passed', checks=len(job['validation']['checks'])), ensure_ascii=True), flush=True)
    assert all(sha(path) == original for path, original in originals.items())
    report = dict(status='passed', scope='Real Node, Blender 5 and file reopen checks on explicitly synthetic avatars; no paid AI providers',
                  source_preserved=True, idempotent=True, cases=results)
    (output/'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), 'utf-8')
    print(json.dumps(dict(status='passed', output=str(output), cases=len(cases)), ensure_ascii=True))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    for name in ['fixtures', 'output', 'blender', 'node']:
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    asyncio.run(verify(args.fixtures.resolve(), args.output.resolve(), args.blender.resolve(), args.node.resolve()))
