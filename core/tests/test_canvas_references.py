import copy

from test_canvas import creator, node, remix
from test_canvas_workbench import save


def document():
    return {'nodes': [node('player', 'entity', '玩家', {'description': '', 'items': [
        {'id': 'hp', 'label': '生命', 'kind': 'number', 'value': 3},
        {'id': 'active', 'label': '激活', 'kind': 'boolean', 'value': True}]}),
        node('rule', 'rule', '伤害', {'when': '旧摘要', 'then': '旧摘要', 'structure': {
            'event': {'kind': 'collision', 'subject': '旧名', 'subject_ref': {'node_id': 'player'}, 'detail': ''}, 'match': 'all',
            'conditions': [{'id': 'c', 'field': '旧名', 'field_ref': {'node_id': 'player', 'item_id': 'hp'}, 'operator': '>', 'value': '0'}],
            'actions': [{'id': 'a', 'kind': 'add', 'target': '旧名', 'target_ref': {'node_id': 'player', 'item_id': 'hp'}, 'value': '-1'}]}})],
        'edges': [{'id': 'edge', 'from': 'player', 'to': 'rule', 'kind': 'influence', 'points': [{'x': 250, 'y': 120}]}]}


def test_references_rename_roundtrip_and_selected_task_resolves_external_context(creator):
    pid = remix(creator)
    doc = document()
    doc['nodes'][0]['name'] = '英雄'
    save(creator, pid, doc)
    url = f'/api/projects/{pid}/canvas'
    result = creator.get(url).json()['doc']
    assert result['nodes'][1]['data']['structure']['event']['subject_ref'] == {'node_id': 'player'}
    assert '英雄 / 生命 > 0' in result['nodes'][1]['data']['when']
    compiled = creator.post(url + '/compile', json={'node_ids': ['rule']})
    assert compiled.status_code == 200, compiled.text
    prompt = compiled.json()['tasks'][0]['instructions']
    assert '引用 player/hp' in prompt and '英雄 / 生命 (number) = 3' in prompt
    assert 'player → rule [influence]' in prompt
    assert result['edges'][0]['points'] == [{'x': 250, 'y': 120}]


def test_invalid_references_are_saved_as_drafts_but_cannot_compile(creator):
    pid = remix(creator)
    doc = document()
    doc['nodes'].pop(0)
    save(creator, pid, doc)
    result = creator.post(f'/api/projects/{pid}/canvas/compile')
    assert result.status_code == 422 and '引用无效' in result.text
    doc['nodes'][0]['data']['enabled'] = False
    save(creator, pid, doc)
    assert creator.post(f'/api/projects/{pid}/canvas/compile').status_code == 200


def test_type_changes_and_wrong_literals_are_rejected_at_compilation(creator):
    pid = remix(creator)
    for value in ('', 'Infinity', '0x10', '1e999', 'abc'):
        doc = document()
        doc['nodes'][1]['data']['structure']['conditions'][0]['value'] = value
        save(creator, pid, doc)
        result = creator.post(f'/api/projects/{pid}/canvas/compile')
        assert result.status_code == 422 and '类型不匹配' in result.text
    doc = document()
    doc['nodes'][1]['data']['structure']['actions'][0]['target_ref']['item_id'] = 'active'
    save(creator, pid, doc)
    result = creator.post(f'/api/projects/{pid}/canvas/compile')
    assert result.status_code == 422 and '数字属性' in result.text


def test_annotation_and_route_bounds_and_duplicate_property_ids(creator):
    pid = remix(creator)
    url = f'/api/projects/{pid}/canvas/validate'
    doc = document()
    doc['nodes'].append(node('frame', 'note', '设计范围', {'text': '注释'}, frame={'width': 800, 'height': 400, 'color': 'blue'}))
    assert creator.post(url, json={'doc': doc}).status_code == 200
    for field, value in [('width', 239), ('height', 4001), ('color', 'invalid')]:
        bad = copy.deepcopy(doc)
        bad['nodes'][-1]['frame'][field] = value
        assert creator.post(url, json={'doc': bad}).status_code == 422
    bad = copy.deepcopy(doc)
    bad['edges'][0]['points'] *= 13
    assert creator.post(url, json={'doc': bad}).status_code == 422
    bad = copy.deepcopy(doc)
    bad['nodes'][0]['data']['items'] *= 2
    assert creator.post(url, json={'doc': bad}).status_code == 422
