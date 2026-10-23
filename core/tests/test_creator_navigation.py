"""Opening the pairing page from a link must not grant creator authority."""
import pytest
from starlette.applications import Starlette
from starlette.routing import Mount
from starlette.staticfiles import StaticFiles
from starlette.testclient import TestClient

from conftest import TEST_AUTH_TOKEN
from ruojing.security import Access, CreatorBoundary


@pytest.fixture
def entry_client(tmp_path, monkeypatch):
    # Exercise the real static entry without requiring a frontend build or user storage.
    (tmp_path / 'index.html').write_text('<html>Pairing page</html>', encoding='utf-8')
    monkeypatch.setenv('RUOJING_AUTH_TOKEN', TEST_AUTH_TOKEN)
    monkeypatch.setenv('RUOJING_CREATOR_HOSTS', '127.0.0.1,localhost,::1,testserver')
    app = Starlette(routes=[Mount('/', app=StaticFiles(directory=tmp_path, html=True))])
    app.state.access = Access()
    app.add_middleware(CreatorBoundary)
    with TestClient(app) as http:
        yield http


def navigation_headers(site='cross-site', **extra):
    return {'Sec-Fetch-Site': site, 'Sec-Fetch-Mode': 'navigate', 'Sec-Fetch-Dest': 'document', **extra}


@pytest.mark.parametrize('path', ['/', '/index.html'])
@pytest.mark.parametrize('method', ['GET', 'HEAD'])
@pytest.mark.parametrize('site,referer', [
    ('cross-site', 'https://foreign.example/link'),
    ('cross-site', ''),
    ('same-site', 'http://testserver:34567/game'),
    ('same-site', ''),
])
def test_link_opens_public_entry_without_auth(entry_client, path, method, site, referer):
    response = entry_client.request(method, path, headers=navigation_headers(site, Referer=referer))
    assert response.status_code == 200
    assert response.headers['content-type'].startswith('text/html')
    assert "frame-ancestors 'none'" in response.headers['content-security-policy']
    assert 'access-control-allow-origin' not in response.headers
    if method == 'GET':
        assert 'Pairing page' in response.text
    # Opening the entry page does not authenticate the browser.
    assert entry_client.get('/api/settings').status_code == 401


@pytest.mark.parametrize('headers', [
    navigation_headers(Host='rebound.example'),
    navigation_headers(Host='testserver:12345'),
    navigation_headers(Origin='https://foreign.example'),
    navigation_headers(Origin='null'),
    navigation_headers(**{'Sec-Fetch-Dest': 'iframe'}),
    navigation_headers(**{'Sec-Fetch-Dest': 'frame'}),
    {'Sec-Fetch-Site': 'cross-site', 'Sec-Fetch-Mode': 'no-cors', 'Sec-Fetch-Dest': 'image'},
    {'Sec-Fetch-Site': 'same-site'},
])
def test_entry_exception_does_not_bypass_other_boundaries(entry_client, headers):
    assert entry_client.get('/', headers=headers).status_code == 403


@pytest.mark.parametrize('path', ['/api/settings', '/api/health', '/files/private', '/play/private/',
    '/docs', '/redoc', '/openapi.json', '/assets/app.js'])
def test_foreign_navigation_remains_blocked_outside_entry(entry_client, path):
    headers = navigation_headers(Authorization='Bearer ' + TEST_AUTH_TOKEN)
    assert entry_client.get(path, headers=headers).status_code == 403


@pytest.mark.parametrize('path', ['/', '/api/access/pair'])
def test_foreign_form_submission_remains_blocked(entry_client, path):
    assert entry_client.post(path, headers=navigation_headers(), json={'code': 'wrong'}).status_code == 403


def test_address_bar_navigation_still_works(entry_client):
    assert entry_client.get('/').status_code == 200
    assert entry_client.get('/', headers=navigation_headers('none')).status_code == 200
