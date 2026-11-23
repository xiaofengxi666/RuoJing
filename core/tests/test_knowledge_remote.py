import asyncio
import base64
import hashlib
import json
import threading

import httpx
import pytest

from test_knowledge_sources import setup_source, snapshot
from test_api import client
from ruojing.knowledge_sources import SourceInput, SourcePatch, SourceCancelled
from ruojing.library import KnowledgeInput, Library

REV = 'a' * 40
BLOB = 'b' * 40
SUB = 'c' * 40


def transport(monkeypatch, handler):
    monkeypatch.setattr('ruojing.knowledge_remote._client', lambda: httpx.Client(transport=httpx.MockTransport(handler)))


def node(path='rules.md', **extra):
    return dict(path=path, sha=BLOB, type='blob', mode='100644', **extra)


def blob(content='制作规范'):
    return dict(sha=BLOB, encoding='base64', content=base64.b64encode(content.encode()).decode())


def test_github_commit_pinned_subdirectory_and_unchanged_import(tmp_path, monkeypatch):
    library = Library(tmp_path)
    source = library.sources.create(SourceInput(name='GitHub', provider='github', url='https://github.com/team/docs.git', subdir='docs', token='read-only-secret', auto_publish=True))
    requests = []
    content = ['# 美术规范\n统一尺寸']
    def handler(request):
        requests.append(request)
        assert request.headers['Authorization'] == 'Bearer read-only-secret'
        assert 'secret' not in str(request.url)
        path = request.url.path
        if path.endswith('/commits/HEAD'):
            return httpx.Response(200, json={'sha': REV})
        if path.endswith('/git/trees/' + REV):
            return httpx.Response(200, json={'tree': [dict(path='docs', type='tree', mode='040000', sha=SUB)]})
        if path.endswith('/git/trees/' + SUB):
            return httpx.Response(200, json={'tree': [node(), node('link.md',) | {'mode': '120000'}, node('.private/a.md')]})
        assert path.endswith('/git/blobs/' + BLOB)
        return httpx.Response(200, json=blob(content[0]))
    transport(monkeypatch, handler)
    source = library.sources.sync(source['id'], source['version'])
    item = library.knowledge()[0]
    assert item['source'] == f'https://github.com/team/docs/blob/{REV}/docs/rules.md'
    assert item['origin']['revision'] == REV and source['document_count'] == 1
    assert 'read-only-secret' not in json.dumps(source) and source['has_token'] and 'token' not in source and 'app_secret' not in source
    source = library.sources.sync(source['id'], source['version'])
    assert source['last_result']['unchanged'] == 1 and library.knowledge()[0]['version'] == 1
    content[0] += '\n像素单位'
    source = library.sources.sync(source['id'], source['version'])
    assert source['last_result']['updated'] == 1 and library.knowledge()[0]['version'] == 2
    assert 'secret' not in json.dumps(snapshot(library))
    restarted = Library(tmp_path)
    source = restarted.sources.patch(source['id'], SourcePatch(expected_version=source['version'], token=''))
    assert not source['has_token'] and not restarted._data['knowledge_sources'][0]['token']


def test_atomgit_branch_pin_and_complete_pagination(tmp_path, monkeypatch):
    library = Library(tmp_path)
    source = library.sources.create(SourceInput(name='AtomGit', provider='atomgit', url='https://atomgit.com/team/docs', ref='master', subdir='docs', token='pat'))
    pages = []
    def handler(request):
        assert request.url.host == 'api.atomgit.com'
        assert request.headers['Authorization'] == 'Bearer pat'
        if '/branches/' in request.url.path:
            return httpx.Response(200, json={'commit': {'id': REV}})
        if '/git/trees/' in request.url.path:
            page = int(request.url.params['page'])
            tree_sha = request.url.path.rsplit('/', 1)[1]
            pages.append((tree_sha, page))
            if tree_sha == REV:
                assert 'recursive' not in request.url.params
                nodes = [node(f'other-{i}.md') for i in range(100)] if page == 1 else [dict(path='docs', type='tree', mode='040000', sha=SUB)]
            else:
                assert tree_sha == SUB and request.url.params['recursive'] == '1'
                nodes = [dict(path=f'folder-{i}', type='tree', mode='040000', sha=SUB) for i in range(99)] + [node('first.md')] if page == 1 else [node('last.md')]
            return httpx.Response(200, json={'tree': nodes})
        return httpx.Response(200, json=blob())
    transport(monkeypatch, handler)
    source = library.sources.sync(source['id'], 1)
    assert pages == [(REV, 1), (REV, 2), (SUB, 1), (SUB, 2)] and source['document_count'] == 2
    assert {item['origin']['path'] for item in library.knowledge()} == {'docs/first.md', 'docs/last.md'}
    assert all(item['source'].startswith(f'https://atomgit.com/team/docs/blob/{REV}/docs/') for item in library.knowledge())


def test_atomgit_missing_subdirectory_preserves_previous_sync(tmp_path, monkeypatch):
    library = Library(tmp_path)
    source = library.sources.create(SourceInput(name='Wiki', provider='atomgit', url='https://atomgit.com/team/docs', ref=REV, subdir='catalog'))
    folder = [dict(path='catalog', type='tree', mode='040000', sha=SUB)]
    def handler(request):
        if request.url.path.endswith(REV):
            return httpx.Response(200, json={'tree': folder})
        if request.url.path.endswith(SUB):
            return httpx.Response(200, json={'tree': [node()]})
        return httpx.Response(200, json=blob())
    transport(monkeypatch, handler)
    source = library.sources.sync(source['id'], 1)
    folder.clear()
    with pytest.raises(ValueError, match='子目录不存在'):
        library.sources.sync(source['id'], source['version'])
    assert library._data['knowledge_sources'][0]['files']['catalog/rules.md']['state'] == 'ready'


@pytest.mark.parametrize('failure', ['truncated', 'repeat_page', 'rate_limit', 'redirect', 'malformed', 'missing_mode', 'bad_blob'])
def test_incomplete_remote_round_never_marks_existing_documents_missing(tmp_path, monkeypatch, failure):
    library = Library(tmp_path)
    source = library.sources.create(SourceInput(name='remote', provider='atomgit', url='https://atomgit.com/team/docs', ref=REV, auto_publish=True))
    failing = [False]
    def handler(request):
        if not failing[0]:
            return httpx.Response(200, json={'tree': [node()]} if '/trees/' in request.url.path else blob())
        if failure == 'rate_limit': return httpx.Response(429, text='private-token-must-not-leak')
        if failure == 'redirect': return httpx.Response(302, headers={'Location': 'http://127.0.0.1/private'})
        if failure == 'truncated': return httpx.Response(200, json={'tree': [], 'truncated': True})
        if failure == 'malformed': return httpx.Response(200, json={'tree': [None]})
        if failure == 'missing_mode': return httpx.Response(200, json={'tree': [{'path': 'rules.md', 'sha': BLOB, 'type': 'blob'}]})
        if failure == 'bad_blob':
            return httpx.Response(200, json={'tree': [node()]} if '/trees/' in request.url.path else {'sha': BLOB, 'encoding': 'base64', 'content': '!!!'})
        return httpx.Response(200, json={'tree': [node(f'{i}.md') for i in range(100)]})
    transport(monkeypatch, handler)
    source = library.sources.sync(source['id'], 1)
    before = library.knowledge()
    failing[0] = True
    with pytest.raises(ValueError):
        library.sources.sync(source['id'], source['version'])
    source = library.sources.list()[0]
    assert source['last_status'] == 'failed' and 'private-token' not in source['last_error']
    context = snapshot(library)
    assert library.knowledge() == before and (context['knowledge_catalog'] or context['knowledge_index'])
    assert library._data['knowledge_sources'][0]['files']['rules.md']['state'] == 'ready'


def test_juejin_article_body_links_code_and_incremental_updates(tmp_path, monkeypatch):
    library = Library(tmp_path)
    url = 'https://juejin.cn/post/6844904116339261447'
    source = library.sources.create(SourceInput(name='掘金', provider='juejin', article_urls=[url + '?utm_source=x', url], auto_publish=True))
    html = ['<nav>导航不采集</nav><h1 class="article-title">引擎经验</h1><div id="article-root"><style>css-secret</style><div><h2>计时</h2><p>步长 &amp; 输入</p><pre><code>if x &lt; 2:\n    update()</code></pre><a href="https://example.com/spec">规范</a><script>js-secret</script><img alt="帧图" src="https://example.com/image.png"/></div></div><aside>评论不采集</aside>']
    requests = []
    def handler(request):
        requests.append(str(request.url))
        assert 'Authorization' not in request.headers
        return httpx.Response(200, text=html[0])
    transport(monkeypatch, handler)
    source = library.sources.sync(source['id'], 1)
    item = library.knowledge()[0]
    assert item['source'] == url and source['article_urls'] == [url]
    assert 'if x < 2:\n    update()' in item['content'] and '(https://example.com/spec)' in item['content']
    assert all(text not in item['content'] for text in ['导航不采集', '评论不采集', 'css-secret', 'js-secret'])
    html[0] = html[0].replace('评论不采集', '新的评论')
    source = library.sources.sync(source['id'], source['version'])
    assert source['last_result']['unchanged'] == 1
    html[0] = '<h1>请登录或完成验证</h1>'
    with pytest.raises(ValueError, match='公开文章正文'):
        library.sources.sync(source['id'], source['version'])
    assert library.knowledge()[0] == item and requests == [url] * 3


@pytest.mark.parametrize('fields', [
    {'provider': 'github', 'url': 'https://github.com@127.0.0.1/o/r'},
    {'provider': 'github', 'url': 'https://github.com/o/r?token=secret'},
    {'provider': 'github', 'url': 'https://github.com/o/r', 'subdir': '../private'},
    {'provider': 'juejin', 'article_urls': ['https://juejin.cn.evil.com/post/6844904116339261447']},
    {'provider': 'juejin', 'article_urls': ['http://juejin.cn/post/6844904116339261447']},
    {'provider': 'juejin', 'article_urls': ['https://juejin.cn/user/123']},
    {'provider': 'atomgit', 'url': 'https://atomgit.com/o/r', 'ref': ''},
    {'provider': 'github', 'url': 'https://github.com/o/r', 'token': 'secret\r\nX-Header: x'},
])
def test_invalid_remote_scope_rejected_before_network(tmp_path, fields):
    library = Library(tmp_path)
    with pytest.raises(ValueError):
        library.sources.create(SourceInput(name='invalid', **fields))
    assert not library.sources.list()


def test_scheduler_due_restart_pause_and_failure_retry(tmp_path, monkeypatch):
    library, root, source = setup_source(tmp_path, interval_seconds=900)
    (root / 'a.md').write_text('first', encoding='utf-8')
    current = [100000.0]
    monkeypatch.setattr(library.sources, '_clock', lambda: current[0])
    source = library.sources.patch(source['id'], SourcePatch(expected_version=1, interval_seconds=3600))
    current[0] += 3599
    library.sources.tick()
    assert not library.knowledge()
    restarted = Library(library.path.parent)
    monkeypatch.setattr(restarted.sources, '_clock', lambda: current[0])
    current[0] += 7201
    restarted.sources.tick()
    source = restarted.sources.list()[0]
    assert source['version'] == 3 and source['last_result']['trigger'] == 'scheduled'
    restarted.sources.tick()
    assert restarted.sources.list()[0]['version'] == 3
    monkeypatch.setattr(restarted.sources, '_scan', lambda _: (_ for _ in ()).throw(ValueError('network unavailable')))
    current[0] += 3600
    restarted.sources.tick()
    source = restarted.sources.list()[0]
    assert source['last_status'] == 'failed' and source['version'] == 4
    restarted.sources.tick()
    assert restarted.sources.list()[0]['version'] == 4
    restarted.sources.patch(source['id'], SourcePatch(expected_version=4, interval_seconds=0))
    current[0] += 10000
    restarted.sources.tick()
    assert restarted.sources.list()[0]['version'] == 5


def test_stop_during_scan_commits_no_partial_changes(tmp_path, monkeypatch):
    library, root, source = setup_source(tmp_path, interval_seconds=900)
    entered, release = threading.Event(), threading.Event()
    def scan(_):
        entered.set()
        assert release.wait(5)
        return {'a.md': {'hash': 'new', 'content': 'must not commit'}}
    monkeypatch.setattr(library.sources, '_scan', scan)
    async def run():
        task = asyncio.create_task(asyncio.to_thread(library.sources.sync, source['id'], 1))
        assert await asyncio.to_thread(entered.wait, 5)
        assert library.sources.list()[0]['running']
        library.sources.cancel(source['id'])
        release.set()
        with pytest.raises(SourceCancelled): await task
        library.sources.start()
        await library.sources.close()
        assert library.sources._scheduler is None
    asyncio.run(run())
    source = library.sources.list()[0]
    assert not library.knowledge() and not source['running']
    assert source['last_status'] == 'cancelled' and source['next_sync_at']


def test_task_opt_out_keeps_skills_and_source_sync(tmp_path, monkeypatch):
    root = tmp_path / 'docs'; root.mkdir()
    (root / 'a.md').write_text('美术约定', encoding='utf-8')
    with client(tmp_path / 'store', monkeypatch) as http:
        source = http.post('/api/knowledge-sources', json={'name': 'docs', 'root_dir': str(root), 'auto_publish': True}).json()
        assert http.post(f"/api/knowledge-sources/{source['id']}/sync", json={'expected_version': 1}).status_code == 200
        project = http.post('/api/projects', json={'name': 'opt out', 'engine': 'web', 'dimension': '2d'}).json()
        response = http.post('/api/context/preview', json={'project_id': project['id'], 'prompt': '美术', 'knowledge_enabled': False})
        assert response.status_code == 200, response.text
        context = response.json()
        assert context['knowledge_enabled'] is False and not context['knowledge_catalog'] and not context['knowledge_index'] and not context['knowledge']
        assert context['skills']
        response = http.post(f"/api/projects/{project['id']}/runs", json={'prompt': '美术', 'mode': 'expert', 'role': 'web_engineer', 'knowledge_enabled': False})
        assert response.status_code == 200, response.text
        assert response.json()['knowledge_enabled'] is False and not response.json()['context']['knowledge_index']
        assert http.get('/api/knowledge-sources').json()[0]['last_status'] == 'completed'


def test_task_opt_out_does_not_offer_retrieval_tools(services):
    from conftest import reply
    from ruojing.runtime.team import Team
    offered = []
    def model(messages, tools):
        offered.extend(tool['function']['name'] for tool in tools or [])
        return reply('完成')
    svc = services(model)
    project = svc.storage.create_project('隔离知识', 'web', '2d')
    svc.library.save('knowledge', KnowledgeInput(title='美术规范', content='仅启用时可读', source='制作规范', status='published', project_id=project['id']))
    team = Team(svc)
    async def run():
        started = team.start(project['id'], '查询美术规范', 'expert', 'web_engineer', knowledge_enabled=False)
        await team.active[started['id']]
        return team.get(started['id'])
    run = asyncio.run(run())
    assert offered and 'search_knowledge' not in offered and 'read_knowledge' not in offered
    assert run['context']['skills'] and not run.get('knowledge_reads')


@pytest.mark.parametrize(('knowledge', 'wiki', 'pin', 'expected'), [
    (True, None, None, True), (False, None, None, False),
    (True, False, None, False), (False, True, 'd' * 40, True),
])
def test_expert_request_uses_frozen_wiki(services, monkeypatch, knowledge, wiki, pin, expected):
    from conftest import call, reply, tool_results
    from ruojing import game_wiki
    from ruojing.runtime.team import Team
    from ruojing.submissions import RunInput

    head = 'e' * 40
    original = pin or head
    branch_reads, index_refs, requests, results = [], [], [], []
    def serve(request):
        if request.url.path.endswith('/branches/main'):
            branch_reads.append(head)
            return httpx.Response(200, json={'commit': {'id': head}})
        assert request.url.path.endswith('/contents/search/index.json')
        ref = request.url.params['ref']
        index_refs.append(ref)
        raw = json.dumps([{'title': 'CharacterBody2D', 'topic': '移动', 'excerpt': ref,
                           'path': 'wiki/classes/body.md'}]).encode()
        return httpx.Response(200, json={
            'type': 'file', 'path': 'search/index.json', 'encoding': 'base64',
            'sha': hashlib.sha1(b'blob ' + str(len(raw)).encode() + b'\0' + raw).hexdigest(),
            'content': base64.b64encode(raw).decode(),
        })
    monkeypatch.setattr(game_wiki, '_client', lambda: httpx.Client(transport=httpx.MockTransport(serve)))
    def model(messages, tools):
        nonlocal head
        requests.append([tool['function']['name'] for tool in tools])
        head = 'b' * 40  # main advances after submission and before the first tool call
        if len(requests) == 1 and 'search_game_wiki' in requests[0]:
            return reply('', call('search_game_wiki', platform='godot', query='CharacterBody2D'))
        results.extend(tool_results(messages))
        return reply('完成查阅')

    svc = services(model)
    pid = svc.storage.create_project('Godot 专家知识查询', 'godot', '2d')['id']
    team = Team(svc)
    async def run():
        started = team.gateway.submit(pid, RunInput(prompt='查询角色移动文档', mode='expert', role='godot_engineer',
            knowledge_enabled=knowledge, game_wiki_enabled=wiki, game_wiki_revision=pin))
        await team.active[started['id']]
        return svc.storage.find_run(started['id'])

    finished = asyncio.run(run())
    frozen = finished['context']
    assert requests and ('search_game_wiki' in requests[0]) is expected
    assert frozen['knowledge_enabled'] is knowledge and frozen['game_wiki_enabled'] is expected
    assert frozen['game_wiki_revision'] == (original if expected else None)
    assert branch_reads == ([original] if expected and not pin else [])
    assert index_refs == ([original] if expected else [])
    if expected:
        assert any(f'/blob/{original}/wiki/classes/body.md' in text for text in results)
        [search] = finished['game_wiki_searches']
        [receipt] = [e['data']['receipt']['game_wiki_search'] for e in finished['events']
                     if e['type'] == 'tool.completed' and e['data']['tool'] == 'search_game_wiki']
        assert receipt == search
        assert (search['query'], search['platform'], search['version'], search['revision']) == (
            'CharacterBody2D', 'godot', '4.7', original)
        assert search['sources'] == [dict(title='CharacterBody2D', url=f'{game_wiki.WIKI_URL}/blob/{original}/wiki/classes/body.md',
                                         index_url=f'{game_wiki.WIKI_URL}/blob/{original}/search/index.json')]
    else:
        assert not finished.get('game_wiki_searches')
