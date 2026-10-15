import asyncio
import pytest

from conftest import call, reply, tool_results, enable_shared_context
from test_api import client
from ruojing.config import Settings
from ruojing.knowledge_sources import SourceInput, SourcePatch, ResolveInput
from ruojing.library import KnowledgeInput, Library, LibraryConflict, context_prompt


def setup_source(tmp_path, **options):
    library = Library(tmp_path / 'store')
    root = tmp_path / '资料'
    root.mkdir()
    source = library.sources.create(SourceInput(name='制作规范', root_dir=str(root), **options))
    return library, root, source


def update(library, item, **changes):
    fields = {key: item[key] for key in KnowledgeInput.model_fields if key in item}
    return library.save('knowledge', KnowledgeInput(**{**fields, **changes}, expected_version=item['version']), item['id'])


def snapshot(library, **project):
    return library.snapshot({'id': 'project', 'engine': 'web', **project}, '美术制作', Settings(library.path.parent / 'settings.json'))


def test_incremental_import_publish_provenance_and_restart(tmp_path):
    library, root, source = setup_source(tmp_path)
    file = root / '美术.md'
    file.write_bytes(b'\xef\xbb\xbf' + '# 美术规范\r\n主色暖橙'.encode())
    result = library.sources.sync(source['id'], source['version'])
    assert result['last_result']['created'] == 1
    item = library.knowledge()[0]
    assert item['status'] == 'draft' and item['content'] == '# 美术规范\n主色暖橙'
    assert item['source'] == file.as_uri() and item['origin']['path'] == '美术.md'
    assert item['origin']['sha256'] and item['origin']['collected_at']
    assert not snapshot(library)['knowledge_catalog']
    published = update(library, item, status='published', tags=['美术'])
    stable = library.sources.sync(source['id'], result['version'])
    assert stable['last_result']['unchanged'] == 1
    assert library.knowledge()[0]['version'] == published['version']
    frozen = snapshot(library)
    file.write_text('# 美术规范\n主色深蓝', encoding='utf-8')
    changed = library.sources.sync(source['id'], stable['version'])
    item = library.knowledge()[0]
    assert changed['last_result']['updated'] == 1
    assert item['version'] == 3 and item['tags'] == ['美术'] and item['status'] == 'published'
    assert frozen['knowledge_catalog'][0]['content'].endswith('暖橙')
    restarted = Library(library.path.parent)
    assert restarted.sources.list()[0]['last_result'] == changed['last_result']
    assert not restarted.sources.list()[0]['running']
    assert restarted.knowledge()[0] == item
    restored = restarted.restore_knowledge(item['id'], 1, item['version'])
    assert restored['origin'] == item['history'][0]['origin']


def test_long_sources_split_and_retire_surplus_pages(tmp_path):
    library, root, source = setup_source(tmp_path, auto_publish=True)
    content = '# 美术规范\n' + '甲' * 18000 + '乙' * 17000
    (root / 'long.md').write_text(content, encoding='utf-8')
    result = library.sources.sync(source['id'], 1)
    pages = sorted(library.knowledge(), key=lambda item: item['origin']['part'])
    assert len(pages) == 3 and ''.join(item['content'] for item in pages) == content
    assert all(item['origin']['total_parts'] == 3 and len(item['content']) <= 16000 for item in pages)
    (root / 'long.md').write_text('# 美术规范\n已精简', encoding='utf-8')
    library.sources.sync(source['id'], result['version'])
    assert len(library.knowledge()) == 3
    assert sum(item['status'] == 'archived' for item in library.knowledge()) == 2
    assert len(snapshot(library)['knowledge_catalog']) == 1


def test_conflict_resolution_checks_reviewed_versions_and_preserves_history(tmp_path):
    library, root, source = setup_source(tmp_path, auto_publish=True)
    file = root / 'rules.md'
    file.write_text('美术原文', encoding='utf-8')
    source = library.sources.sync(source['id'], 1)
    item = update(library, library.knowledge()[0], content='美术人工修订')
    file.write_text('美术源文件更新', encoding='utf-8')
    source = library.sources.sync(source['id'], source['version'])
    assert source['last_result']['issues'][0]['kind'] == 'conflict'
    assert not snapshot(library)['knowledge_catalog'] and not snapshot(library)['knowledge_index']
    item = update(library, item, content='美术再次修订')
    resolve = ResolveInput(expected_version=source['version'], path='rules.md', action='use_source')
    with pytest.raises(LibraryConflict, match='再次变化'):
        library.sources.sync(source['id'], source['version'], resolve)
    assert library.knowledge()[0]['content'] == '美术再次修订'
    source = library.sources.sync(source['id'], source['version'])
    file.write_text('美术源文件更新\n', encoding='utf-8')
    with pytest.raises(LibraryConflict, match='再次变化'):
        library.sources.sync(source['id'], source['version'], resolve.model_copy(update={'expected_version': source['version']}))
    source = library.sources.sync(source['id'], source['version'])
    source = library.sources.sync(source['id'], source['version'], resolve.model_copy(update={'expected_version': source['version']}))
    item = library.knowledge()[0]
    assert item['content'] == '美术源文件更新'
    assert item['history'][-1]['content'] == '美术再次修订'
    update(library, item, content='美术保留修订')
    file.write_text('美术下一版', encoding='utf-8')
    source = library.sources.sync(source['id'], source['version'])
    source = library.sources.sync(source['id'], source['version'], ResolveInput(expected_version=source['version'], path='rules.md', action='keep_local'))
    file.write_text('美术又变了', encoding='utf-8')
    source = library.sources.sync(source['id'], source['version'])
    assert source['last_result']['detached'] == 1 and not source['last_result']['issues']
    assert snapshot(library)['knowledge_catalog'][0]['content'] == '美术保留修订'
    assert source['detached_paths'] == ['rules.md']
    source = library.sources.sync(source['id'], source['version'], ResolveInput(expected_version=source['version'], path='rules.md', action='resume'))
    assert not source['detached_paths']
    source = library.sources.sync(source['id'], source['version'])
    assert source['last_result']['issues'][0]['kind'] == 'conflict'


def test_missing_deleted_and_returning_files_are_explicit(tmp_path):
    library, root, source = setup_source(tmp_path, auto_publish=True)
    file = root / 'rules.txt'
    file.write_text('美术要求', encoding='utf-8')
    source = library.sources.sync(source['id'], 1)
    item = library.knowledge()[0]
    file.unlink()
    source = library.sources.sync(source['id'], source['version'])
    assert source['last_result']['issues'][0]['kind'] == 'missing'
    assert library.knowledge()[0] == item and not snapshot(library)['knowledge_catalog']
    file.write_text('美术要求', encoding='utf-8')
    source = library.sources.sync(source['id'], source['version'])
    assert not source['last_result']['issues'] and snapshot(library)['knowledge_catalog']
    library.delete('knowledge', item['id'], item['version'])
    source = library.sources.sync(source['id'], source['version'])
    assert source['last_result']['issues'][0]['kind'] == 'conflict' and not library.knowledge()
    source = library.sources.sync(source['id'], source['version'], ResolveInput(expected_version=source['version'], path='rules.txt', action='use_source'))
    assert len(library.knowledge()) == 1
    library.sources.delete(source['id'], source['version'])
    assert library.knowledge()[0]['status'] == 'archived' and not library.sources.list()
    assert file.read_text(encoding='utf-8') == '美术要求'


def test_disabled_source_still_syncs_and_scope_is_preserved(tmp_path):
    library, root, source = setup_source(tmp_path, auto_publish=True, project_id='project', engines=['web'], roles=['artist'])
    (root / 'art.md').write_text('美术文档', encoding='utf-8')
    source = library.sources.sync(source['id'], 1)
    assert snapshot(library)['knowledge']
    assert not snapshot(library, id='other')['knowledge_index']
    assert not snapshot(library, engine='godot')['knowledge']
    source = library.sources.patch(source['id'], SourcePatch(expected_version=source['version'], use_enabled=False))
    (root / 'art.md').write_text('美术变化', encoding='utf-8')
    source = library.sources.sync(source['id'], source['version'])
    assert source['last_result']['updated'] == 1 and library.knowledge()[0]['content'] == '美术变化'
    assert not snapshot(library)['knowledge']
    library.sources.patch(source['id'], SourcePatch(expected_version=source['version'], use_enabled=True))
    assert snapshot(library)['knowledge'][0]['content'] == '美术变化'


def test_scan_limits_invalid_files_and_atomic_commit(tmp_path, monkeypatch):
    library, root, source = setup_source(tmp_path)
    (root / 'good.md').write_text('美术文档', encoding='utf-8')
    (root / 'bad.txt').write_bytes(b'\xff\xfe\x00')
    (root / 'big.txt').write_bytes(b'x' * (512 * 1024 + 1))
    (root / '.private').mkdir()
    (root / '.private' / 'secret.md').write_text('不采集', encoding='utf-8')
    (root / 'node_modules').mkdir()
    (root / 'node_modules' / 'dep.md').write_text('不采集', encoding='utf-8')
    source = library.sources.sync(source['id'], 1)
    assert len(library.knowledge()) == 1 and len(source['last_result']['issues']) == 2
    before = library.path.read_bytes()
    monkeypatch.setattr('ruojing.knowledge_sources.MAX_SOURCE_FILES', 1)
    with pytest.raises(ValueError, match='超过 1'):
        library.sources.sync(source['id'], source['version'])
    assert library.knowledge()[0]['content'] == '美术文档'
    source = library.sources.list()[0]
    assert '超过 1' in source['last_error']
    before = library.path.read_bytes()
    monkeypatch.setattr('ruojing.knowledge_sources.MAX_SOURCE_FILES', 200)
    (root / 'good.md').write_text('新内容', encoding='utf-8')
    def fail(_):
        raise OSError('disk full')
    monkeypatch.setattr(library, '_commit', fail)
    with pytest.raises(OSError, match='disk full'):
        library.sources.sync(source['id'], source['version'])
    assert library.path.read_bytes() == before and library.knowledge()[0]['content'] == '美术文档'
    assert not library.sources.list()[0]['running']


def test_scan_rejects_links(tmp_path):
    library, root, source = setup_source(tmp_path)
    outside = tmp_path / 'outside.md'
    outside.write_text('外部内容', encoding='utf-8')
    try:
        (root / 'link.md').symlink_to(outside)
    except OSError:
        pytest.skip('当前系统不允许创建符号链接')
    source = library.sources.sync(source['id'], 1)
    assert not library.knowledge() and source['last_result']['issues'][0]['kind'] == 'error'


def test_concurrent_changes_are_not_overwritten(tmp_path, monkeypatch):
    library, root, source = setup_source(tmp_path)
    (root / 'a.md').write_text('初始', encoding='utf-8')
    source = library.sources.sync(source['id'], 1)
    (root / 'a.md').write_text('源变化', encoding='utf-8')
    original_scan = library.sources._scan
    def scan(current):
        found = original_scan(current)
        with pytest.raises(LibraryConflict, match='正在同步'):
            library.sources.sync(source['id'], source['version'])
        update(library, library.knowledge()[0], content='扫描期间人工修改')
        return found
    monkeypatch.setattr(library.sources, '_scan', scan)
    source = library.sources.sync(source['id'], source['version'])
    assert source['last_result']['issues'][0]['kind'] == 'conflict'
    assert library.knowledge()[0]['content'] == '扫描期间人工修改'


def test_source_api_validation_stale_versions_and_scope(tmp_path, monkeypatch):
    root = tmp_path / 'documents'
    root.mkdir()
    (root / 'spec.md').write_text('美术资料', encoding='utf-8')
    with client(tmp_path / 'store', monkeypatch) as http:
        body = dict(name='资料', root_dir=str(root))
        assert http.post('/api/knowledge-sources', json={**body, 'project_id': 'missing'}).status_code == 422
        assert http.post('/api/knowledge-sources', json={**body, 'roles': ['unknown']}).status_code == 422
        assert http.post('/api/knowledge-sources', json={**body, 'root_dir': 'relative'}).status_code == 422
        response = http.post('/api/knowledge-sources', json=body)
        assert response.status_code == 201
        source = response.json()
        url = '/api/knowledge-sources/' + source['id']
        assert http.post('/api/knowledge-sources', json=body).status_code == 422
        assert http.post(url + '/sync', json={'expected_version': 1}).status_code == 200
        assert http.post(url + '/sync', json={'expected_version': 1}).status_code == 409
        assert http.patch(url, json={'expected_version': 2, 'root_dir': str(root)}).status_code == 422
        assert http.patch(url, json={'expected_version': 2, 'use_enabled': False}).status_code == 200
        assert http.delete(url + '?version=2').status_code == 409
        assert http.delete(url + '?version=3').status_code == 200
        assert http.get('/api/knowledge').json()[0]['status'] == 'archived'


def test_index_searches_beyond_catalog_with_frozen_content_and_role_scope(services):
    from ruojing.runtime.tools import ToolContext, registry
    svc = services(lambda messages, tools: reply('完成'))
    project = svc.storage.create_project('索引检索', 'web', '2d')
    for index in range(25):
        svc.library.save('knowledge', KnowledgeInput(title=f'美术规则 {index}', content=f'美术规则 {index}', source='规范', status='published'))
    target = svc.library.save('knowledge', KnowledgeInput(title='存档格式', content='存档标识是 ruojing-save-v7', source='存档文档', status='published'))
    svc.library.save('knowledge', KnowledgeInput(title='存档配图', content='存档机密配图', source='图', status='published', roles=['artist']))
    frozen = svc.library.snapshot(project, '美术', svc.settings)
    assert len(frozen['knowledge_catalog']) == 20 and len(frozen['knowledge_index']) == 7
    assert 'ruojing-save-v7' not in context_prompt(frozen, 'web_engineer')
    svc.library.delete('knowledge', target['id'], target['version'])
    svc.library = Library(svc.library.path.parent)
    ctx = ToolContext(svc, project['id'], role='web_engineer', session_id='test')
    ctx.state.update(frozen)
    async def run():
        import json
        ok, result = await registry.call(ctx, 'search_knowledge', json.dumps({'query': '存档'}), ['search_knowledge'])
        assert ok and target['id'] in result.text and '机密' not in result.text
        ok, result = await registry.call(ctx, 'read_knowledge', json.dumps({'knowledge_id': target['id']}), ['read_knowledge'])
        assert ok and 'ruojing-save-v7' in result.text
    asyncio.run(run())
    assert ctx.state['knowledge_reads'][0]['version'] == 1
    index_entry = next(item for item in frozen['knowledge_index'] if item['id'] == target['id'])
    (svc.library.path.parent / 'knowledge_versions' / (index_entry['content_hash'] + '.txt')).write_text('被修改', encoding='utf-8')
    with pytest.raises(ValueError, match='校验失败'):
        svc.library.frozen_content(index_entry)


def test_expert_can_search_index_without_initial_catalog(services):
    from ruojing.runtime.team import Team
    target = {}
    def script(messages, tools):
        results = tool_results(messages)
        if not results:
            return reply('', call('search_knowledge', query='存档'))
        if len(results) == 1:
            return reply('', call('read_knowledge', knowledge_id=target['id']))
        return reply('已查到存档版本 v7')
    svc = services(script)
    project = svc.storage.create_project('查询任务', 'web', '2d')
    enable_shared_context(svc, project['id'])
    item = svc.library.save('knowledge', KnowledgeInput(title='存档规范', content='版本 v7', source='制作资料', status='published'))
    target['id'] = item['id']
    team = Team(svc)
    async def run():
        started = team.start(project['id'], '了解背景', 'expert', 'web_engineer')
        await team.active[started['id']]
        return team.get(started['id'])
    run = asyncio.run(run())
    assert not run['context']['knowledge_catalog'] and run['context']['knowledge_index']
    assert run['knowledge_reads'][0]['knowledge_id'] == item['id']
