"""Public-document fetching: DNS-pinned connections, bounded redirects, no credentials."""
import ipaddress
import socket
import time
from urllib.parse import urljoin, urlsplit

import httpx


def public_address(url):
    try:
        parsed = urlsplit(url)
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        if parsed.scheme not in {"https", "http"} or not parsed.hostname or parsed.username or parsed.password or port not in {80, 443}:
            raise ValueError("仅支持公开 HTTP/HTTPS 页面，不允许登录信息或自定义端口")
        addresses = sorted({item[4][0] for item in socket.getaddrinfo(parsed.hostname, port, type=socket.SOCK_STREAM)})
        ips = [ipaddress.ip_address(address) for address in addresses]
        if not ips or any(not ip.is_global or ip.is_multicast or ip.is_unspecified or ip.is_reserved or ip.is_loopback for ip in ips):
            raise ValueError("链接指向本机或非公网地址，未访问")
        return parsed.hostname.encode('idna').decode(), addresses[0]
    except (OSError, UnicodeError):
        raise ValueError("无法解析公开页面地址") from None


class PublicTransport(httpx.BaseTransport):
    def __init__(self):
        self.transport = httpx.HTTPTransport(retries=0)

    def handle_request(self, request):
        hostname, address = public_address(str(request.url))
        pinned = httpx.Request(request.method, request.url.copy_with(host=address),
                              headers={**dict(request.headers), "host": hostname},
                              extensions={**request.extensions, "sni_hostname": hostname})
        return self.transport.handle_request(pinned)

    def close(self):
        self.transport.close()


def fetch_public(url, *, limit=2 * 1024 * 1024, check=lambda: None, headers_only=False):
    started = time.monotonic()
    with httpx.Client(transport=PublicTransport(), trust_env=False, timeout=10, follow_redirects=False) as client:
        current = url
        for _ in range(4):
            check()
            if time.monotonic() - started > 25:
                raise ValueError("公开页面读取超时")
            try:
                with client.stream("GET", current, headers={"User-Agent": "RuoJing-Knowledge/1.0", "Accept": "text/html"}) as response:
                    if response.status_code in {301, 302, 303, 307, 308}:
                        current = urljoin(current, response.headers.get("location", ""))
                        continue
                    if response.status_code != 200:
                        return {"status": response.status_code, "url": current, "text": ""}
                    if headers_only:
                        return {"status": 200, "url": current, "text": ""}
                    raw = bytearray()
                    for chunk in response.iter_bytes():
                        check()
                        raw.extend(chunk)
                        if len(raw) > limit or time.monotonic() - started > 25:
                            raise ValueError("公开页面超过读取大小或时间限制")
                    return {"status": 200, "url": current, "text": bytes(raw).decode(response.encoding or 'utf-8', errors='strict')}
            except (httpx.HTTPError, UnicodeError):
                raise ValueError("无法读取公开页面，请检查网络或访问权限") from None
    raise ValueError("公开页面重定向过多，未继续访问")
