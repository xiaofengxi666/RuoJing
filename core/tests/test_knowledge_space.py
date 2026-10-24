import asyncio
import json

import pytest

from conftest import reply
from test_api import client
from test_knowledge_sources import setup_source, snapshot, update
from ruojing.knowledge_sources import SourceInput, SourcePatch
from ruojing.knowledge_space import anchors, build_space, check_external_citations, content_key, references
from ruojing.library import KnowledgeInput, Library, LibraryConflict
from ruojing.config import Settings


def save(library, title='美术规范', content='美术像素规范', **kw):
    return library.save('knowledge', KnowledgeInput(title=title, content=content, source=kw.pop('source', '规范'), status=kw.pop('status', 'published'), **kw))


def shelf(context):
    return context['knowledge'] + context['knowledge_catalog'] + context['knowledge_index']


def test_duplicate_sources_preserve_lifecycle_and_frozen_version(tmp_path):
    lib, root, source = setup_source(tmp_path, auto_publish=True)
    (root / 'art.md').write_text('美术像素规范', encoding='utf-8')
    source = lib.sources.sync(source['id'], 1)
    remote = lib.sources.create(SourceInput(name='仓库', provider='github', url='https://github.com/team/docs', auto_publish=True))
    lib.sources._scan = lambda _: {'art.md': {'content': '美术像素规范', 'hash': 'hash', 'url': 'https://github.com/team/docs/blob/abc/art.md'}}
    remote = lib.sources.sync(remote['id'], 1)
    frozen = snapshot(lib)
    assert len(lib.knowledge()) == 2 and len(shelf(frozen)) == 1
    merged = shelf(frozen)[0]
    assert len(merged['references']) == 2 and len(merged['aliases']) == 1
    assert lib.knowledge_space()['merged_count'] == 1
    source = lib.sources.patch(source['id'], SourcePatch(expected_version=source['version'], use_enabled=False))
    assert len(shelf(snapshot(lib))) == 1
    assert shelf(snapshot(lib))[0]['origin']['source_id'] == remote['id']
    assert not shelf(snapshot(lib))[0].get('aliases')
    lib.sources.delete(remote['id'], remote['version'])
    assert not shelf(snapshot(lib))
    lib.sources.patch(source['id'], SourcePatch(expected_version=source['version'], use_enabled=True))
    assert len(shelf(snapshot(lib))) == 1
    assert len(merged['references']) == 2 and merged['content'] == '美术像素规范'


def test_merge_scope_publication_and_edits_do_not_broaden_access(tmp_path):
    lib = Library(tmp_path)
    first = save(lib)
    second = save(lib, title='另一出处', source='另一个文件')
    assert lib.knowledge_space()['merged_count'] == 1
    save(lib, project_id='another')
    save(lib, roles=['artist'])
    save(lib, engines=['godot'])
    save(lib, status='draft')
    assert lib.knowledge_space()['merged_count'] == 1
    context = lib.snapshot({'id': 'project', 'engine': 'web'}, '美术', Settings(tmp_path / 'settings.json'), role='web_engineer')
    assert len(shelf(context)) == 1
    update(lib, second, content='美术像素规范改为 32px')
    assert lib.knowledge_space()['merged_count'] == 0
    assert shelf(context)[0]['content'] == first['content']
    assert content_key('if x:\n    move()') != content_key('if x:\n move()')
    assert content_key('a\r\nb\n') == content_key('a\nb')


def test_duplicate_alias_search_and_read_freeze_all_provenance(services):
    from ruojing.runtime.tools import ToolContext, registry
    svc = services(lambda messages, tools: reply('完成'))
    project = svc.storage.create_project('知识去重', 'web', '2d')
    a = save(svc.library, title='规范原件', source='local')
    b = save(svc.library, title='特殊检索词', source='remote')
    ctx = ToolContext(svc, project['id'], role='web_engineer', session_id='dedup')
    ctx.state.update(svc.library.snapshot(project, '美术', svc.settings))
    svc.library.delete('knowledge', b['id'], b['version'])
    async def run():
        ok, result = await registry.call(ctx, 'search_knowledge', json.dumps({'query': '特殊检索词'}), ['search_knowledge'])
        assert ok and '字符' in result.text
        for identifier in (a['id'], b['id']):
            ok, result = await registry.call(ctx, 'read_knowledge', json.dumps({'knowledge_id': identifier}), ['read_knowledge'])
            assert ok and 'local' in result.text and 'remote' in result.text
    asyncio.run(run())
    assert len(ctx.state['knowledge_reads']) == 1


def test_topics_relations_and_structural_citations(tmp_path):
    lib = Library(tmp_path)
    target = save(lib, title='像素美术', content='## 配色\n暖橙像素美术\n## 配色\n蓝色')
    target = update(lib, target, content='## 新配色\n暖橙像素美术')
    doc = save(lib, title='素材授权与像素美术', content=f'''许可署名与像素美术
[旧章](knowledge:{target['id']}@v1#配色)
[不存在版本](knowledge:{target['id']}@v99)
[新章](knowledge:{target['id']}#新配色)
[[像素美术|标题引用]]
[缺失章](knowledge:{target['id']}#bad)
[缺失知识](knowledge:missing)
[规范][ref]
[ref]: knowledge:{target['id']}#新配色
[缺少定义][oops]
脚注[^one]。
[^one]: 有定义。
`[代码链接](knowledge:ignore)`
[无效协议](javascript:alert)
''')
    space = lib.knowledge_space()
    assert {'art', 'license'} <= set(next(node for node in space['nodes'] if node['id'] == doc['id'])['topics'])
    assert any(edge['kind'] == 'citation' and edge['target'] == target['id'] for edge in space['edges'])
    report = next(row for row in space['citations'] if row['knowledge_id'] == doc['id'])
    states = {ref['label']: ref['state'] for ref in report['references']}
    assert states['旧章'] == states['新章'] == states['one'] == 'valid'
    assert states['不存在版本'] == states['缺失章'] == states['缺失知识'] == states['缺少定义'] == 'broken'
    assert states['无效协议'] == 'invalid' and '代码链接' not in states
    assert '配色-1' in anchors('## 配色\n## 配色') and 'save' in anchors('## `save()`')
    assert references('[x](https://example.org/a_(b))') == [('x', 'https://example.org/a_(b)')]


def test_relative_paths_provenance_and_ambiguous_titles(tmp_path):
    lib, root, source = setup_source(tmp_path)
    (root / 'a.md').write_text('# 美术规范\n[页](b.md#细节)\n[越界](../outside.md)', encoding='utf-8')
    (root / 'b.md').write_text('# 细节\n美术', encoding='utf-8')
    source = lib.sources.sync(source['id'], 1)
    doc = next(item for item in lib.knowledge() if item['origin']['path'] == 'a.md')
    report = next(row for row in lib.knowledge_space()['citations'] if row['knowledge_id'] == doc['id'])
    assert not report['issues']
    assert [ref['state'] for ref in report['references']] == ['valid', 'invalid']
    (root / 'a.md').unlink()
    lib.sources.sync(source['id'], source['version'])
    report = next(row for row in lib.knowledge_space()['citations'] if row['knowledge_id'] == doc['id'])
    assert report['issues'][0]['kind'] == 'source_unavailable'
    save(lib, title='同名', content='一')
    save(lib, title='同名', content='二')
    linked = save(lib, content='[[同名]]')
    assert next(row for row in lib.knowledge_space()['citations'] if row['knowledge_id'] == linked['id'])['references'][0]['state'] == 'ambiguous'


def test_external_checks_reachability_anchors_and_stale_results(tmp_path, monkeypatch):
    lib = Library(tmp_path)
    doc = save(lib, content='[一](https://example.com/#ok) [二](https://example.com/#missing) [三](https://example.com/gone)')
    monkeypatch.setattr('ruojing.public_http.fetch_public', lambda url, **kw: dict(status=404 if url.endswith('gone') else 200, text='<h2 id="ok">标题</h2>'))
    check_external_citations(lib, doc['id'], 1)
    report = lib.knowledge_space()['citations'][0]
    assert [ref['state'] for ref in report['references']] == ['reachable', 'unverified', 'broken']
    assert not report['valid']  # HTTP success does not prove factual validity.
    assert Library(tmp_path).knowledge_space()['citations'][0] == report
    def changed(*args, **kw):
        if lib.knowledge()[0]['version'] == 1:
            update(lib, doc, content='新正文')
        return dict(status=200, text='')
    monkeypatch.setattr('ruojing.public_http.fetch_public', changed)
    with pytest.raises(LibraryConflict, match='校验期间'):
        check_external_citations(lib, doc['id'], 1)
    assert lib.knowledge_space()['citations'][0]['references'] == []


def test_space_and_citation_api_version_conflict(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        doc = http.post('/api/knowledge', json={'title': '规范', 'content': '[目标](#不存在)', 'source': '测试'}).json()
        space = http.get('/api/knowledge-space')
        assert space.status_code == 200 and space.json()['citations'][0]['references'][0]['state'] == 'broken'
        path = '/api/knowledge/' + doc['id'] + '/check-citations'
        assert http.post(path, json={'expected_version': 2}).status_code == 409
        assert http.post(path, json={'expected_version': 1}).json()['checked'] == 0


def test_external_checks_resume_next_batch_and_keep_previous_results(tmp_path, monkeypatch):
    lib = Library(tmp_path)
    doc = save(lib, content='\n'.join(f'[link{i}](https://example.org/{i})' for i in range(22)))
    calls = []
    def fetch(url, **kw):
        calls.append(url)
        return {'status': 200, 'text': ''}
    monkeypatch.setattr('ruojing.public_http.fetch_public', fetch)
    first = check_external_citations(lib, doc['id'], 1)
    assert first['checked'] == 20 and first['remaining'] == 2
    revision = lib.knowledge_space()['revision']
    second = check_external_citations(lib, doc['id'], 1)
    assert second['checked'] == 2 and second['remaining'] == 0
    assert len(set(calls)) == 22 and len(calls) == 22
    assert lib.knowledge_space()['revision'] != revision
