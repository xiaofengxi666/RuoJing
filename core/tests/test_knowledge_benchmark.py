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


def _wiki_sources():
    from scripts.benchmark_knowledge import library_corpus
    docs = library_corpus()
    return [dict(id='kn_shield', version=3, title='星格寻路 · 护盾补给与裂隙机关规范', content=docs['shield.md'], source='手册', history=[]),
            dict(id='kn_pause', version=2, title='暂停规范', content=docs['pause.md'], source='手册', history=[])]


def test_wiki_page_only_restates_sources_and_cites_their_frozen_versions():
    import re
    from ruojing.knowledge_space import citation_report
    from scripts.benchmark_knowledge import WIKI_CASES, WIKI_TITLE, wiki_page
    shield, pause = _wiki_sources()
    content = wiki_page(shield, pause)
    # 精确约定不能是整理时编出来的：反引号内的字面量必须逐字出现在某一份原文里。
    originals = shield['content'] + pause['content']
    literals = set(re.findall(r'`([^`\n]+)`', content))
    assert {'(0, 1)', '护盾:1', 'data-action=resume', 'phase=paused'} <= literals
    assert [literal for literal in literals if literal not in originals] == []
    page = dict(id='kn_page', version=1, title=WIKI_TITLE, content=content, source='整理自原文', history=[])
    report = citation_report(page, [shield, pause, page], [])
    assert report['valid'] and len(report['references']) == 3
    assert {ref['target'].split('#')[0] for ref in report['references']} == {'knowledge:kn_shield@v3', 'knowledge:kn_pause@v2'}
    # 来源更新后旧版本号不再是当前版本，引用仍指向保留的历史版本；版本超出保留范围则引用失效。
    newer = dict(shield, version=4, content='# 改版\n补给格改到别处。', history=[shield])
    assert citation_report(page, [newer, pause, page], [])['valid']
    assert not citation_report(page, [dict(newer, history=[]), pause, page], [])['valid']
    for case in WIKI_CASES:
        # 题目同样不得泄露规范路径或精确规格，否则两组都不需要查阅知识。
        assert all(leak not in case['prompt'] for leak in ('docs/', '(0, 1)', '护盾:1', 'data-action', 'paused'))
        assert len(case['targets']) >= 2


def test_wiki_arms_are_summarized_separately_with_read_traces():
    from scripts.benchmark_knowledge import WIKI_TITLE, aggregate_arms, wiki_report_markdown, wiki_trace
    run = {'context': {'knowledge_catalog': [{'id': 'kn_page', 'title': WIKI_TITLE}, {'id': 'kn_shield', 'title': '护盾补给与裂隙机关规范'}]},
           'knowledge_reads': [{'knowledge_id': 'kn_page', 'title': WIKI_TITLE, 'chars': 900},
                               {'knowledge_id': 'kn_shield', 'title': '护盾补给与裂隙机关规范', 'chars': 1100}]}
    trace = wiki_trace(run, ['护盾补给', '暂停规范'])
    # 读了综合页不算读到原文；只读到两份原文中的一份。
    assert trace == dict(page_listed=True, page_read=True, sources_read=['护盾补给'], knowledge_read_chars=2000)
    assert wiki_trace({'knowledge_reads': []}, ['护盾补给'])['page_listed'] is False
    rows = [dict(record(True, success=True), arm='raw', repetition=1, knowledge_reads=2, knowledge_read_chars=1300, model_requests=12,
                 page_read=False, sources_read=['护盾补给', '暂停规范'], sources_total=2),
            dict(record(True, success=True), arm='wiki', repetition=1, knowledge_reads=2, model_requests=11, sources_total=2, **trace),
            dict(record(True, complete=False), arm='wiki', repetition=2, sources_total=2)]
    summary = aggregate_arms(rows)
    assert summary['raw'] == dict(attempts=1, passed=1, browser_passed=1, pass_rate=1.0, task_seconds=4, task_tokens=12, model_requests=12,
                                  knowledge_reads=2, knowledge_read_chars=1300, page_read_runs=0, all_sources_read_runs=1)
    assert summary['wiki']['attempts'] == 2 and summary['wiki']['passed'] == 1 and summary['wiki']['page_read_runs'] == 1
    assert summary['wiki']['all_sources_read_runs'] == 0 and summary['wiki']['task_tokens'] is None
    text = wiki_report_markdown({'records': rows, 'summary': summary, 'model': 'fixture', 'suite_hash': 'test', 'limits': {},
                                 'documents': 7, 'wiki_page': {'title': WIKI_TITLE, 'chars': 1105, 'citations': [{}, {}, {}]},
                                 'aborted': '累计达到截止线。'})
    assert '| shield | 2 | wiki |' in text and '撰写成本未计量' in text and '两组次数可能不相等' in text


def test_target_reads_resolve_saved_knowledge_ids_from_frozen_catalog_and_index():
    from scripts.benchmark_knowledge import knowledge_trace
    run = {'context': {
        'knowledge_catalog': [{'id': 'kn_shield', 'title': '护盾补给与裂隙机关规范'}],
        'knowledge_index': [{'id': 'kn_pause', 'title': '暂停规范'}]},
        'knowledge_reads': [{'knowledge_id': 'kn_shield'}, {'knowledge_id': 'kn_pause'}]}
    assert knowledge_trace(run, '护盾补给') == (['护盾补给与裂隙机关规范', '暂停规范'], True)
    assert knowledge_trace(run, '暂停规范')[1] is True
    assert knowledge_trace(run, '素材授权')[1] is False
