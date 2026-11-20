import json
import math
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

from ruojing.character_stages import stage_spec
from ruojing.character_workflow import digest
from ruojing.modeling.glb_assembly import assemble_glb
from ruojing.modeling.glb_measurement import Geometry, point
from ruojing.modeling.glb_proportions import adjust_static_glb
from ruojing.modeling.gltf import GLBError, read_glb, write_glb
from scripts.character_workflow_fixture import skinned_fixture, static_part_fixture
from scripts.serve_canvas_creation_acceptance import fixture_glb
from test_canvas_generation import creator
from test_character_routes import character_glb, register_model, route_setup
from test_character_workflow import artifacts, change, external, get


def test_assembly_preserves_referenced_geometry_textures_and_group_bounds(tmp_path):
    parts = {slot: tmp_path / (slot + '.glb') for slot in ('body', 'head')}
    for slot, source in parts.items():
        source.write_bytes(static_part_fixture(slot, 1))
    before = {slot: digest(source) for slot, source in parts.items()}
    target = tmp_path / 'assembled.glb'
    report = assemble_glb(parts, target, height_m=2, head_fraction=.25, offset=[.1, -.04, .05])
    assert report['status'] == 'passed' and not report['model']['uv_missing']
    assert [image['name'] for image in report['textures']] == ['body', 'head']
    merged = Geometry(target.read_bytes())
    roots = merged.doc['scenes'][0]['nodes']
    assert [merged.doc['nodes'][index]['extras']['ruojing_part'] for index in roots] == ['Body', 'Head']
    for slot, group, origin, height in zip(parts, roots, [(0, 0, 0), (.1, 1.46, .05)], [1.5, .5]):
        source = Geometry(parts[slot].read_bytes())
        first = merged.doc['nodes'][group]['children'][0]
        assert len(merged.doc['nodes'][group]['children']) == 1
        bounds = merged.measure([first + index for index in source.active_nodes()])
        low, high = bounds['min_m'], bounds['max_m']
        assert [(low[0]+high[0])/2, low[1], (low[2]+high[2])/2] == pytest.approx(origin)
        assert high[1] - low[1] == pytest.approx(height)
        for index in source.active_nodes():
            node = source.doc['nodes'][index]
            if 'mesh' not in node:
                continue
            old = source.doc['meshes'][node['mesh']]['primitives'][0]
            new = merged.doc['meshes'][merged.doc['nodes'][first + index]['mesh']]['primitives'][0]
            assert source.accessor(old['indices']) == merged.accessor(new['indices'])
            for key in old['attributes']:
                assert source.accessor(old['attributes'][key]) == merged.accessor(new['attributes'][key])
            old_pbr = source.doc['materials'][old['material']]['pbrMetallicRoughness']
            new_pbr = merged.doc['materials'][new['material']]['pbrMetallicRoughness']
            assert old_pbr['baseColorFactor'] == new_pbr['baseColorFactor']
            if 'baseColorTexture' in old_pbr:
                texture = merged.doc['textures'][new_pbr['baseColorTexture']['index']]
                assert merged.doc['samplers'][texture['sampler']] == source.doc['samplers'][0]
                picture = merged.doc['images'][texture['source']]
                assert picture['name'] == slot
                assert merged.view(picture['bufferView'])[0] == source.view(source.doc['images'][0]['bufferView'])[0]
        assert digest(parts[slot]) == before[slot]


def vertices(model):
    values = []
    for index in model.active_nodes():
        if 'mesh' in (node := model.doc['nodes'][index]):
            for primitive in model.doc['meshes'][node['mesh']]['primitives']:
                values.extend((index, point(model.world[index], row)) for row in model.accessor(primitive['attributes']['POSITION']))
    return values


def floor_center(points):
    bounds = [(min(axis), max(axis)) for axis in zip(*points)]
    return [sum(bounds[0])/2, bounds[1][0], sum(bounds[2])/2], bounds[1][1] - bounds[1][0]


def test_actual_three_viewer_transforms_match_each_saved_vertex(tmp_path):
    web = Path(__file__).resolve().parents[2] / 'web'
    node = shutil.which('node')
    if not node or not (web / 'node_modules/three').is_dir():
        pytest.skip('Requires the workbench Node and three.js installation')
    parts = {slot: tmp_path / (slot + '.glb') for slot in ('head', 'body')}
    for slot, path in parts.items():
        path.write_bytes(static_part_fixture(slot, 1))
    source, target = tmp_path / 'assembled.glb', tmp_path / 'saved.glb'
    assemble_glb(parts, source, height_m=1.7, head_fraction=.26, offset=[0, -.025, 0])
    model = Geometry(source.read_bytes())
    head = next(index for index in model.active_nodes() if model.doc['nodes'][index].get('extras', {}).get('ruojing_part') == 'Head')
    first_child = model.doc['nodes'][head]['children'][0]
    detail = model.doc['nodes'][first_child]['children'][-1]
    settings = dict(part_names=[f'node:{head}', f'node:{detail}'], scale=1.24, offset=[.12, 0, 0], height_m=1.85)
    bounds = adjust_static_glb(source, target, **settings)['validation']['model']
    process = subprocess.run([node, str(web / 'tests/character-proportion-parity.ts'), str(source), str(target), json.dumps(settings)],
                             capture_output=True, text=True, encoding='utf-8', timeout=30)
    assert process.returncode == 0, process.stderr
    parity = json.loads(process.stdout)
    assert parity['vertices'] == bounds['vertices'] and parity['max_vertex_error_m'] < 1e-6
    assert parity['preview'] == pytest.approx(bounds['dimensions_m'], abs=1e-6)
    assert parity['saved'] == pytest.approx(bounds['dimensions_m'], abs=1e-6)


def test_edit_by_node_id_transforms_nested_selection_once_and_preserves_all_other_vertices(tmp_path):
    doc, binary = read_glb(static_part_fixture('head'))
    nodes = doc['nodes']
    nodes[0]['children'].remove(2)
    nodes[1].update(name=nodes[3]['name'], children=[2], rotation=[0, 0, math.sin(.2), math.cos(.2)])
    doc['accessors'][0].update(min=[-100]*3, max=[100]*3)
    source, target = tmp_path / 'source.glb', tmp_path / 'edit.glb'
    source.write_bytes(write_glb(doc, binary))
    original = digest(source)
    positions = vertices(Geometry(source.read_bytes()))
    pivot, _ = floor_center([vertex for index, vertex in positions if index in (1, 2)])
    scale, offset, height = 1.22, [.14, -.03, .07], 1.86
    edited = [[value + delta + (scale-1)*(value-center) for value, center, delta in zip(vertex, pivot, offset)]
              if index in (1, 2) else vertex for index, vertex in positions]
    floor, adjusted_height = floor_center(edited)
    result = adjust_static_glb(source, target, part_names=['node:1', 'node:2'], scale=scale, offset=offset, height_m=height)
    assert result['validation']['status'] == 'passed'
    saved = Geometry(target.read_bytes())
    assert saved.binary == binary and digest(source) == original
    for field in ('meshes', 'materials', 'textures', 'images', 'accessors'):
        assert saved.doc[field] == doc[field]
    for (_, actual), vertex in zip(vertices(saved), edited, strict=True):
        assert actual == pytest.approx([(value-center)*height/adjusted_height for value, center in zip(vertex, floor)], abs=1e-7)
    with pytest.raises(GLBError, match='部件'):
        adjust_static_glb(source, tmp_path / 'invalid.glb', part_names=['Detail'], scale=scale, offset=offset, height_m=height)
    with pytest.raises(GLBError, match='读取期间已改变'):
        adjust_static_glb(source, tmp_path / 'invalid.glb', part_names=[], scale=1, offset=offset, height_m=height, expected_sha256='0'*64)
    assert not (tmp_path / 'invalid.glb').exists()


@pytest.mark.parametrize('kind', ['skin', 'animation'])
def test_rigged_or_animated_candidates_cannot_be_assembled_or_adjusted(tmp_path, kind):
    doc, binary = read_glb(skinned_fixture() if kind == 'skin' else fixture_glb())
    if kind == 'skin':
        doc.pop('animations')
    source, target = tmp_path / 'input.glb', tmp_path / 'output.glb'
    source.write_bytes(write_glb(doc, binary))
    before = digest(source)
    with pytest.raises(GLBError, match='静态'):
        assemble_glb({'body': source, 'head': source}, target, height_m=1.7, head_fraction=.2, offset=[0]*3)
    with pytest.raises(GLBError, match='静态'):
        adjust_static_glb(source, target, part_names=[], scale=1, offset=[0]*3, height_m=1.7)
    assert not target.exists() and digest(source) == before


@pytest.mark.parametrize('route', ['quick', 'free'])
def test_api_uses_frozen_candidates_and_writes_each_new_attempt_only_once(creator, route, monkeypatch):
    pid, endpoint = route_setup(creator, route)
    services = creator.app.state.services
    monkeypatch.setattr(services.blender, 'executable', lambda: None)
    def asset_path(asset_id):
        return services.storage.asset_path(pid, services.storage.get_asset(pid, asset_id))
    def approve(stage, attempt, selections=None):
        request = {**change(creator, endpoint, stage, 'approve-'+stage), 'attempt_id': attempt['id'],
                   'checks': stage_spec(stage, route)['checks'], 'selections': selections or {}}
        response = creator.post(endpoint + '/approve', json=request)
        assert response.status_code == 200, response.text
        return next(phase['approval'] for phase in response.json()['workflow']['versions'][0]['stages'] if phase['id'] == stage)
    def submit_once(action, body, index):
        first = creator.post(endpoint + '/' + action, json=body)
        assert first.status_code == 200, first.text
        state = first.json()['workflow']
        assert creator.post(endpoint + '/' + action, json=body).json()['workflow'] == state
        attempt, = state['versions'][0]['stages'][index]['attempts']
        assert attempt['status'] == 'review', attempt.get('error')
        assert attempt['tool'] == 'web' and attempt['result']['project_file'] is None
        assert attempt['validation']['fingerprints']['model'] == attempt['result']['outputs'][0]['sha256']
        return attempt

    refs = external(creator, endpoint, 'references', artifacts(creator, pid, 0, 1))
    approve('references', refs['workflow']['versions'][0]['stages'][0]['attempts'][0])
    assets = {slot: register_model(creator, pid, static_part_fixture(slot))['id'] for slot in ('head', 'body')}
    candidates = external(creator, endpoint, 'candidates', dict(outputs=[dict(slot=slot, asset_id=aid) for slot, aid in assets.items()],
                                                               tool='other', summary='Synthetic head and body'))
    frozen = approve('candidates', candidates['workflow']['versions'][0]['stages'][1]['attempts'][0], assets)['outputs']
    for item in frozen:
        assert item['asset_id'] != assets[item['slot']]
        asset_path(assets[item['slot']]).write_bytes(b'changed after confirmation')
    assembly_body = {**change(creator, endpoint, 'materials', 'assemble'), 'head_fraction': .25, 'offset': [.03, -.02, 0]}
    assembled = submit_once('assemble', assembly_body, 2)
    assert assembled['validation']['model']['dimensions_m'][1] == pytest.approx(1.68)
    source = approve('materials', assembled)['outputs'][0]
    body = {**change(creator, endpoint, 'proportions', 'adjust'), 'source_asset_id': source['asset_id'], 'tool': 'web', 'height_m': 1.85}
    assert creator.post(endpoint + '/proportions', json={**body, 'source_asset_id': assets['head']}).status_code == 409
    edited = submit_once('proportions', body, 3)
    assert edited['validation']['model']['dimensions_m'][1] == pytest.approx(1.85)
    assert edited['result']['outputs'][0]['asset_id'] != source['asset_id']
    assert get(creator, endpoint)['workflow']['versions'][0]['height_m'] == 1.85
    for item in [source, *frozen]:
        assert digest(asset_path(item['asset_id'])) == item['sha256']
    assert not (asset_path(edited['result']['outputs'][0]['asset_id']).parent / 'input.glb').exists()
    approve('proportions', edited)
    rigged = register_model(creator, pid, character_glb(scale=1.85/1.7))
    for stage, index in [('rigging', 4), ('animation', 5)]:
        state = external(creator, endpoint, stage, dict(outputs=[dict(slot='model', asset_id=rigged['id'])], tool='other', summary='Synthetic rig and idle/walk'))
        attempt = state['workflow']['versions'][0]['stages'][index]['attempts'][-1]
        if stage == 'animation':
            report = creator.post(endpoint + '/validate', json={**change(creator, endpoint, stage, 'check-final'), 'attempt_id': attempt['id']})
            assert report.status_code == 200, report.text
            assert report.json()['workflow']['versions'][0]['stages'][index]['attempts'][-1]['validation']['status'] == 'passed'
            checks = [check for check in stage_spec(stage, route)['checks'] if '头颈接缝' not in check]
            assert creator.post(endpoint + '/approve', json={**change(creator, endpoint, stage, 'missing-seam-check'),
                                'attempt_id': attempt['id'], 'checks': checks}).status_code == 400
        rigged = {'id': approve(stage, attempt)['outputs'][0]['asset_id']}
    exported = creator.post(endpoint + '/export', json=change(creator, endpoint, 'animation', 'export'))
    assert exported.status_code == 200, exported.text
    version = exported.json()['workflow']['versions'][0]
    assert version['final_asset_id'] == rigged['id']
    with zipfile.ZipFile(asset_path(version['delivery_package']['asset_id'])) as archive:
        manifest = json.loads(archive.read('character.json'))
        assert manifest['route'] == route and manifest['project_file'] is None and manifest['height_m'] == 1.85
        assert [step['tool'] for step in manifest['provenance']['stages'][2:4]] == ['web', 'web']
        assert archive.read('character.glb') == asset_path(rigged['id']).read_bytes()
