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
    doc['nodes'][0]['data']['items'][0]['binding'] = {'file': 'src/player.js', 'anchor': 'const HP = 3'}
    save(creator, pid, doc)
    url = f'/api/projects/{pid}/canvas'
    result = creator.get(url).json()['doc']
    assert result['nodes'][1]['data']['structure']['event']['subject_ref'] == {'node_id': 'player'}
    assert '英雄 / 生命 > 0' in result['nodes'][1]['data']['when']
    compiled = creator.post(url + '/compile', json={'node_ids': ['rule']})
    assert compiled.status_code == 200, compiled.text
    prompt = compiled.json()['tasks'][0]['instructions']
    assert '引用 player/hp' in prompt and '英雄 / 生命 (number) = 3' in prompt
    assert prompt.count('src/player.js') == 1 and 'const HP = 3' in prompt
    assert 'player → rule [influence]' in prompt
    assert result['edges'][0]['points'] == [{'x': 250, 'y': 120}]


def test_selected_params_find_external_rules_and_both_kinds_of_source_binding(creator):
    pid = remix(creator)
    player, unrelated = document()['nodes']
    stats = node('stats', 'params', '玩家数值', {'items': [
        {'id': 'hp', 'label': '生命', 'value': 20, 'binding': {'file': 'src/player.js', 'anchor': 'const HP = 20'}},
        {'id': 'limit', 'label': '上限', 'value': 80, 'binding': {'file': 'world.rj', 'target': 'Player.limit', 'expected': 80}},
        {'id': 'free', 'label': '无绑定', 'value': 1}]})
    rule = copy.deepcopy(unrelated)
    rule.update(id='alarm', name='低血量警报')
    structure = rule['data']['structure']
    structure['conditions'][0].update(field_ref={'node_id': 'stats', 'item_id': 'hp'}, operator='<', value='20')
    structure['actions'][0]['target_ref'] = {'node_id': 'stats', 'item_id': 'hp'}
    disabled = copy.deepcopy(rule)
    disabled.update(id='cap', name='调整上限')
    disabled['data']['enabled'] = False
    disabled['data']['structure']['conditions'] = []
    disabled['data']['structure']['actions'][0]['target_ref']['item_id'] = 'limit'
    save(creator, pid, {'nodes': [stats, player, unrelated, rule, disabled]})

    url = f'/api/projects/{pid}/canvas/compile'
    response = creator.post(url, json={'node_ids': ['stats']})
    assert response.status_code == 200, response.text
    task, = response.json()['tasks']
    assert task['canvas_node_ids'] == ['stats'] and task['depends_on'] == []
    prompt = task['instructions']
    assert prompt.count('低血量警报') == 1 and '伤害' not in prompt
    line = next(line for line in prompt.splitlines() if '低血量警报' in line)
    assert line.count('stats/hp') == 1 and '玩家数值 / 生命 < 20' in line and '-1' in line
    assert '调整上限」[cap]（已停用） 引用 stats/limit' in prompt
    assert 'src/player.js' in prompt and 'const HP = 20' in prompt
    assert 'world.rj' in prompt and 'Player.limit' in prompt and 'stats/free' not in prompt

    # The event still targets the player, even though the conditions and actions target stats.
    player_prompt = creator.post(url, json={'node_ids': ['player']}).json()['tasks'][0]['instructions']
    assert '低血量警报」[alarm] 引用 player。' in player_prompt

    started = creator.post(f'/api/projects/{pid}/canvas/run', json={'node_ids': ['stats'], 'review_plan': True})
    assert started.status_code == 200, started.text
    run = creator.app.state.team.get(started.json()['run_id'], include_events=False)
    planned, = run['canvas_plan']['tasks']
    assert planned['instructions'] == prompt and planned['canvas_node_ids'] == ['stats']


def test_related_rules_are_not_repeated_as_generic_context_or_as_task_members(creator):
    pid = remix(creator)
    doc = document()
    url = f'/api/projects/{pid}/canvas/compile'
    save(creator, pid, doc)
    tasks = creator.post(url).json()['tasks']
    task = next(t for t in tasks if t['canvas_node_ids'] == ['player'])
    assert task['instructions'].count('伤害') == 1 and task['depends_on'] == []
    for n in doc['nodes']:
        n['exec'] = {'group': 'together'}
    save(creator, pid, doc)
    task, = creator.post(url).json()['tasks']
    assert task['canvas_node_ids'] == ['player', 'rule']
    assert task['instructions'].count('伤害') == 1 and '引用 player/hp' in task['instructions']


def test_many_external_rules_fit_the_brief_as_whole_entries_with_an_omission_count(creator):
    pid = remix(creator)
    player, prototype = document()['nodes']
    rules = []
    for i in range(30):
        rule = copy.deepcopy(prototype)
        rule.update(id=f'r{i}', name=f'关联规则{i}')
        rule['data']['structure']['event']['detail'] = '甲' * 400
        rule['data']['structure']['actions'][0]['value'] = '-123'
        rules.append(rule)
    save(creator, pid, {'nodes': [player, *rules]})
    result = creator.post(f'/api/projects/{pid}/canvas/compile', json={'node_ids': ['player']})
    assert result.status_code == 200, result.text
    prompt = result.json()['tasks'][0]['instructions']
    shown = [line for line in prompt.splitlines() if line.startswith('- 规则「')]
    assert 0 < len(shown) < len(rules) and all(line.endswith('-123') for line in shown)
    assert len(prompt) <= 7800 and f'省略 {len(rules) - len(shown)} 条关联信息' in prompt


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
