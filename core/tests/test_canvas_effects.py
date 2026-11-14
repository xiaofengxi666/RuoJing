import base64
import io

import pytest
from PIL import Image

from test_canvas import creator, node, remix  # noqa: F401


def test_effect_node_and_workbench_round_trip_with_sync_snapshot(creator):
    pid = remix(creator)
    data = dict(effect_id='ruojing/energy-bolt', description='击中敌人时播放',
                options=dict(palette='frost', speed=.5, mirror=True, seed=42),
                asset_id='effect_asset', workbench=dict(background='checker'))
    data['rendered'] = {key: data[key] for key in ('effect_id', 'options')}
    response = creator.put(f'/api/projects/{pid}/canvas', json={'doc': {
        'nodes': [node('effect', 'effect', data=data, synced=data), node('rule', 'rule')],
        'edges': [dict(id='relation', **{'from': 'effect', 'to': 'rule'}, kind='influence')],
    }})
    assert response.status_code == 200, response.text
    saved = creator.get(f'/api/projects/{pid}/canvas').json()['doc']['nodes'][0]
    assert saved['data'] == data and saved['synced'] == data
    assert 'canvas.json' not in creator.app.state.services.storage.list_game_files(pid)


@pytest.mark.parametrize('data', [
    {'effect_id': '../invalid'}, {'options': {'speed': 3}}, {'options': {'palette': 'unknown'}},
    {'options': {'seed': -1}}, {'options': {'seed': 2147483648}},
    {'workbench': {'background': 'unknown'}}, {'asset_id': '../../file'},
    {'rendered': {'effect_id': 'invalid'}}, {'description': 'x' * 1501},
])
def test_effect_import_rejects_invalid_render_parameters(creator, data):
    pid = remix(creator)
    response = creator.post(f'/api/projects/{pid}/canvas/validate', json={'doc': {'nodes': [node('fx', 'effect', data=data)]}})
    assert response.status_code == 422, response.text
    assert creator.get(f'/api/projects/{pid}/canvas').json()['doc'] is None


def test_effect_defaults_and_preview_do_not_submit_generation(creator):
    pid = remix(creator)
    saved = creator.put(f'/api/projects/{pid}/canvas', json={'doc': {'nodes': [node('fx', 'effect')]}})
    assert saved.status_code == 200, saved.text
    data = creator.get(f'/api/projects/{pid}/canvas').json()['doc']['nodes'][0]['data']
    assert data == dict(effect_id='impacts/hit-spark', options=dict(palette='original', speed=1, mirror=False, seed=4),
                        description='', asset_id=None, rendered=None, workbench=dict(background='dark'))
    assert creator.get(f'/api/projects/{pid}/canvas/generations').json() == []
    response = creator.post(f'/api/projects/{pid}/canvas/generations', json={
        'node_id': 'fx', 'request_id': 'local-effect', 'expected_revision': saved.json()['revision'],
    })
    assert response.status_code == 400, response.text


def test_effect_saved_atlas_and_recipe_reach_game_integration_instructions(creator):
    pid = remix(creator)
    image = io.BytesIO()
    Image.new('RGBA', (32, 16), (220, 150, 255, 180)).save(image, 'PNG')
    sheet = dict(format='pixelfx-spritesheet', version=1, effect_id='impacts/hit-spark', name='命中火花',
                 frame_width=16, frame_height=16, frames=2, columns=2, fps=30, loop=False, origin=[8, 8],
                 options=dict(palette='violet', speed=1.5, mirror=True, seed=8))
    uploaded = creator.post(f'/api/projects/{pid}/uploads', json={
        'name': '命中火花.png', 'data': base64.b64encode(image.getvalue()).decode(), 'pixel_effect': sheet,
    })
    assert uploaded.status_code == 200, uploaded.text
    asset = uploaded.json()
    assert asset['meta']['pixel_effect']['options'] == sheet['options']
    recipe = {key: sheet[key] for key in ('effect_id', 'options')}
    data = dict(**recipe, asset_id=asset['id'], rendered=recipe, description='命中敌人时播放')
    saved = creator.put(f'/api/projects/{pid}/canvas', json={'doc': {'nodes': [node('fx', 'effect', data=data)]}})
    assert saved.status_code == 200, saved.text
    compiled = creator.post(f'/api/projects/{pid}/canvas/compile').json()
    task, = compiled['tasks']
    assert task['canvas_node_ids'] == ['fx']
    assert all(text in task['instructions'] for text in [asset['id'], 'impacts/hit-spark', 'violet', '命中敌人时播放', 'pixel_effect'])
    assert '旧图集' not in task['instructions']
    data['options'] = dict(sheet['options'], palette='gold')
    assert creator.put(f'/api/projects/{pid}/canvas', json={'doc': {'nodes': [node('fx', 'effect', data=data)]},
                       'expected_revision': saved.json()['revision']}).status_code == 200
    task, = creator.post(f'/api/projects/{pid}/canvas/compile').json()['tasks']
    assert '重新保存' in task['instructions'] and '旧图集' in task['instructions']
