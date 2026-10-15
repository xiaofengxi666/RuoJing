import socket

import httpx
import pytest

from ruojing.public_http import PublicTransport, fetch_public, public_address


def dns(monkeypatch, address='93.184.216.34'):
    monkeypatch.setattr(socket, 'getaddrinfo', lambda *a, **kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, '', (address, 443))])


@pytest.mark.parametrize('address', ['127.0.0.1', '10.1.2.3', '169.254.169.254', '::1', 'ff02::1', '224.0.0.1', '0.0.0.0', '192.0.2.1'])
def test_reject_nonpublic_dns(monkeypatch, address):
    dns(monkeypatch, address)
    with pytest.raises(ValueError, match='非公网'):
        public_address('https://example.org/doc')


@pytest.mark.parametrize('url', ['file:///private', 'http://user:password@example.org', 'https://example.org:9999', 'ftp://example.org'])
def test_reject_url_before_dns(monkeypatch, url):
    monkeypatch.setattr(socket, 'getaddrinfo', lambda *a, **kw: pytest.fail('must not resolve'))
    with pytest.raises(ValueError): public_address(url)


def test_transport_pins_ip_and_preserves_sni_host_without_credentials(monkeypatch):
    dns(monkeypatch)
    captured = []
    monkeypatch.setattr(httpx, 'HTTPTransport', lambda **kw: httpx.MockTransport(lambda request: (captured.append(request), httpx.Response(200, text='ok'))[1]))
    result = fetch_public('https://example.org/page')
    assert result['text'] == 'ok'
    assert captured[0].url.host == '93.184.216.34'
    assert captured[0].headers['host'] == 'example.org'
    assert captured[0].extensions['sni_hostname'] == 'example.org'
    assert 'authorization' not in captured[0].headers


def test_private_redirect_blocked_before_connection(monkeypatch):
    monkeypatch.setattr(socket, 'getaddrinfo', lambda host, *a, **kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('127.0.0.1' if host == 'private' else '93.184.216.34', 443))])
    seen = []
    def handler(request):
        seen.append(request)
        return httpx.Response(302, headers={'location': 'http://private/metadata'})
    monkeypatch.setattr(httpx, 'HTTPTransport', lambda **kw: httpx.MockTransport(handler))
    with pytest.raises(ValueError, match='非公网'): fetch_public('https://public.org/')
    assert len(seen) == 1


def test_bounds_and_unavailable_status(monkeypatch):
    dns(monkeypatch)
    monkeypatch.setattr(httpx, 'HTTPTransport', lambda **kw: httpx.MockTransport(lambda request: httpx.Response(200, content=b'x' * 100)))
    with pytest.raises(ValueError, match='大小'): fetch_public('https://example.org/', limit=20)
    assert fetch_public('https://example.org/', limit=20, headers_only=True)['status'] == 200
    monkeypatch.setattr(httpx, 'HTTPTransport', lambda **kw: httpx.MockTransport(lambda request: httpx.Response(403)))
    assert fetch_public('https://example.org/')['status'] == 403
    monkeypatch.setattr(httpx, 'HTTPTransport', lambda **kw: httpx.MockTransport(lambda request: httpx.Response(302, headers={'location': '/again'})))
    with pytest.raises(ValueError, match='重定向过多'): fetch_public('https://example.org/')
