"""Independent VRMA assets; labelled synthetic data for format and API contracts."""
import asyncio
import base64
import copy
import hashlib
import struct
from pathlib import Path

import pytest

from test_canvas_generation import creator, node, project  # noqa: F401
from scripts.avatar_fixture import avatar_fixture
from ruojing.modeling.gltf import read_glb, write_glb
from ruojing.modeling.blender import BlenderError
from ruojing.modeling.vrm import AvatarMeta, export_avatar, accessor_values
from ruojing.modeling.vrma import avatar_bone_names, export_vrma, inspect_vrma
from ruojing.runtime.tools import ToolContext
from ruojing.tools.character_avatar import export_character_motion
from ruojing.avatar_animations import ExportMotions


def source_fixture():
    source, config = avatar_fixture()
    doc, raw = read_glb(source)
    next(n for n in doc['nodes'] if n.get('name') == 'hips')['translation'] = [0, 1, 0]
    source = write_glb(doc, raw)
    vrm, _ = export_avatar(source, AvatarMeta(name='Synthetic motion fixture', authors=['Isolated test']), config)
    return source, vrm


def test_export_is_a_standalone_motion_with_actual_samples_and_no_geometry():
    _, vrm = source_fixture()
    original = hashlib.sha256(vrm).hexdigest()
    data, report = export_vrma(vrm, avatar_bone_names(vrm), 'walk')
    doc, binary = read_glb(data)
    assert not any(key in doc for key in ('meshes', 'skins', 'images', 'textures', 'materials'))
    assert report['clips'][0]['name'] == 'walk' and report['clips'][0]['duration'] > 0
    assert inspect_vrma(data)['humanoid_bones'] == 15
    assert len(data) < len(vrm) and binary
    assert hashlib.sha256(vrm).hexdigest() == original


@pytest.mark.parametrize('kind', ['ordinary_glb', 'missing_clip', 'zero_hips', 'cubic'])
def test_unsupported_motion_inputs_are_actionable_errors(kind):
    source, vrm = source_fixture()
    if kind == 'ordinary_glb':
        with pytest.raises(ValueError, match='VRMC_vrm_animation'):
            inspect_vrma(source)
        return
    if kind == 'missing_clip':
        with pytest.raises(ValueError, match='没有该动作'):
            export_vrma(vrm, avatar_bone_names(vrm), 'not-authored')
        return
    data, _ = export_vrma(vrm, avatar_bone_names(vrm), 'walk')
    doc, binary = read_glb(data)
    if kind == 'zero_hips':
        index = doc['extensions']['VRMC_vrm_animation']['humanoid']['humanBones']['hips']['node']
        doc['nodes'][index]['translation'] = [0,0,0]
    else:
        doc['animations'][0]['samplers'][0]['interpolation'] = 'CUBICSPLINE'
    with pytest.raises(ValueError):
        inspect_vrma(write_glb(doc, binary))


def test_step_interpolation_and_multi_clip_import_are_retained():
    _, vrm = source_fixture()
    data, _ = export_vrma(vrm, avatar_bone_names(vrm), 'walk')
    doc, binary = read_glb(data)
    doc['animations'][0]['samplers'][0]['interpolation'] = 'STEP'
    doc['animations'].append(copy.deepcopy(doc['animations'][0]))
    doc['animations'][1]['name'] = 'walk alternate'
    report = inspect_vrma(write_glb(doc, binary))
    assert [clip['name'] for clip in report['clips']] == ['walk', 'walk alternate']


@pytest.mark.parametrize('offset', [0, .2])
def test_constant_nonhip_translation_must_match_the_rest_pose(offset):
    _, vrm = source_fixture()
    doc, binary = read_glb(vrm)
    head = doc['extensions']['VRMC_vrm']['humanoid']['humanBones']['head']['node']
    animation = next(a for a in doc['animations'] if a['name'] == 'walk')
    time = animation['samplers'][0]['input']
    count = doc['accessors'][time]['count']
    rest = doc['nodes'][head]['translation']
    values = [rest[0]+offset, rest[1], rest[2]] * count
    raw = bytearray(binary); raw.extend(b'\0'*(-len(raw)%4)); start = len(raw)
    raw.extend(struct.pack('<'+'f'*len(values), *values))
    doc['bufferViews'].append(dict(buffer=0, byteOffset=start, byteLength=len(raw)-start))
    doc['accessors'].append(dict(bufferView=len(doc['bufferViews'])-1, componentType=5126, count=count, type='VEC3'))
    animation['samplers'].append(dict(input=time, output=len(doc['accessors'])-1))
    animation['channels'].append(dict(sampler=len(animation['samplers'])-1, target=dict(node=head, path='translation')))
    doc['buffers'][0]['byteLength'] = len(raw)
    animated = write_glb(doc, bytes(raw))
    if offset:
        with pytest.raises(ValueError, match='非 hips 位移'):
            export_vrma(animated, avatar_bone_names(vrm), 'walk')
    else:
        assert export_vrma(animated, avatar_bone_names(vrm), 'walk')[1]['clips'][0]['name'] == 'walk'


def setup_source(client):
    pid, _ = project(client, [node('motion-model', 'model3d', prompt='Isolated motion test')])
    source, vrm = source_fixture()
    response = client.post(f'/api/projects/{pid}/uploads', json=dict(name='Synthetic.vrm', data=base64.b64encode(vrm).decode()))
    assert response.status_code == 200, response.text
    return pid, source, vrm, response.json()


def test_vrma_upload_persists_an_animation_file_without_replacing_a_model(creator):
    pid, _, vrm, asset = setup_source(creator)
    before = creator.get(f'/api/projects/{pid}/canvas').json()
    data, _ = export_vrma(vrm, avatar_bone_names(vrm), 'walk')
    response = creator.post(f'/api/projects/{pid}/uploads', json=dict(name='walk.vrma', data=base64.b64encode(data).decode()))
    assert response.status_code == 200, response.text
    result = response.json()
    assert result['kind'] == 'file' and result['meta']['vrma']['clips'][0]['name'] == 'walk'
    assert result['id'] != asset['id'] and creator.get(f'/api/projects/{pid}/canvas').json() == before
    invalid = creator.post(f'/api/projects/{pid}/uploads', json=dict(name='wrong.vrma', data=base64.b64encode(vrm).decode()))
    assert invalid.status_code == 400


def test_export_api_and_agent_tool_reuse_unchanged_motion_assets(creator):
    pid, _, vrm, asset = setup_source(creator)
    payload = dict(source_asset_id=asset['id'], clip_names=['idle', 'walk'])
    endpoint = f'/api/projects/{pid}/avatar-animations/export'
    response = creator.post(endpoint, json=payload)
    assert response.status_code == 200, response.text
    result = response.json()['assets']
    assert [a['name'] for a in result] == ['idle.vrma', 'walk.vrma']
    assert creator.post(endpoint, json=payload).json()['assets'] == result
    svc = creator.app.state.services
    ctx = ToolContext(services=svc, project_id=pid)
    tool_result = asyncio.run(export_character_motion(ctx, ExportMotions(**payload)))
    assert tool_result['assets'] == result
    assert svc.storage.asset_path(pid, asset).read_bytes() == vrm
    count = len(svc.storage.list_assets(pid))
    failed = creator.post(endpoint, json={**payload, 'clip_names': ['walk', 'missing']})
    assert failed.status_code == 400 and len(svc.storage.list_assets(pid)) == count


def test_blender_export_preserves_source_and_records_provenance(creator, monkeypatch):
    pid, glb, _, asset = setup_source(creator)
    svc = creator.app.state.services
    working = svc.storage.game_dir(pid) / 'motion-source.blend'
    working.write_bytes(b'Clearly labelled synthetic Blender adapter fixture')
    before = working.read_bytes()
    async def export(operation, **args):
        assert operation == 'avatar_source' and Path(args['path']) == working
        Path(args['out_glb']).write_bytes(glb)
    monkeypatch.setattr(svc.blender, 'executable', lambda: 'synthetic')
    monkeypatch.setattr(svc.blender, 'call', export)
    endpoint = f'/api/projects/{pid}/avatar-animations/export'
    payload = dict(source_asset_id=asset['id'], clip_names=['walk'], working_file=working.name)
    response = creator.post(endpoint, json=payload)
    assert response.status_code == 200, response.text
    result = response.json()['assets'][0]
    assert result['meta']['provenance']['source_mode'] == 'blender'
    assert working.read_bytes() == before
    async def changing(operation, **args):
        await export(operation, **args)
        working.write_bytes(before+b' Changed while exporting')
    monkeypatch.setattr(svc.blender, 'call', changing)
    assert creator.post(endpoint, json=payload).status_code == 409
    assert not list((svc.storage.project_dir(pid)/'runtime/vrma-exports').glob('*.glb'))


def test_blender_failure_returns_an_actionable_error_without_publishing(creator, monkeypatch):
    pid, _, _, asset = setup_source(creator)
    svc = creator.app.state.services
    working = svc.storage.game_dir(pid)/'synthetic-failure.blend'
    working.write_bytes(b'Clearly labelled adapter test; not a Blender file')
    count = len(svc.storage.list_assets(pid))
    async def failed(*args, **kwargs):
        raise BlenderError('Synthetic Blender adapter could not export the saved action')
    monkeypatch.setattr(svc.blender, 'executable', lambda: 'synthetic')
    monkeypatch.setattr(svc.blender, 'call', failed)
    response = creator.post(f'/api/projects/{pid}/avatar-animations/export', json=dict(
        source_asset_id=asset['id'], clip_names=['walk'], working_file=working.name))
    assert response.status_code == 400 and 'Blender 动作导出失败' in response.json()['detail']
    assert len(svc.storage.list_assets(pid)) == count


def animated_faces(vrm, *, controls=False):
    """Explicit, isolated curves with known weights; these are not production captures."""
    doc, binary = read_glb(vrm)
    raw = bytearray(binary)
    animation = next(a for a in doc['animations'] if a['name'] == 'walk')
    def packed(values, kind, size):
        raw.extend(b'\0' * (-len(raw) % 4))
        start = len(raw)
        raw.extend(struct.pack('<'+'f'*len(values), *values))
        doc['bufferViews'].append(dict(buffer=0, byteOffset=start, byteLength=len(raw)-start))
        item = dict(bufferView=len(doc['bufferViews'])-1, componentType=5126, count=len(values)//size, type=kind)
        if kind == 'SCALAR':
            item.update(min=[min(values)], max=[max(values)])
        doc['accessors'].append(item)
        return len(doc['accessors'])-1
    times = packed([0, .5, 1], 'SCALAR', 1)
    def channel(node, path, values, kind, size):
        animation['samplers'].append(dict(input=times, output=packed(values, kind, size), interpolation='STEP'))
        animation['channels'].append(dict(sampler=len(animation['samplers'])-1, target=dict(node=node, path=path)))
    if controls:
        index = len(doc['nodes'])
        doc['nodes'].extend([dict(name='RJ_Expression_blink', extras=dict(ruojing_vrma_expression='blink', ruojing_vrma_expression_group='preset')),
                            dict(name='RJ_LookAt', extras=dict(ruojing_vrma_look_at=True))])
        doc['scenes'][0]['nodes'].extend([index, index+1])
        channel(index, 'translation', [0,0,0, .8,0,0, .2,0,0], 'VEC3', 3)
        channel(index+1, 'rotation', [0,0,0,1, 0,.6,0,.8, 0,0,0,1], 'VEC4', 4)
    else:
        expression = doc['extensions']['VRMC_vrm']['expressions']['preset']['blink']
        bind = expression['morphTargetBinds'][0]
        names = doc['meshes'][doc['nodes'][bind['node']]['mesh']]['extras']['targetNames']
        channel(bind['node'], 'weights', [value if i == bind['index'] else 0 for value in [0, .8, .2] for i in range(len(names))], 'SCALAR', 1)
    doc['buffers'][0]['byteLength'] = len(raw)
    return write_glb(doc, bytes(raw))


@pytest.mark.parametrize('from_blender', [False, True])
def test_morph_weights_become_actual_logical_expression_tracks(from_blender):
    _, vrm = source_fixture()
    source = animated_faces(vrm)
    if from_blender:
        doc, binary = read_glb(source)
        doc['extensions'].pop('VRMC_vrm')
        source = write_glb(doc, binary)
    exported, report = export_vrma(source, avatar_bone_names(vrm), 'walk', avatar=vrm)
    assert 'blink' in report['expressions'] and not report['unexported_expressions']
    doc, raw = read_glb(exported)
    node = doc['extensions']['VRMC_vrm_animation']['expressions']['preset']['blink']['node']
    animation = doc['animations'][0]
    sampler = next(animation['samplers'][c['sampler']] for c in animation['channels'] if c['target']['node'] == node)
    assert sampler['interpolation'] == 'STEP'
    assert [row[0] for row in accessor_values(doc, raw, sampler['output'])] == pytest.approx([0,.8,.2])


def test_ambiguous_expression_bindings_are_reported_instead_of_invented():
    _, vrm = source_fixture()
    source = animated_faces(vrm)
    doc, raw = read_glb(source)
    expressions = doc['extensions']['VRMC_vrm']['expressions']
    expressions['custom'] = dict(ambiguous=copy.deepcopy(expressions['preset']['blink']))
    _, report = export_vrma(write_glb(doc, raw), avatar_bone_names(vrm), 'walk')
    assert 'blink' not in report['expressions']
    assert {item['name'] for item in report['unexported_expressions']} == {'blink', 'ambiguous'}
    assert all('重叠' in item['reason'] for item in report['unexported_expressions'])


def test_tagged_controls_roundtrip_expression_and_gaze_without_meshes():
    _, vrm = source_fixture()
    source = animated_faces(vrm, controls=True)
    exported, report = export_vrma(source, avatar_bone_names(vrm), 'walk')
    assert report['look_at'] and report['expressions'] == ['blink']
    assert not report['unexported_expressions']
    doc, _ = read_glb(exported)
    assert not any(key in doc for key in ['meshes','skins','textures'])
    assert 'lookAt' in doc['extensions']['VRMC_vrm_animation']
