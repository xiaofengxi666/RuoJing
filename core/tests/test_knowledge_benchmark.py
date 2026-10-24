import json

from scripts.benchmark_knowledge import aggregate, report_markdown, tool_counts


def record(enabled, complete=True, success=False):
    return {'case': 'shield', 'knowledge_enabled': enabled, 'success': success,
        'validation': {'passed': True}, 'run_status': 'completed' if success else 'incomplete',
        'task_seconds': 4, 'usage_complete': complete, 'usage': {'prompt_tokens': 10, 'completion_tokens': 2}}


def test_preparation_amortized_once_and_artifact_pass_is_separate():
    rows = [record(False), record(False), record(True), record(True, success=True)]
    summary = aggregate(rows, {'seconds': 2, 'tokens': 7})
    assert summary['off']['passed'] == 0 and summary['off']['browser_passed'] == 2
    assert summary['on']['passed'] == 1 and summary['on']['browser_passed'] == 2
    assert summary['off']['total_tokens'] == 24 and summary['on']['total_tokens'] == 31
    assert summary['on']['total_seconds'] == 10 and summary['on']['preparation_seconds_per_task'] == 1


def test_unknown_usage_is_not_reported_as_token_savings():
    rows = [record(False), record(True, complete=False)]
    preparation = {'seconds': 2, 'tokens': 0}
    summary = aggregate(rows, preparation)
    assert summary['on']['task_tokens'] is None and summary['on']['total_tokens'] is None
    text = report_markdown({'records': rows, 'preparation': preparation, 'summary': summary,
        'model': 'fixture', 'suite_hash': 'test', 'limits': {'requests_per_task': 6}})
    assert '任务通过' in text and '浏览器验收' in text and 'incomplete' in text


def test_tool_count_uses_execution_events_not_repeated_checkpoints(tmp_path):
    folder = tmp_path / 'projects/p/runtime/rollouts/r'
    folder.mkdir(parents=True)
    data = [dict(type='checkpoint', data={'messages': []}),
        dict(type='tool.started', data={'call': {'name': 'read_file'}}),
        dict(type='tool.completed', data={'text': 'done'}),
        dict(type='tool.started', data={'call': {'name': 'read_knowledge'}})]
    (folder / 'trace.jsonl').write_text('\n'.join(json.dumps(row) for row in data), encoding='utf-8')
    assert tool_counts(tmp_path) == {'read_file': 1, 'read_knowledge': 1}


def test_library_design_keeps_specs_out_of_prompts_and_tracks_target_reads():
    from scripts.benchmark_knowledge import LIBRARY_CASES, knowledge_trace, library_corpus
    docs = library_corpus()
    assert {'shield.md', 'pause.md', 'archive.md'} <= set(docs)
    for case in LIBRARY_CASES:
        # 题目不得泄露规范路径或精确规格，否则关闭组也能直接完成。
        assert 'docs/' not in case['prompt'] and '(0, 1)' not in case['prompt'] and '护盾:1' not in case['prompt']
    assert [case['target'] for case in LIBRARY_CASES if case['target'] is None] == [None]
    run = {'context': {'knowledge_catalog': [{'id': 'kn_a', 'title': '护盾补给与裂隙机关规范'}]},
           'knowledge_reads': [{'knowledge_id': 'kn_a', 'title': '护盾补给与裂隙机关规范'}]}
    assert knowledge_trace(run, '护盾补给') == (['护盾补给与裂隙机关规范'], True)
    assert knowledge_trace({'knowledge_reads': []}, '护盾补给') == ([], False)
    assert knowledge_trace(run, None)[1] is None


def test_target_reads_resolve_saved_knowledge_ids_from_frozen_catalog_and_index():
    from scripts.benchmark_knowledge import knowledge_trace
    run = {'context': {
        'knowledge_catalog': [{'id': 'kn_shield', 'title': '护盾补给与裂隙机关规范'}],
        'knowledge_index': [{'id': 'kn_pause', 'title': '暂停规范'}]},
        'knowledge_reads': [{'knowledge_id': 'kn_shield'}, {'knowledge_id': 'kn_pause'}]}
    assert knowledge_trace(run, '护盾补给') == (['护盾补给与裂隙机关规范', '暂停规范'], True)
    assert knowledge_trace(run, '暂停规范')[1] is True
    assert knowledge_trace(run, '素材授权')[1] is False
