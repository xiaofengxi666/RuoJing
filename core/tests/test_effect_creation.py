import base64
import copy
import io
import json
import math

import pytest
from PIL import Image

from conftest import FakeModel, reply
from test_canvas import creator, node, remix  # noqa: F401
from ruojing.effect_composition import EffectComposition
from ruojing.llm import LLMError
from ruojing.usage import UsageLedger


def project_data(**patch):
    value = dict(name='自制星环', duration=2, layers=[dict(id='ring', name='扩散光环', type='ring',
        start=.2, duration=.8, color='#C69BFF', size=8, end_size=80),
        dict(id='spark', name='飞散火花', type='particles', count=56, duration=1.5)])
    value.update(patch)
    return value


PORTAL = dict(id='arcane/portal', name='星环传送门', kind='pixel', description='粒子向中心聚拢的光环', loop=True)
CHEST = dict(id='ruojing/coin-fountain', name='星币喷泉', kind='3d', description='金币在空中翻转并落下', loop=False)


def test_effect_picker_recommends_only_distinct_listed_presets_and_keeps_trigger(creator):
    svc = creator.app.state.services
    matches = [dict(id='invented/absent', usage='不存在的特效'), dict(id=CHEST['id'], usage='开箱时在箱口播放'),
               dict(id=CHEST['id'], usage='重复推荐'), dict(id=PORTAL['id'], usage=''),
               dict(id=PORTAL['id'], usage='遗迹入口开启后开始循环')]
    svc.model = FakeModel(lambda *_: reply(json.dumps({'matches': matches}, ensure_ascii=False)))
    body = dict(dimension='3d', context='在遗迹里开启宝箱和传送门', presets=[PORTAL, CHEST])
    assert creator.post('/api/effects/recommend', json={**body, 'project_id': 'prj_missing'}).status_code == 404
    assert creator.post('/api/effects/recommend', json={**body, 'presets': [CHEST, CHEST]}).status_code == 422
    assert not svc.model.requests
    assert creator.post('/api/effects/recommend', json=body, headers={'Authorization': 'Bearer invalid'}).status_code == 401
    result = creator.post('/api/effects/recommend', json=body)
    assert result.status_code == 200, result.text
    assert result.json() == {'matches': [matches[1], matches[-1]]}
    request, = svc.model.requests
    assert request['tools'] == []
    assert '在遗迹里开启宝箱和传送门' in request['messages'][0]['content']


def test_effect_picker_remix_is_validated_and_saves_its_reference_in_the_game_sidecar(creator):
    pid = remix(creator)
    svc = creator.app.state.services
    recipe = project_data(duration=1, dimension='3d', layers=[dict(id='shine', name='蓝色扬尘', type='particles', duration=.8, color='#77ccff')])
    svc.model = FakeModel(lambda *_: reply(json.dumps({'composition': recipe})))
    body = dict(project_id=pid, dimension='3d', context='开启宝箱的奖励反馈', preset=CHEST, prompt='金光改成冰蓝色')
    invalid = creator.post('/api/effects/remix', json={**body, 'preset': {**CHEST, 'id': '../unsafe'}})
    assert invalid.status_code == 422 and not svc.model.requests
    response = creator.post('/api/effects/remix', json=body)
    assert response.status_code == 200, response.text
    result = response.json()['composition']
    assert result['dimension'] == '3d' and result['layers'][0]['color'] == '#77ccff'
    prompt = svc.model.requests[0]['messages'][0]['content']
    assert all(value in prompt for value in [CHEST['id'], CHEST['description'], body['context'], body['prompt']])
    assert UsageLedger(svc.storage).list(pid)[-1]['purpose'] == 'effect_remix'
    recipe['layers'][0]['enabled'] = False
    assert creator.post('/api/effects/remix', json=body).status_code == 422
    assert not creator.get(f'/api/projects/{pid}/assets').json()

    image = io.BytesIO()
    Image.new('RGBA', (1536, 1280), (119, 204, 255, 120)).save(image, 'PNG')
    sheet = dict(effect_id='custom/composed', name=result['name'], dimension='3d', style='smooth',
                 frame_width=256, frame_height=256, frames=30, columns=6, loop=False, origin=[128, 128],
                 composition=result, reference_effect_id=CHEST['id'])
    upload = dict(name='冰蓝宝箱.png', data=base64.b64encode(image.getvalue()).decode(), pixel_effect=sheet,
                  request_id='effect-remix-retry')
    url = f'/api/projects/{pid}/uploads'
    saved = creator.post(url, json=upload)
    assert saved.status_code == 200, saved.text
    asset = saved.json()
    assert creator.post(url, json=upload).json()['id'] == asset['id']
    assert asset['meta']['pixel_effect']['reference_effect_id'] == CHEST['id']
    _, _, sidecar = svc.import_asset_snapshot(pid, asset['id'], 'assets/fx/chest.png')
    data = json.loads((svc.storage.game_dir(pid) / sidecar[0]).read_text('utf-8'))
    assert data['reference_effect_id'] == CHEST['id'] and data['composition'] == result


def test_ai_creates_editable_project_using_canvas_model_and_records_usage_without_changing_canvas(creator):
    pid = remix(creator)
    svc = creator.app.state.services
    svc.settings.update({'llm': {'role_models': {'canvas': 'effect-canvas-model'}}})
    svc.model = FakeModel(lambda messages, tools: reply(json.dumps({'summary': '先蓄力，再展开光环与火花', 'composition': project_data()}, ensure_ascii=False)))
    url = f'/api/projects/{pid}/canvas'
    before = creator.put(url, json={'doc': {'nodes': [node('fx', 'effect')]}}).json()
    response = creator.post(f'{url}/effects/compose', json={'prompt': '制作扩散光环，配合金色火花', 'model_policy': 'quality'})
    assert response.status_code == 200, response.text
    result = response.json()
    composition = EffectComposition.model_validate(result['composition']).model_dump()
    assert len(composition['layers']) == 2 and composition['layers'][1]['count'] == 56
    assert composition['layers'][0]['color'] == '#c69bff'
    assert creator.get(url).json()['revision'] == before['revision']
    assert creator.get(f'/api/projects/{pid}/assets').json() == []
    request, = svc.model.requests
    assert request['model'] == 'effect-canvas-model' and request['tools'] == []
    assert '制作扩散光环，配合金色火花' in request['messages'][0]['content']
    usage = UsageLedger(svc.storage).list(pid)[-1]
    assert usage['purpose'] == 'canvas_effect_create' and usage['prompt_tokens'] == 10


def test_ai_can_modify_an_existing_authored_project_but_does_not_apply_its_draft(creator):
    pid = remix(creator)
    previous = EffectComposition.model_validate(project_data()).model_dump()
    answer = copy.deepcopy(previous); answer['layers'][0]['color'] = '#0088ff'
    creator.app.state.services.model = FakeModel(lambda messages, tools: reply(json.dumps({'composition': answer})))
    url = f'/api/projects/{pid}/canvas'
    response = creator.post(f'{url}/effects/compose', json={'prompt': '将光环变蓝，其余不动', 'composition': previous})
    assert response.status_code == 200, response.text
    assert response.json()['composition']['layers'][0]['color'] == '#0088ff'
    prompt = creator.app.state.services.model.requests[0]['messages'][0]['content']
    assert '自制星环' in prompt and '56' in prompt and 'ring' in prompt
    assert creator.get(url).json()['doc'] is None


@pytest.mark.parametrize('answer', [
    {'composition': {'effect_id': 'holy/heal'}}, {'composition': project_data(duration=8)},
    {'composition': project_data(layers=[])}, {'composition': project_data(layers=[dict(id='a', name='a', type='ring', start=1.8, duration=1)])},
    {'composition': project_data(layers=[dict(id='a', name='a', type='particles', count=100000)])},
    {'composition': project_data(layers=[dict(id='a', name='a', type='ring', script='alert(1)')])},
    {'composition': project_data(layers=[dict(id='a', name='a', type='ring', enabled=False)])},
    {'composition': project_data(dimension='3d', style='pixel')}, [], 'not-json',
])
def test_invalid_ai_output_never_becomes_a_preset_or_overwrites_a_result(creator, answer):
    pid = remix(creator)
    creator.app.state.services.model = FakeModel(lambda messages, tools: reply(json.dumps(answer) if answer != 'not-json' else 'not-json'))
    response = creator.post(f'/api/projects/{pid}/canvas/effects/compose', json={'prompt': '制作特效'})
    assert response.status_code == (422 if isinstance(answer, dict) else 502), response.text
    assert creator.get(f'/api/projects/{pid}/canvas').json()['doc'] is None


@pytest.mark.parametrize('error, status', [(LLMError('测试服务不可用'), 502), (TimeoutError(), 504)])
def test_ai_creation_failure_is_actionable_and_keeps_existing_project(creator, error, status):
    pid = remix(creator)
    def fail(messages, tools):
        raise error
    creator.app.state.services.model = FakeModel(fail)
    response = creator.post(f'/api/projects/{pid}/canvas/effects/compose', json={'prompt': '制作特效'})
    assert response.status_code == status, response.text
    assert UsageLedger(creator.app.state.services.storage).list(pid)[-1]['status'] == 'failed'


@pytest.mark.parametrize('patch', [
    dict(layers=[dict(id='a', name='a', type='particles', count=120)] * 13),
    dict(layers=[dict(id=f'p{i}', name='p', type='particles', count=120) for i in range(6)]),
    dict(layers=[dict(id='x', name='x', type='ring', color='red')]),
])
def test_bad_import_is_rejected_before_model_call(creator, patch):
    pid = remix(creator)
    model = FakeModel(lambda *_: pytest.fail('Invalid input must not invoke model'))
    creator.app.state.services.model = model
    response = creator.post(f'/api/projects/{pid}/canvas/effects/compose', json={'prompt': '制作特效', 'composition': project_data(**patch)})
    assert response.status_code == 422 and model.requests == []


@pytest.mark.parametrize('dimension, style', [('2d', 'smooth'), ('2d', 'pixel'), ('3d', 'smooth')])
def test_custom_atlas_round_trip_preserves_project_without_pixelfx_attribution_and_compiles_exact_recipe(creator, dimension, style):
    pid = remix(creator)
    composition = EffectComposition.model_validate(project_data(dimension=dimension, style=style)).model_dump()
    size = 64 if style == 'pixel' else 256
    frames = 60; columns = math.ceil(math.sqrt(frames)); rows = math.ceil(frames / columns)
    image = io.BytesIO(); Image.new('RGBA', (size * columns, size * rows), (210, 100, 250, 90)).save(image, 'PNG')
    options = dict(palette='original', speed=1, mirror=False, seed=4)
    sheet = dict(format='pixelfx-spritesheet', version=1, effect_id='custom/composed', name=composition['name'],
        dimension=dimension, style=style, frame_width=size, frame_height=size, frames=frames, columns=columns,
        fps=30, loop=False, origin=[size // 2, size // 2], options=options, composition=composition)
    uploaded = creator.post(f'/api/projects/{pid}/uploads', json={'name': '我的特效.png', 'data': base64.b64encode(image.getvalue()).decode(), 'pixel_effect': sheet})
    assert uploaded.status_code == 200, uploaded.text
    asset = uploaded.json(); assert asset['source'] == 'effect_custom'
    meta = asset['meta']['pixel_effect']
    assert meta['composition'] == composition and meta['source'] == '用户制作'
    assert not any(key in meta for key in ['license', 'attribution', 'library_version'])
    recipe = dict(effect_id='custom/composed', options=options, composition=composition)
    data = dict(**recipe, asset_id=asset['id'], rendered=copy.deepcopy(recipe),
        prompt='修改火花的颜色', ai_draft=dict(composition=composition, prompt='新的描述', summary='未采用草稿'))
    url = f'/api/projects/{pid}/canvas'
    saved = creator.put(url, json={'doc': {'nodes': [node('fx', 'effect', data=data)]}})
    assert saved.status_code == 200, saved.text
    loaded = creator.get(url).json()['doc']['nodes'][0]['data']
    assert loaded['composition'] == loaded['ai_draft']['composition'] == composition
    instructions = creator.post(f'{url}/compile').json()['tasks'][0]['instructions']
    assert all(value in instructions for value in ['custom/composed', asset['id'], '飞散火花', '56'])
    assert '旧图集' not in instructions and '未采用草稿' not in instructions
    loaded['composition']['layers'][0]['start'] = .3
    assert creator.put(url, json={'doc': {'nodes': [node('fx', 'effect', data=loaded)]}, 'expected_revision': saved.json()['revision']}).status_code == 200
    assert '旧图集' in creator.post(f'{url}/compile').json()['tasks'][0]['instructions']
    sheet['frames'] -= 1
    assert creator.post(f'/api/projects/{pid}/uploads', json={'name': 'wrong.png', 'data': base64.b64encode(image.getvalue()).decode(), 'pixel_effect': sheet}).status_code == 422
