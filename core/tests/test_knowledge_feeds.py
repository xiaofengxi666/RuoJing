import json

import httpx
import pytest

from test_knowledge_remote import transport
from test_knowledge_sources import update
from ruojing.knowledge_sources import SourceInput, SourcePatch
from ruojing.library import Library

AUTHOR = '413072099914717'
IDS = ['7480925394184601634', '6844904116339261447', '7480925394184601635']


def article(identifier):
    return {'article_id': identifier, 'article_info': {'user_id': AUTHOR}}


def author_source(lib, **kw):
    return lib.sources.create(SourceInput(name='作者经验', provider='juejin', author_url=f'https://juejin.cn/user/{AUTHOR}', **kw))


def test_author_pagination_dedup_window_and_retained_history(tmp_path, monkeypatch):
    lib = Library(tmp_path)
    source = author_source(lib, max_articles=2, auto_publish=True)
    round_ = [0]
    cursors = []
    def handler(request):
        assert 'authorization' not in request.headers
        if request.url.host == 'api.juejin.cn':
            assert request.method == 'POST'
            body = json.loads(request.content)
            assert body['user_id'] == AUTHOR and body['sort_type'] == 2
            cursors.append(body['cursor'])
            if round_[0] == 0:
                data = [article(IDS[0])] if body['cursor'] == '0' else [article(IDS[0]), article(IDS[1])]
                return httpx.Response(200, json={'err_no': 0, 'data': data, 'has_more': body['cursor'] == '0', 'cursor': 'next'})
            return httpx.Response(200, json={'err_no': 0, 'data': [article(IDS[2])], 'has_more': False})
        return httpx.Response(200, text=f'<h1 class="article-title">{request.url.path}</h1><div id="article-root">像素经验</div>')
    transport(monkeypatch, handler)
    source = lib.sources.sync(source['id'], 1)
    assert cursors == ['0', 'next'] and source['document_count'] == 2
    round_[0] = 1
    source = lib.sources.sync(source['id'], source['version'])
    assert source['last_result']['retained'] == 2 and source['document_count'] == 3
    assert not source['last_result']['issues'] and len(lib.knowledge()) == 3
    assert all(entry['state'] == 'ready' for entry in lib._data['knowledge_sources'][0]['files'].values())


@pytest.mark.parametrize('result', [
    {'err_no': 1, 'data': [], 'has_more': False},
    {'err_no': 0, 'data': [], 'has_more': True, 'cursor': 'next'},
    {'err_no': 0, 'data': [article(IDS[0])], 'has_more': True, 'cursor': '0'},
    {'err_no': 0, 'data': [{'article_id': IDS[0], 'article_info': {'user_id': 'other'}}], 'has_more': False},
])
def test_author_errors_do_not_commit_partial_import(tmp_path, monkeypatch, result):
    lib = Library(tmp_path)
    source = author_source(lib)
    transport(monkeypatch, lambda request: httpx.Response(200, json=result))
    with pytest.raises(ValueError): lib.sources.sync(source['id'], 1)
    assert not lib.knowledge() and lib.sources.list()[0]['last_status'] == 'failed'


def test_author_empty_result_and_invalid_scope(tmp_path, monkeypatch):
    lib = Library(tmp_path)
    source = author_source(lib)
    transport(monkeypatch, lambda request: httpx.Response(200, json={'err_no': 0, 'data': [], 'has_more': False}))
    source = lib.sources.sync(source['id'], 1)
    assert source['last_status'] == 'completed' and not lib.knowledge()
    for kw in [{'max_articles': 0}, {'max_articles': 101}, {'article_urls': [f'https://juejin.cn/post/{IDS[0]}']}]:
        with pytest.raises(ValueError): author_source(lib, **kw)


def test_author_out_of_window_conflict_remains_visible(tmp_path, monkeypatch):
    lib = Library(tmp_path)
    source = author_source(lib, max_articles=1)
    current, content = [IDS[0]], ['像素初稿']
    def handler(request):
        if request.url.host == 'api.juejin.cn':
            return httpx.Response(200, json={'err_no': 0, 'data': [article(current[0])], 'has_more': False})
        return httpx.Response(200, text=f'<h1 class="article-title">规范</h1><div id="article-root">{content[0]}</div>')
    transport(monkeypatch, handler)
    source = lib.sources.sync(source['id'], 1)
    update(lib, lib.knowledge()[0], content='人工修改')
    content[0] = '作者修改'
    source = lib.sources.sync(source['id'], source['version'])
    assert source['last_result']['issues'][0]['kind'] == 'conflict'
    current[0] = IDS[1]
    source = lib.sources.sync(source['id'], source['version'])
    assert source['last_result']['retained'] == 1
    assert source['last_result']['issues'][0]['kind'] == 'conflict'
    assert source['last_result']['issues'][0]['path'] == IDS[0] + '.md'


def feishu_source(lib, **kw):
    return lib.sources.create(SourceInput(name='飞书策划', provider='feishu', article_urls=['https://team.feishu.cn/wiki/WikiToken'], **kw))


def test_feishu_app_token_wiki_revision_and_secret_redaction(tmp_path, monkeypatch):
    lib = Library(tmp_path)
    source = feishu_source(lib, app_id='cli_demo', app_secret='private-app-secret', auto_publish=True)
    revisions = [1]
    seen = []
    def handler(request):
        seen.append(request.url.path)
        if request.url.path.endswith('/tenant_access_token/internal'):
            assert json.loads(request.content) == {'app_id': 'cli_demo', 'app_secret': 'private-app-secret'}
            return httpx.Response(200, json={'code': 0, 'tenant_access_token': 'ephemeral-access-token'})
        assert request.headers['authorization'] == 'Bearer ephemeral-access-token'
        if request.url.path.endswith('/get_node'):
            assert request.url.params['token'] == 'WikiToken'
            data = {'node': {'obj_type': 'docx', 'obj_token': 'DocToken'}}
        elif request.url.path.endswith('/raw_content'):
            data = {'content': '像素项目美术规范 ' + str(revisions[0])}
        else:
            assert request.url.path.endswith('/documents/DocToken')
            data = {'document': {'title': '制作规范', 'revision_id': revisions[0]}}
        return httpx.Response(200, json={'code': 0, 'data': data})
    transport(monkeypatch, handler)
    source = lib.sources.sync(source['id'], 1)
    first = lib.knowledge()[0]
    assert first['origin']['revision'] == '1' and first['source'].endswith('/wiki/WikiToken')
    assert source['has_app_secret'] and not source['has_token']
    assert not any(secret in json.dumps(source) for secret in ['private-app-secret', 'ephemeral-access-token'])
    assert 'ephemeral-access-token' not in lib.path.read_text(encoding='utf-8')
    source = lib.sources.sync(source['id'], source['version'])
    assert source['last_result']['unchanged'] == 1
    revisions[0] = 2
    source = lib.sources.sync(source['id'], source['version'])
    assert lib.knowledge()[0]['version'] == 2 and lib.knowledge()[0]['history'][0]['content'] == first['content']
    assert seen.count('/open-apis/auth/v3/tenant_access_token/internal') == 3
    with pytest.raises(ValueError, match='新的 App Secret'):
        lib.sources.patch(source['id'], SourcePatch(expected_version=source['version'], app_id='cli_new'))
    source = lib.sources.patch(source['id'], SourcePatch(expected_version=source['version'], app_id='', app_secret='', token='new-token'))
    assert not source['has_app_secret'] and source['has_token']


@pytest.mark.parametrize('failure', ['revision', 'denied', 'non_docx', 'bad_token', 'no_token'])
def test_feishu_failures_leave_knowledge_untouched(tmp_path, monkeypatch, failure):
    lib = Library(tmp_path)
    source = feishu_source(lib, **({'app_id': 'app', 'app_secret': 'sensitive-secret'} if failure == 'bad_token' else {'token': '' if failure == 'no_token' else 'token'}))
    count = [0]
    def handler(request):
        if failure == 'denied': return httpx.Response(403, text='never expose sensitive-secret')
        if failure == 'bad_token': return httpx.Response(200, json={'code': 999, 'msg': 'sensitive-secret'})
        if request.url.path.endswith('get_node'):
            data = {'node': {'obj_type': 'sheet' if failure == 'non_docx' else 'docx', 'obj_token': 'doc'}}
        elif request.url.path.endswith('raw_content'): data = {'content': '文档'}
        else:
            count[0] += 1
            data = {'document': {'title': '标题', 'revision_id': count[0]}}
        return httpx.Response(200, json={'code': 0, 'data': data})
    transport(monkeypatch, handler)
    with pytest.raises(ValueError) as error: lib.sources.sync(source['id'], 1)
    assert 'sensitive-secret' not in str(error.value) and not lib.knowledge()
    assert 'sensitive-secret' not in json.dumps(lib.sources.list())
