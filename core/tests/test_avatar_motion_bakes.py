"""Orchestration on explicitly synthetic adapters; real Blender has a separate opt-in check."""
import base64
import copy
import json
import threading
import time
from pathlib import Path

import pytest

from test_canvas_generation import creator  # noqa: F401
from test_avatar_animations import setup_source, source_fixture
from test_character_avatar import setup_avatar, avatar_result
from test_character_workflow import change, external, get
from ruojing import avatar_motion_bakes as baking
from ruojing.character_stages import AVATAR_STAGE
from ruojing.modeling.vrma import avatar_bone_names, export_vrma


@pytest.fixture
def adapters(creator, monkeypatch, tmp_path):
    svc = creator.app.state.services
    sampler = tmp_path / 'synthetic-sampler.mjs'
    sampler.write_text('// Synthetic adapter; never executed', 'utf-8')
    monkeypatch.setattr(baking, 'SAMPLER', sampler)
    monkeypatch.setattr(svc.blender, 'executable', lambda: 'synthetic-blender')
    monkeypatch.setattr(svc.engines['web'], 'node', lambda: 'synthetic-node')
    gate = threading.Event()
    gate.set()
    calls = []
    motion_overrides = dict(comparisons={'blend': dict(status='passed', samples=2, max_position_error_m=0)}, rest_error_m=0)

    async def sample(command, **kwargs):
        calls.append('sampler')
        data = json.loads(Path(command[-1]).read_text('utf-8'))
        folder = Path(data['output'])
        (folder / 'preview.vrm').write_bytes(Path(data['model']).read_bytes())
        (folder / 'samples.json').write_text('{}', 'utf-8')
        return 0, '__RJMOTION__' + json.dumps(dict(action_name=data['action_name'], duration=1, frames=31,
                                                quality=dict(missing_bindings=[])))

    async def blender(operation, **args):
        import asyncio
        calls.append(operation)
        while not gate.is_set():
            await asyncio.sleep(.005)
        report = dict(status='passed', checks=[dict(id='synthetic_adapter', title='Synthetic adapter only', status='passed', detail='Not real Blender evidence')],
                      warnings=[], scope='Explicitly synthetic unit adapter')
        if operation == 'motion_bake':
            Path(args['out_blend']).write_bytes(b'BLENDER-v420EXPLICITLY SYNTHETIC UNIT FIXTURE')
            Path(args['out_glb']).write_bytes((Path(args['samples']).parent / 'source.vrm').read_bytes())
            if args.get('out_fbx'):
                Path(args['out_fbx']).write_bytes(b'Explicitly synthetic FBX adapter output')
            return dict(validation={**report, **copy.deepcopy(motion_overrides)})
        assert operation == 'character_validate'
        return report

    monkeypatch.setattr(baking, 'run_process', sample)
    monkeypatch.setattr(svc.blender, 'call', blender)
    yield dict(svc=svc, gate=gate, calls=calls, motion_overrides=motion_overrides)
    gate.set()


def motion_asset(client, pid):
    _, vrm = source_fixture()
    data, _ = export_vrma(vrm, avatar_bone_names(vrm), 'walk')
    result = client.post(f'/api/projects/{pid}/uploads', json=dict(name='Synthetic walk.vrma', data=base64.b64encode(data).decode()))
    assert result.status_code == 200, result.text
    return result.json()


def wait_job(client, endpoint, identity):
    for _ in range(300):
        result = client.get(endpoint + '/' + identity)
        assert result.status_code == 200, result.text
        value = result.json()
        if value['status'] not in baking.LIVE:
            return value
        time.sleep(.01)
    pytest.fail('Synthetic background task did not finish')


def test_background_save_is_idempotent_and_does_not_apply_to_canvas(creator, adapters):
    pid, _, vrm, model = setup_source(creator)
    motion = motion_asset(creator, pid)
    endpoint = f'/api/projects/{pid}/avatar-animations/bakes'
    payload = dict(request_id='save-once', source_asset_id=model['id'], motion_asset_id=motion['id'], action_name='Synthetic_bake')
    before = creator.get(f'/api/projects/{pid}/canvas').json()
    adapters['gate'].clear()
    first = creator.post(endpoint, json=payload)
    assert first.status_code == 200, first.text
    repeated = creator.post(endpoint, json=payload)
    assert repeated.status_code == 200 and repeated.json()['id'] == first.json()['id']
    assert creator.post(endpoint, json={**payload, 'fps': 60}).status_code == 409
    adapters['gate'].set()
    job = wait_job(creator, endpoint, 'save-once')
    assert job['status'] == 'review' and job['validation']['status'] == 'passed'
    assert len(job['assets']) == 3
    assert creator.post(endpoint, json=payload).json()['assets'] == job['assets']
    assert adapters['calls'].count('sampler') == 1
    assert creator.get(f'/api/projects/{pid}/canvas').json() == before
    assert adapters['svc'].storage.asset_path(pid, model).read_bytes() == vrm
    assert creator.get(endpoint, params={'source_asset_id': job['assets'][0]['id']}).json()['jobs'][0]['id'] == job['id']


def test_changed_source_is_never_published_as_a_verified_save(creator, adapters):
    pid, _, _, model = setup_source(creator)
    motion = motion_asset(creator, pid)
    endpoint = f'/api/projects/{pid}/avatar-animations/bakes'
    payload = dict(request_id='changed-source', source_asset_id=model['id'], motion_asset_id=motion['id'], action_name='Synthetic_changed')
    adapters['gate'].clear()
    assert creator.post(endpoint, json=payload).status_code == 200
    path = adapters['svc'].storage.asset_path(pid, model)
    path.write_bytes(path.read_bytes() + b'Changed in isolated fixture')
    adapters['gate'].set()
    job = wait_job(creator, endpoint, payload['request_id'])
    assert job['status'] == 'blocked' and '来源文件已改变' in job['error']
    assert not job['assets']


def test_workflow_bake_branches_and_keeps_human_approval_and_rollback(creator, adapters):
    pid, workflow_endpoint = setup_avatar(creator)
    result = avatar_result(creator, pid)
    original = external(creator, workflow_endpoint, 'avatar', result)
    attempt = original['workflow']['versions'][0]['stages'][-1]['attempts'][-1]
    validate = creator.post(workflow_endpoint + '/validate', json={**change(creator, workflow_endpoint, 'avatar', 'check-source'), 'attempt_id': attempt['id']})
    assert validate.status_code == 200, validate.text
    approval = creator.post(workflow_endpoint + '/approve', json={**change(creator, workflow_endpoint, 'avatar', 'approve-source'), 'attempt_id': attempt['id'], 'checks': AVATAR_STAGE['checks']})
    assert approval.status_code == 200, approval.text
    original_state = approval.json()['workflow']
    original = original_state['versions'][0]
    motion = motion_asset(creator, pid)
    endpoint = f'/api/projects/{pid}/avatar-animations/bakes'
    payload = dict(request_id='workflow-save', source_asset_id=original['final_asset_id'], motion_asset_id=motion['id'], action_name='Synthetic_workflow', source_mode='working',
        workflow=dict(node_id='character', version_id=original['id'], expected_revision=original_state['revision'], attempt_id=attempt['id']))
    adapters['gate'].clear()
    started = creator.post(endpoint, json=payload)
    assert started.status_code == 200, started.text
    during = get(creator, workflow_endpoint)['workflow']
    assert during['versions'][0] == original and len(during['versions']) == 2
    assert during['versions'][1]['stages'][:-1] == original['stages'][:-1]
    assert during['versions'][1]['stages'][-1]['attempts'][-1]['status'] == 'running'
    restored = creator.post(workflow_endpoint + '/restore', json={**change(creator, workflow_endpoint, 'avatar', 'restore-during'), 'version_id': original['id']})
    assert restored.status_code == 409
    adapters['gate'].set()
    job = wait_job(creator, endpoint, payload['request_id'])
    assert job['status'] == 'review', job
    state = get(creator, workflow_endpoint)['workflow']
    branch = state['versions'][1]
    assert branch['parent_id'] == original['id'] and 'final_asset_id' not in branch
    saved = branch['stages'][-1]['attempts'][-1]
    assert saved['status'] == 'review' and saved['source'] == 'motion_bake'
    assert branch['stages'][-1]['approval'] is None
    assert saved['motion_validation']['status'] == 'passed'
    confirmed = creator.post(workflow_endpoint + '/approve', json={**change(creator, workflow_endpoint, 'avatar', 'approve-save'), 'attempt_id': saved['id'], 'checks': AVATAR_STAGE['checks']})
    assert confirmed.status_code == 200, confirmed.text
    restored = creator.post(workflow_endpoint + '/restore', json={**change(creator, workflow_endpoint, 'avatar', 'restore-after'), 'version_id': original['id']})
    assert restored.status_code == 200, restored.text
    assert restored.json()['workflow']['versions'][0] == original
    assert creator.post(endpoint, json=payload).json()['id'] == job['id']
    assert len(get(creator, workflow_endpoint)['workflow']['versions']) == 2


def test_workflow_rejects_a_model_outside_the_selected_attempt(creator, adapters):
    pid, workflow_endpoint = setup_avatar(creator)
    result = avatar_result(creator, pid)
    submitted = external(creator, workflow_endpoint, 'avatar', result)['workflow']
    another = avatar_result(creator, pid)
    motion = motion_asset(creator, pid)
    payload = dict(request_id='wrong-stage-source', source_asset_id=another['outputs'][0]['asset_id'], motion_asset_id=motion['id'], action_name='No_wrong_source',
        workflow=dict(node_id='character', version_id=submitted['active_version_id'], expected_revision=submitted['revision'],
                      attempt_id=submitted['versions'][0]['stages'][-1]['attempts'][-1]['id']))
    response = creator.post(f'/api/projects/{pid}/avatar-animations/bakes', json=payload)
    assert response.status_code == 409 and '所选版本' in response.json()['detail']
    assert len(get(creator, workflow_endpoint)['workflow']['versions']) == 1


@pytest.mark.parametrize('motion_status', ['passed', 'failed'])
def test_delivery_recheck_retains_motion_evidence_and_failed_motion_cannot_be_approved(creator, adapters, motion_status):
    pid, workflow_endpoint = setup_avatar(creator)
    submitted = external(creator, workflow_endpoint, 'avatar', avatar_result(creator, pid))['workflow']
    source = submitted['versions'][0]['stages'][-1]['attempts'][-1]
    comparison = dict(status=motion_status, samples=2, max_position_error_m=.01 if motion_status == 'failed' else 0)
    adapters['motion_overrides'].update(status=motion_status, comparisons={'blend': comparison},
        checks=[dict(id='motion_blend', title='Synthetic motion comparison', status=motion_status, detail='Isolated unit adapter')])
    motion = motion_asset(creator, pid)
    endpoint = f'/api/projects/{pid}/avatar-animations/bakes'
    payload = dict(request_id='motion-recheck', source_asset_id=source['result']['outputs'][0]['asset_id'],
        motion_asset_id=motion['id'], action_name='Synthetic_recheck', workflow=dict(node_id='character',
        version_id=submitted['active_version_id'], expected_revision=submitted['revision'], attempt_id=source['id']))
    response = creator.post(endpoint, json=payload)
    assert response.status_code == 200, response.text
    job = wait_job(creator, endpoint, payload['request_id'])
    assert job['status'] == 'review' and job['validation']['status'] == motion_status
    state = get(creator, workflow_endpoint)['workflow']
    saved = next(v for v in state['versions'] if v['id'] == state['active_version_id'])['stages'][-1]['attempts'][-1]
    original_motion = copy.deepcopy(saved['validation']['motion'])
    assert saved['validation']['comparisons']['blend'] == comparison
    assert saved['motion_validation']['motion'] == original_motion
    rechecked = creator.post(workflow_endpoint + '/validate', json={**change(creator, workflow_endpoint, 'avatar', 'recheck'), 'attempt_id': saved['id']})
    assert rechecked.status_code == 200, rechecked.text
    state = rechecked.json()['workflow']
    checked = next(v for v in state['versions'] if v['id'] == state['active_version_id'])['stages'][-1]['attempts'][-1]['validation']
    assert checked['status'] == motion_status
    assert checked['comparisons']['blend'] == comparison and checked['motion'] == original_motion
    assert checked['rest_error_m'] == 0
    approval = creator.post(workflow_endpoint + '/approve', json={**change(creator, workflow_endpoint, 'avatar', 'approve-recheck'),
        'attempt_id': saved['id'], 'checks': AVATAR_STAGE['checks']})
    assert approval.status_code == (200 if motion_status == 'passed' else 409), approval.text
