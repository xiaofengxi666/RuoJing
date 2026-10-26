import copy

import pytest

from test_canvas import creator, item, node, remix


def save(client, pid, doc):
    url = f'/api/projects/{pid}/canvas'
    rev = client.get(url).json()['revision']
    result = client.put(url, json={'doc': doc, 'expected_revision': rev})
    assert result.status_code == 200, result.text
    return result.json()['revision']


def structure():
    return {'event': {'kind': 'collision', 'subject': '玩家', 'detail': '金币'}, 'match': 'all',
            'conditions': [{'id': 'c', 'field': 'score', 'operator': '>=', 'value': '10'}],
            'actions': [{'id': 'a', 'kind': 'add', 'target': 'score', 'value': '20'}]}


def test_structured_rule_roundtrip_and_execution_prompt(creator):
    pid = remix(creator)
    doc = {'nodes': [node('rule', 'rule', '奖励', {'when': '碰撞', 'then': '加分', 'structure': structure()},
                          layout_group='反馈', source_key='rule:奖励', evidence={'run_id': 'run_old', 'task_ids': ['task']})]}
    save(creator, pid, doc)
    loaded = creator.get(f'/api/projects/{pid}/canvas').json()['doc']['nodes'][0]
    assert loaded['data']['structure'] == structure()
    assert loaded['evidence']['run_id'] == 'run_old'
    result = creator.post(f'/api/projects/{pid}/canvas/compile').json()
    assert '"target": "score", "value": "20"' in result['tasks'][0]['instructions']
    bad = copy.deepcopy(doc)
    bad['nodes'][0]['data']['structure']['conditions'][0]['operator'] = 'eval'
    assert creator.post(f'/api/projects/{pid}/canvas/validate', json={'doc': bad}).status_code == 422
    bad = copy.deepcopy(doc)
    bad['nodes'][0]['data']['structure']['actions'] *= 2
    assert creator.post(f'/api/projects/{pid}/canvas/validate', json={'doc': bad}).status_code == 422


def test_influence_and_dependency_have_separate_task_semantics(creator):
    pid = remix(creator)
    doc = {'nodes': [node('a', 'rule', '第一步'), node('b', 'params', '第二步')],
           'edges': [{'id': 'e', 'from': 'a', 'to': 'b', 'kind': 'influence'},
                     {'id': 'back', 'from': 'b', 'to': 'a', 'kind': 'influence'}]}
    save(creator, pid, doc)
    tasks = creator.post(f'/api/projects/{pid}/canvas/compile').json()['tasks']
    assert len(tasks) == 2 and all(not t['depends_on'] for t in tasks)
    doc['edges'][0]['kind'] = 'dependency'
    save(creator, pid, doc)
    tasks = creator.post(f'/api/projects/{pid}/canvas/compile').json()['tasks']
    a = next(t for t in tasks if t['canvas_node_ids'] == ['a'])
    b = next(t for t in tasks if t['canvas_node_ids'] == ['b'])
    assert b['depends_on'] == [a['id']]
    doc['edges'][1]['kind'] = 'dependency'
    save(creator, pid, doc)
    assert creator.post(f'/api/projects/{pid}/canvas/compile').status_code == 422


def test_explicit_groups_combine_disconnected_nodes_and_reject_internal_dependency(creator):
    pid = remix(creator)
    doc = {'nodes': [node('a', 'rule', exec={'group': 'shared', 'retries': 2, 'model': 'chosen'}),
                     node('b', 'rule', exec={'group': 'shared', 'approval': True})]}
    save(creator, pid, doc)
    task, = creator.post(f'/api/projects/{pid}/canvas/compile').json()['tasks']
    assert task['canvas_node_ids'] == ['a', 'b'] and task['approval'] and task['retries'] == 2 and task['model'] == 'chosen'
    doc['edges'] = [{'id': 'e', 'from': 'a', 'to': 'b', 'kind': 'dependency'}]
    save(creator, pid, doc)
    result = creator.post(f'/api/projects/{pid}/canvas/compile')
    assert result.status_code == 422 and '同一任务' in result.text


def test_binding_audit_locates_each_invalid_item_and_rebind_checks_uniqueness_and_type(creator):
    pid = remix(creator)
    storage = creator.app.state.services.storage
    storage.write_game_file(pid, 'src/bindings.js', 'const SPEED = 20;\nconst ACTIVE = true;\nlet duplicate = 1;\nlet duplicate = 1;')
    doc = {'nodes': [node('p', 'params', data={'items': [
        item('old', 30, 'const SPEED = 10', file='src/bindings.js', key='SPEED'),
        item('good', 20, 'const SPEED = 20', file='src/bindings.js'), item('unbound', 1)]})]}
    rev = save(creator, pid, doc)
    url = f'/api/projects/{pid}/canvas'
    result = creator.post(url + '/bindings', json={'expected_revision': rev}).json()['items']
    assert [(r['node_id'], r['item_id'], r['ok']) for r in result] == [('p', 'old', False), ('p', 'good', True), ('p', 'unbound', False)]
    assert result[0]['candidates'][0]['key'] == 'SPEED' and result[0]['candidates'][0]['value'] == 20
    valid = {'binding': {'file': 'src/bindings.js', 'anchor': 'const SPEED = 20'}, 'kind': 'number'}
    assert creator.post(url + '/binding', json=valid).json()['value'] == 20
    for file, anchor, kind in [('src/bindings.js', 'duplicate = 1', 'number'), ('missing.js', 'SPEED = 20', 'number'),
                               ('../../secret', 'SPEED = 20', 'number'), ('src/bindings.js', 'const ACTIVE = true', 'number')]:
        assert creator.post(url + '/binding', json={'binding': {'file': file, 'anchor': anchor}, 'kind': kind}).status_code == 422
    assert creator.post(url + '/bindings', json={'expected_revision': '0' * 64}).status_code == 409
    assert creator.get(url).json()['revision'] == rev


def test_import_validation_is_read_only_and_enforces_bounds(creator):
    pid = remix(creator)
    url = f'/api/projects/{pid}/canvas'
    doc = {'nodes': [node('a', 'rule')]}
    rev = save(creator, pid, doc)
    valid = {'nodes': [node(f'n{i}', 'rule') for i in range(400)]}
    assert creator.post(url + '/validate', json={'doc': valid}).status_code == 200
    assert creator.get(url).json()['revision'] == rev
    valid['nodes'].append(node('overflow', 'rule'))
    assert creator.post(url + '/validate', json={'doc': valid}).status_code == 422
    huge = {'nodes': [node(f'n{i}', 'note', data={'text': '字' * 3000}) for i in range(120)]}
    assert creator.post(url + '/validate', json={'doc': huge}).status_code == 413


def test_compile_400_nodes_and_reject_truncating_structured_instructions(creator):
    pid = remix(creator)
    doc = {'nodes': [node(f'n{i}', 'rule') for i in range(400)]}
    save(creator, pid, doc)
    result = creator.post(f'/api/projects/{pid}/canvas/compile', json={'node_ids': [n['id'] for n in doc['nodes']]})
    assert result.status_code == 200, result.text
    assert len(result.json()['tasks']) == 400
    for n in doc['nodes']:
        n['exec'] = {'group': 'too-big'}
        n['data'] = {'when': 'a' * 600, 'then': 'b' * 1200}
    # Use a smaller document to stay below the save size cap, but exceed a task's instruction limit.
    doc['nodes'] = doc['nodes'][:8]
    save(creator, pid, doc)
    result = creator.post(f'/api/projects/{pid}/canvas/compile')
    assert result.status_code == 422 and '内容过长' in result.text
