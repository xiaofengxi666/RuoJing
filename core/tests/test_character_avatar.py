"""VRM structure, workflow gates and tool provenance on labelled isolated fixtures."""
import asyncio
import base64

import pytest

from test_canvas_generation import creator, node, project, PNG  # noqa: F401
from test_character_workflow import artifacts, approve, change, external, get
from ruojing.character_stages import STAGES, AVATAR_STAGE
from ruojing.character_workflow import CharacterWorkflows
from ruojing.modeling.gltf import read_glb, write_glb
from ruojing.modeling.vrm import AvatarMeta, LookAtConfig, export_avatar, validate_avatar
from ruojing.runtime.tools import ToolContext, ToolFailure
from ruojing.tools.character_avatar import InspectAvatar, ExportAvatar, inspect_character_avatar, export_character_avatar
from scripts.avatar_fixture import avatar_fixture

META = AvatarMeta(name='Synthetic test avatar', authors=['Isolated test fixture'])


def test_export_preserves_real_binary_and_adds_bound_expressions_physics_and_metadata():
    source, config = avatar_fixture()
    result, report = export_avatar(source, META, config)
    before, binary = read_glb(source)
    doc, after = read_glb(result)
    assert binary == after
    for key in ('nodes', 'meshes', 'skins', 'animations', 'accessors', 'bufferViews'):
        assert doc[key] == before[key]
    assert report['humanoid_bones'] == 15 and report['spring_chains'] == 1
    assert report['expressions'] == ['blink', 'aa']
    assert doc['extensions']['VRMC_vrm']['meta']['authors'] == META.authors
    assert validate_avatar(result)['mtoon_materials'] == len(doc['materials'])


@pytest.mark.parametrize('missing', ['head', 'leftHand', 'hips'])
def test_required_human_bones_are_not_invented(missing):
    source, config = avatar_fixture()
    config.humanoid.pop(missing)
    with pytest.raises(ValueError, match='必需骨骼'):
        export_avatar(source, META, config)


@pytest.mark.parametrize('look_type', ['bone', 'expression'])
def test_gaze_requires_real_eye_bones_or_directional_morph_bindings(look_type):
    source, config = avatar_fixture()
    config.look_at = LookAtConfig(type=look_type)
    with pytest.raises(ValueError, match='视线'):
        export_avatar(source, META, config)


def test_morphs_must_really_change_vertices_and_springs_must_have_weight_and_length():
    source, config = avatar_fixture()
    doc, raw = read_glb(source)
    for mesh in doc['meshes']:
        for primitive in mesh['primitives']:
            primitive.pop('targets')
    with pytest.raises(ValueError, match='形态键'):
        export_avatar(write_glb(doc, raw), META, config)
    doc, raw = read_glb(source)
    next(n for n in doc['nodes'] if n['name'] == 'accessoryTip')['translation'] = [0, 0, 0]
    with pytest.raises(ValueError, match='非零距离'):
        export_avatar(write_glb(doc, raw), META, config)
    config.springs[0].joints = ['spine', 'head']
    with pytest.raises(ValueError, match='人形主骨架'):
        export_avatar(source, META, config)
    source, config = avatar_fixture()
    config.springs = []
    with pytest.raises(ValueError, match='摆动物理'):
        export_avatar(source, META, config)
    config.physics_required = False
    assert export_avatar(source, META, config)[1]['spring_chains'] == 0


def test_import_checks_each_spring_joint_and_the_actual_mtoon_material():
    source, config = avatar_fixture()
    data, _ = export_avatar(source, META, config)
    doc, binary = read_glb(data)
    doc['extensions']['VRMC_springBone']['springs'][0]['joints'][1]['dragForce'] = 2
    with pytest.raises(ValueError):
        validate_avatar(write_glb(doc, binary))
    doc, binary = read_glb(data)
    doc['materials'][0]['extensions']['VRMC_materials_mtoon']['shadingToonyFactor'] = 3
    with pytest.raises(ValueError, match='材质参数'):
        validate_avatar(write_glb(doc, binary))


def setup_avatar(client):
    pid, revision = project(client, [node('character', 'model3d', prompt='Synthetic VRM workflow test')])
    ref = client.post(f'/api/projects/{pid}/uploads', json=dict(name='synthetic.png', data=base64.b64encode(PNG).decode())).json()
    endpoint = f'/api/projects/{pid}/canvas/character/character-workflow'
    response = client.post(endpoint, json=dict(request_id='create-avatar', expected_canvas_revision=revision,
        reference_asset_id=ref['id'], brief='Isolated synthetic avatar', candidate_count=1, delivery='vrm', avatar_meta=META.model_dump()))
    assert response.status_code == 200, response.text
    for index, spec in enumerate(STAGES):
        result = artifacts(client, pid, index, 1)
        external(client, endpoint, spec['id'], result)
        approve(client, endpoint, index, {o['slot']: o['asset_id'] for o in result['outputs']} if index == 1 else {})
    return pid, endpoint


def avatar_result(client, pid, meta=META):
    source, config = avatar_fixture()
    content, _ = export_avatar(source, meta, config)
    svc = client.app.state.services
    target = svc.storage.new_asset_path(pid, 'model', '.vrm', 'synthetic_avatar')
    target.write_bytes(content)
    asset = svc.storage.add_asset(pid, 'model', target, name='Synthetic avatar fixture', source='isolated_test')
    working = svc.storage.game_dir(pid) / 'avatar.blend'
    working.write_bytes(b'BLENDER-v420EXPLICITLY SYNTHETIC HEADER FIXTURE')
    return dict(outputs=[dict(slot='model', asset_id=asset['id'])], summary='Isolated fixture, not production evidence', working_file='avatar.blend')


def test_seventh_stage_requires_its_own_validation_and_explicit_approval(creator, monkeypatch):
    pid, endpoint = setup_avatar(creator)
    version = get(creator, endpoint)['workflow']['versions'][0]
    assert len(version['stages']) == 7 and not version.get('final_asset_id')
    wrong = avatar_result(creator, pid, AvatarMeta(name='Other author', authors=['Other']))
    assert creator.post(endpoint+'/external', json={**change(creator, endpoint, 'avatar', 'wrong-meta'), 'result': wrong}).status_code == 400
    result = avatar_result(creator, pid)
    submitted = external(creator, endpoint, 'avatar', result)
    attempt = submitted['workflow']['versions'][0]['stages'][-1]['attempts'][-1]
    assert attempt['result']['avatar_report']['expressions'] == ['blink', 'aa']
    assert creator.post(endpoint+'/avatar-settings', json={**change(creator, endpoint, 'avatar', 'locked-meta'), 'avatar_meta': META.model_dump()}).status_code == 409
    def confirmation():
        return {**change(creator, endpoint, 'avatar', 'approve-avatar'), 'attempt_id': attempt['id'], 'checks': AVATAR_STAGE['checks']}
    assert creator.post(endpoint+'/approve', json=confirmation()).status_code == 409
    async def check(*args, **kwargs):
        assert kwargs['stage'] == 'avatar' and kwargs['model'].endswith('.vrm')
        return dict(status='passed', checks=[], warnings=[], scope='Synthetic adapter; real Blender verified in opt-in script')
    svc = creator.app.state.services
    monkeypatch.setattr(svc.blender, 'executable', lambda: 'isolated-test')
    monkeypatch.setattr(svc.blender, 'call', check)
    validation = creator.post(endpoint+'/validate', json={**change(creator, endpoint, 'avatar', 'validate-avatar'), 'attempt_id': attempt['id']})
    assert validation.status_code == 200, validation.text
    response = creator.post(endpoint+'/approve', json=confirmation())
    assert response.status_code == 200, response.text
    original = response.json()['workflow']['versions'][0]
    frozen = svc.storage.asset_path(pid, svc.storage.get_asset(pid, original['final_asset_id']))
    assert frozen.suffix == '.vrm' and frozen.read_bytes().startswith(b'glTF')
    branch = creator.post(endpoint+'/fork', json=change(creator, endpoint, 'avatar', 'fork-avatar'))
    assert branch.status_code == 200, branch.text
    second = branch.json()['workflow']['versions'][-1]
    assert second['stages'][:-1] == original['stages'][:-1] and not second.get('final_asset_id')
    assert not second['stages'][-1]['attempts']
    restored = creator.post(endpoint+'/restore', json={**change(creator, endpoint, 'avatar', 'restore-avatar'), 'version_id': original['id']})
    assert restored.status_code == 200, restored.text
    assert restored.json()['workflow']['active_version_id'] == original['id']


def test_avatar_tools_preserve_source_and_reject_changed_or_replaced_attempts(creator, monkeypatch):
    pid, endpoint = setup_avatar(creator)
    svc = creator.app.state.services
    source, config = avatar_fixture()
    manager = CharacterWorkflows(svc)
    state = manager.read(pid, 'character')
    version = state['versions'][0]
    # Isolated tool context; no remote model and no user record is represented as generated.
    phase = version['stages'][-1]
    phase['attempts'].append(dict(id='fixture-attempt', run_id='fixture-run', status='running'))
    manager.save(state)
    context = dict(node_id='character', version_id=version['id'], stage='avatar', attempt_id='fixture-attempt')
    ctx = ToolContext(services=svc, project_id=pid, run_id='fixture-run', state={'character_stage': context})
    working = svc.storage.game_dir(pid) / 'avatar.blend'
    working.write_bytes(b'Synthetic source bytes, not a valid blend')
    before = working.read_bytes()
    async def export(operation, **args):
        assert operation == 'avatar_source'
        from pathlib import Path
        Path(args['out_glb']).write_bytes(source)
    monkeypatch.setattr(svc.blender, 'call', export)
    inspection = asyncio.run(inspect_character_avatar(ctx, InspectAvatar(working_file='avatar.blend')))
    args = ExportAvatar(source_asset_id=inspection['source_asset_id'], config=config)
    output = asyncio.run(export_character_avatar(ctx, args))
    assert asyncio.run(export_character_avatar(ctx, args))['asset_id'] == output['asset_id']
    assert working.read_bytes() == before and phase.get('approval') is None
    working.write_bytes(before+b'Changed')
    with pytest.raises(ToolFailure, match='重新 inspect'):
        asyncio.run(export_character_avatar(ctx, args))
    working.write_bytes(before)
    state = manager.read(pid, 'character'); state['versions'][0]['stages'][-1]['attempts'][-1]['id'] = 'replacement'
    manager.save(state)
    with pytest.raises(ToolFailure, match='替代'):
        asyncio.run(export_character_avatar(ctx, args))
