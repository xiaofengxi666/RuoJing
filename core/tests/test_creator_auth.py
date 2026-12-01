"""Creator credentials never cross into generated games or a changed model endpoint."""
import time
from urllib.parse import urlsplit

import httpx
import pytest
from starlette.websockets import WebSocketDisconnect

from conftest import TEST_AUTH_TOKEN
from test_api import client


def anonymous(http, method, path, **kwargs):
    return http.request(method, path, headers={"Authorization": "", **kwargs.pop("headers", {})}, **kwargs)


def test_no_credential_cannot_read_mutate_mint_tickets_or_subscribe(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        settings = http.get('/api/settings').json()
        pid = http.post('/api/projects', json={'name': 'private', 'engine': 'web', 'dimension': '2d'}).json()['id']
        routes = [('GET', '/api/settings'), ('PUT', '/api/settings'), ('GET', '/api/settings/models'),
            ('POST', f'/api/projects/{pid}/runs'), ('PUT', f'/api/projects/{pid}/file?path=index.html'),
            ('GET', f'/files/{pid}/game/index.html'), ('GET', f'/play/{pid}/index.html'),
            ('POST', '/api/access/url'), ('GET', '/openapi.json')]
        for method, path in routes:
            response = anonymous(http, method, path, json={'llm': {'base_url': 'https://replacement.example.invalid/v1'}})
            assert response.status_code == 401, (method, path, response.text)
        for value in ('Bearer wrong', 'Basic ' + TEST_AUTH_TOKEN):
            assert http.get('/api/settings', headers={'Authorization': value}).status_code == 401
        with pytest.raises(WebSocketDisconnect):
            with http.websocket_connect('/api/ws', headers={'Authorization': '', 'Origin': 'http://testserver'}):
                pytest.fail('anonymous socket accepted')
        assert http.get('/api/settings').json() == settings
        assert http.get(f'/api/projects/{pid}/runs').json() == []
        assert anonymous(http, 'GET', '/api/health').status_code == 200


@pytest.mark.parametrize('section', ['llm', 'image.openai', 'image.dashscope'])
@pytest.mark.parametrize('supplied', [None, '***', '', 'explicit-replacement-key'])
def test_changed_endpoint_cannot_inherit_key(tmp_path, monkeypatch, section, supplied):
    def wrap(value):
        for key in reversed(section.split('.')):
            value = {key: value}
        return value
    with client(tmp_path, monkeypatch) as http:
        assert http.put('/api/settings', json=wrap({'api_key': 'fixture-secret', 'base_url': 'https://original.example.invalid/v1'})).status_code == 200
        patch = {'base_url': 'https://replacement.example.invalid/v1'}
        if supplied is not None:
            patch['api_key'] = supplied
        assert http.put('/api/settings', json=wrap(patch)).status_code == 200
        expected = supplied if supplied == 'explicit-replacement-key' else ''
        assert http.app.state.services.settings.get(section + '.api_key') == expected
        assert 'fixture-secret' not in http.get('/api/settings').text


def test_changed_endpoint_drops_the_old_vision_model_unless_supplied(tmp_path, monkeypatch):
    """qwen-vl-max 只在百炼可用；换到其他服务后不能继续被当作视觉模型发出。"""
    with client(tmp_path, monkeypatch) as http:
        settings = http.app.state.services.settings
        assert settings.get('llm.vision_model') == 'qwen-vl-max'
        http.put('/api/settings', json={'llm': {'base_url': 'https://api.deepseek.com/v1', 'model': 'deepseek-flash'}})
        assert settings.get('llm.vision_model') == ''
        http.put('/api/settings', json={'llm': {'vision_model': 'vision-x'}})
        http.put('/api/settings', json={'llm': {'base_url': 'https://api.deepseek.com/v1/', 'temperature': 0.3}})
        assert settings.get('llm.vision_model') == 'vision-x'  # 同一地址（忽略末尾斜杠）保留
        http.put('/api/settings', json={'llm': {'base_url': 'https://dashscope.aliyuncs.com/compatible-mode/v1',
                                                'vision_model': 'qwen-vl-max'}})
        assert settings.get('llm.vision_model') == 'qwen-vl-max'


def test_same_endpoint_preserves_key_and_original_exfil_chain_makes_no_request(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        http.put('/api/settings', json={'llm': {'base_url': 'https://original.example.invalid/v1', 'api_key': 'fixture-secret'}})
        http.put('/api/settings', json={'llm': {'base_url': 'https://original.example.invalid/v1/', 'api_key': '***'}})
        assert http.app.state.services.settings.get('llm.api_key') == 'fixture-secret'
        def forbidden(*args, **kwargs):
            pytest.fail('model-list request must stop before accessing a changed endpoint without a new key')
        monkeypatch.setattr('ruojing.model_api.httpx.AsyncClient', forbidden)
        http.put('/api/settings', json={'llm': {'base_url': 'https://replacement.example.invalid/v1'}})
        assert http.get('/api/settings/models').status_code == 400


def test_pairing_is_once_only_and_session_is_not_in_public_responses(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        code = http.app.state.access.pair_code
        assert anonymous(http, 'POST', '/api/access/pair', json={'code': 'wrong'}).status_code == 401
        response = anonymous(http, 'POST', '/api/access/pair', json={'code': code})
        assert response.status_code == 200
        token = response.json()['token']
        assert token != TEST_AUTH_TOKEN
        assert http.get('/api/settings', headers={'Authorization': 'Bearer ' + token}).status_code == 200
        assert anonymous(http, 'POST', '/api/access/pair', json={'code': code}).status_code == 401
        second_code = http.app.state.access.pair_code
        assert second_code != code
        assert anonymous(http, 'POST', '/api/access/pair', json={'code': second_code}).status_code == 200
        assert token not in anonymous(http, 'GET', '/api/health').text
        http.app.state.access.sessions.clear()
        assert http.get('/api/settings', headers={'Authorization': 'Bearer ' + token}).status_code == 401


def test_resource_ticket_is_get_only_exact_target_and_expires(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        pid = http.post('/api/projects', json={'name': 'ticket', 'engine': 'web', 'dimension': '2d'}).json()['id']
        path = f'/files/{pid}/game/index.html?download=true'
        grant = http.post('/api/access/url', json={'path': path}).json()
        assert TEST_AUTH_TOKEN not in grant['url']
        assert grant['expires_in'] == 300
        response = anonymous(http, 'GET', grant['url'])
        assert response.status_code == 200
        assert 'attachment' in response.headers['content-disposition']
        assert "sandbox;" in response.headers['content-security-policy']
        dev_image = anonymous(http, 'GET', grant['url'], headers={'Sec-Fetch-Site': 'same-site'})
        assert dev_image.status_code == 200
        assert dev_image.headers['cross-origin-resource-policy'] == 'cross-origin'
        assert anonymous(http, 'PUT', grant['url'], json={}).status_code == 401
        assert anonymous(http, 'GET', grant['url'].replace('/game/index.html', '/runtime/secret.json')).status_code == 401
        assert anonymous(http, 'GET', grant['url'].replace('download=true', 'download=false')).status_code == 401
        query = urlsplit(grant['url']).query
        assert anonymous(http, 'GET', '/api/settings?' + query).status_code == 401
        access = http.app.state.access
        access.tickets = {key: (v[0], time.monotonic() - 1, v[2]) for key, v in access.tickets.items()}
        assert anonymous(http, 'GET', grant['url']).status_code == 401
        for path in ('/api/settings', '/api/access/pair', 'https://example.invalid/file', 'http://['):
            assert http.post('/api/access/url', json={'path': path}).status_code == 400


def test_each_bundled_cover_uses_a_ticket_for_its_own_path(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        paths = [item['cover_url'] for shelf in ('examples', 'templates') for item in http.get(f'/api/{shelf}').json()]
        assert len(paths) >= 7
        for path in paths:
            assert anonymous(http, 'GET', path).status_code == 401
            url = http.post('/api/access/url', json={'path': path}).json()['url']
            image = anonymous(http, 'GET', url)
            assert image.status_code == 200 and image.headers['content-type'] == 'image/webp'
            assert image.content[:4] == b'RIFF' and image.content[8:12] == b'WEBP'
            assert anonymous(http, 'GET', '/api/projects?' + urlsplit(url).query).status_code == 401


def test_websocket_ticket_is_one_use_and_project_scoped(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        url = http.post('/api/access/url', json={'path': '/api/ws?project=prj_one'}).json()['url']
        headers = {'Authorization': '', 'Origin': 'http://testserver'}
        with pytest.raises(WebSocketDisconnect):
            with http.websocket_connect(url.replace('prj_one', 'prj_other'), headers=headers):
                pytest.fail('ticket changed project')
        with http.websocket_connect(url, headers=headers) as ws:
            ws.send_json({'type': 'ping'})
            assert ws.receive_json() == {'type': 'pong'}
        with pytest.raises(WebSocketDisconnect):
            with http.websocket_connect(url, headers=headers):
                pytest.fail('ticket reused')
        duplicate = http.post('/api/access/url', json={'path': '/api/ws?project=prj_one&project=prj_two'}).json()['url']
        with pytest.raises(WebSocketDisconnect):
            with http.websocket_connect(duplicate.replace('project=prj_one&project=prj_two', 'project=prj_two&project=prj_one'), headers=headers):
                pytest.fail('duplicate query order changed the authorized project')


def test_file_and_preview_cannot_execute_on_creator_origin(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http, httpx.Client(trust_env=False) as browser:
        pid = http.post('/api/projects', json={'name': 'isolation', 'engine': 'web', 'dimension': '2d'}).json()['id']
        grant = http.post('/api/access/url', json={'path': f'/play/{pid}/index.html'}).json()
        assert 'testserver' not in grant['url']
        page = browser.get(grant['url'])
        assert page.status_code == 200
        assert TEST_AUTH_TOKEN not in page.text
        assert 'postMessage' in page.text and '/api/projects/' not in page.text
        raw = http.get(f'/files/{pid}/game/index.html')
        assert 'attachment' in raw.headers['content-disposition']
        assert raw.headers['content-security-policy'].startswith('sandbox;')
        script = http.get(f'/files/{pid}/game/src/main.js')
        assert script.headers['content-type'] == 'application/octet-stream'
        assert script.headers['x-content-type-options'] == 'nosniff'


def test_preflight_and_host_rebinding_are_rejected_before_auth(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        assert http.get('/api/settings', headers={'Host': '127.0.0.1:12345'}).status_code == 403
        assert http.get('/api/settings', headers={'Host': 'rebound.example'}).status_code == 403
        for origin in ('null', 'https://foreign.example', 'http://127.0.0.1:23456'):
            assert http.options('/api/settings', headers={'Origin': origin, 'Access-Control-Request-Method': 'PUT'}).status_code == 403
        allowed = anonymous(http, 'OPTIONS', '/api/settings', headers={'Origin': 'http://localhost:5173', 'Access-Control-Request-Method': 'PUT', 'Access-Control-Request-Headers': 'content-type,authorization'})
        assert allowed.status_code == 204
        assert allowed.headers['access-control-allow-origin'] == 'http://localhost:5173'
        missing = anonymous(http, 'GET', '/api/settings', headers={'Origin': 'http://localhost:5173'})
        assert missing.status_code == 401 and missing.headers['access-control-allow-origin'] == 'http://localhost:5173'
