from urllib.parse import urlsplit

import httpx
import pytest
from starlette.websockets import WebSocketDisconnect

from test_api import client


@pytest.mark.parametrize("origin", ["null", "http://127.0.0.1:34567", "https://foreign.example", "http://testserver.evil.example"])
def test_foreign_browser_cannot_read_write_or_open_events(tmp_path, monkeypatch, origin):
    with client(tmp_path, monkeypatch) as http:
        before = http.get('/api/settings').json()
        for method, path in [('GET', '/api/settings'), ('POST', '/api/projects'), ('PUT', '/api/settings')]:
            response = http.request(method, path, headers={'Origin': origin}, json={'llm': {'model': 'attacker'}})
            assert response.status_code == 403
            assert 'access-control-allow-origin' not in response.headers
        assert http.get('/api/settings').json() == before
        with pytest.raises(WebSocketDisconnect):
            with http.websocket_connect('/api/ws', headers={'Origin': origin}):
                pytest.fail('foreign socket accepted')


@pytest.mark.parametrize('site', ['cross-site', 'same-site'])
def test_no_cors_resource_requests_and_navigation_are_rejected(tmp_path, monkeypatch, site):
    with client(tmp_path, monkeypatch) as http:
        response = http.post('/api/storage/clean', headers={'Sec-Fetch-Site': site})
        assert response.status_code == 403
        assert http.get('/api/settings', headers={'Sec-Fetch-Site': site}).status_code == 403
        assert http.get('/api/settings', headers={'Sec-Fetch-Site': site, 'Referer': 'http://127.0.0.1:34999/game'}).status_code == 403


def test_trusted_dev_origin_and_same_origin_still_work(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        assert http.get('/api/settings', headers={'Host': 'rebound.example', 'Origin': 'http://rebound.example'}).status_code == 403
        for origin in ('http://testserver', 'http://localhost:5173'):
            response = http.options('/api/settings', headers={'Origin': origin, 'Access-Control-Request-Method': 'PUT'})
            assert response.status_code == 204
            assert response.headers['access-control-allow-origin'] == origin
            assert http.get('/api/settings', headers={'Origin': origin}).status_code == 200
        with http.websocket_connect('/api/ws', headers={'Origin': 'http://testserver'}) as ws:
            ws.send_json({'type': 'ping'})
            assert ws.receive_json() == {'type': 'pong'}


def test_preview_only_serves_granted_game_and_rejects_writes(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http, httpx.Client(trust_env=False) as browser:
        project = http.post('/api/projects', json={'name': '隔离测试', 'engine': 'web', 'dimension': '2d'}).json()
        pid = project['id']
        url = http.get(f'/api/projects/{pid}/preview').json()['url']
        origin = f'{urlsplit(url).scheme}://{urlsplit(url).netloc}'
        page = browser.get(url)
        assert page.status_code == 200
        assert urlsplit(url).netloc != 'testserver'
        assert 'sandbox allow-scripts allow-same-origin' in page.headers['content-security-policy']
        assert "connect-src 'self' blob: data:;" in page.headers['content-security-policy']
        assert '/api/projects/' not in page.text
        proxied_url = http.get(f'/api/projects/{pid}/preview', headers={
            'Referer': 'http://localhost:5173/', 'Sec-Fetch-Site': 'same-origin'}).json()['url']
        assert 'parentOrigin="http://localhost:5173"' in browser.get(proxied_url).text
        assert browser.get(url.rsplit('/', 1)[0] + '/src/main.js').status_code == 200
        for suffix in ('/api/settings', '/p/unknown/index.html', '/files/private/settings.json'):
            assert browser.get(origin + suffix).status_code == 404
        for suffix in ('/%2e%2e/settings.json', '/.private', '/src/../../settings.json'):
            assert browser.get(url.rsplit('/', 1)[0] + suffix).status_code == 404
        for method in ('POST', 'PUT', 'PATCH', 'DELETE'):
            assert browser.request(method, url, content='overwrite').status_code == 501
            assert browser.get(url).text == page.text
        assert browser.get(url, headers={'Host': 'evil.example'}).status_code == 404
        redirect = http.get(project['preview_url'] + '?__ruojing_smoke=probe', follow_redirects=False)
        assert redirect.status_code == 307 and redirect.headers['location'].endswith('?__ruojing_smoke=probe')
        artifact = http.get(f'/files/{pid}/game/index.html')
        assert artifact.status_code == 200
        assert artifact.headers['content-security-policy'].startswith('sandbox;')
        dev_asset = http.get(f'/files/{pid}/game/style.css', headers={
            'Referer': 'http://localhost:5173/', 'Sec-Fetch-Site': 'cross-site'})
        assert dev_asset.status_code == 200
        assert dev_asset.headers['cross-origin-resource-policy'] == 'cross-origin'
        assert 'Referer' in dev_asset.headers['vary']
        assert http.delete(f'/api/projects/{pid}').status_code == 200
        assert browser.get(url).status_code == 404


def test_expired_grants_and_symlink_paths_are_not_served(tmp_path, monkeypatch):
    from ruojing.preview import ordinary_file
    root = tmp_path / 'game'
    root.mkdir()
    (root / 'index.html').write_text('game')
    for relative in ('../index.html', 'x/../index.html', '.secrets', 'C:/windows/file', '..\\index.html'):
        with pytest.raises(ValueError):
            ordinary_file(root, relative)
    with client(tmp_path / 'home', monkeypatch) as http, httpx.Client(trust_env=False) as browser:
        pid = http.post('/api/projects', json={'name': 'expiry', 'engine': 'web', 'dimension': '2d'}).json()['id']
        url = http.get(f'/api/projects/{pid}/preview').json()['url']
        preview = http.app.state.services.preview
        preview.grants = {key: (value[0], value[1], 0) for key, value in preview.grants.items()}
        assert browser.get(url).status_code == 404
