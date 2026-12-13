"""Local loopback HTTP/CONNECT egress proxy for managed child processes."""
import asyncio
import base64
import hmac
import ipaddress
import logging
import re
import secrets
import socket
from contextlib import suppress

import h11
from dataclasses import dataclass, field
from typing import Awaitable, Callable
from urllib.parse import urlsplit

_log = logging.getLogger(__name__)

PROXY_USERNAME = "ruojing"
_BASIC_PREFIX = base64.b64encode(b"ruojing:rjpx").decode()
_BASIC_CREDENTIAL = re.compile(re.escape(_BASIC_PREFIX) + r"[A-Za-z0-9+/]{44}")
_MAX_HEADER_BYTES = 32 * 1024
_MAX_HEADERS = 64
_CONNECT_TIMEOUT = 10.0
_DNS_TIMEOUT = 5.0
DEFAULT_HOLD_TIMEOUT = 600.0
DEFAULT_MAX_HELD = 16
DEFAULT_MAX_HELD_PER_CALL = 8


class ProxyError(Exception):
    pass


class ProxyAuthError(ProxyError):
    pass


class ProxyPolicyError(ProxyError):
    pass


class ProxyAddressError(ProxyError):
    pass


def _is_public_ipv4(ip: ipaddress.IPv4Address) -> bool:
    octets = ip.packed
    if (
        octets[0] == 0
        or ip.is_private
        or (octets[0] == 100 and (octets[1] & 0xC0) == 0x40)  # CGNAT 100.64.0.0/10
        or ip.is_loopback
        or ip.is_link_local
        or (octets[0] == 192 and octets[1] == 0 and octets[2] == 0 and octets[3] not in (9, 10))
        or (octets[0] == 192 and octets[1] == 88 and octets[2] == 99)  # 6to4 relay
        or (octets[0] == 192 and octets[1] == 0 and octets[2] == 2)  # TEST-NET-1
        or (octets[0] == 198 and octets[1] == 51 and octets[2] == 100)  # TEST-NET-2
        or (octets[0] == 203 and octets[1] == 0 and octets[2] == 113)  # TEST-NET-3
        or (octets[0] == 198 and (octets[1] & 0xFE) == 18)  # Benchmarking 198.18.0.0/15
        or (octets[0] & 0xF0) == 0xF0  # Reserved 240.0.0.0/4 & limited broadcast
        or ip.is_multicast
    ):
        return False
    return True


def _embedded_ipv4(ip: ipaddress.IPv6Address) -> ipaddress.IPv4Address | None:
    if ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    words = [int.from_bytes(ip.packed[i:i + 2], "big") for i in range(0, 16, 2)]
    # ::w.x.y.z (IPv4-compatible) or 64:ff9b::w.x.y.z (NAT64)
    if (words[:6] == [0, 0, 0, 0, 0, 0]) or (words[:6] == [0x64, 0xFF9B, 0, 0, 0, 0]):
        return ipaddress.IPv4Address(ip.packed[12:16])
    return None


_GLOBAL_V6 = ipaddress.IPv6Network("2000::/3")


def is_public_ip(value: str | ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    try:
        ip = ipaddress.ip_address(value) if isinstance(value, str) else value
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv4Address):
        return _is_public_ipv4(ip)
    embedded = _embedded_ipv4(ip)
    if embedded is not None:
        return _is_public_ipv4(embedded)
    words = [int.from_bytes(ip.packed[i:i + 2], "big") for i in range(0, 16, 2)]
    if (
        ip.is_unspecified
        or ip.is_loopback
        or ip.is_multicast
        or ip.is_private
        or ip.is_link_local
        or ip not in _GLOBAL_V6
        or ip.is_site_local
        or (words[0] == 0x64 and words[1] == 0xFF9B and words[2] == 1)
        or (words[0] == 0x100 and words[1] == 0 and words[2] == 0 and words[3] in (0, 1))
        or (words[0] == 0x2001 and words[1] < 0x200)
        or words[0] == 0x2002
        or (words[0] == 0x2001 and words[1] == 0x0DB8)
        or (words[0] == 0x3FFF and words[1] <= 0x0FFF)
        or words[0] == 0x5F00
    ):
        return False
    return True


def _normalize_domain(value: str) -> str:
    return value.strip().rstrip(".").lower()


def _match_domain(host: str, pattern: str) -> bool:
    host = _normalize_domain(host)
    pattern = _normalize_domain(pattern)
    if not host or not pattern:
        return False
    if pattern == "*":
        return True
    if pattern.startswith("*."):
        suffix = pattern[2:]
        return host == suffix or host.endswith("." + suffix)
    return host == pattern


@dataclass(frozen=True)
class WebsitePolicy:
    allowed_domains: tuple[str, ...] = ()
    denied_domains: tuple[str, ...] = ()
    allow_all: bool = False
    block_private_ips: bool = True

    @classmethod
    def from_csv(cls, allowed: str = "", denied: str = "", *, block_private_ips: bool = True) -> "WebsitePolicy":
        allow_list = tuple(item.strip() for item in allowed.split(",") if item.strip())
        deny_list = tuple(item.strip() for item in denied.split(",") if item.strip())
        allow_all = "*" in allow_list
        return cls(allowed_domains=allow_list, denied_domains=deny_list,
                   allow_all=allow_all, block_private_ips=block_private_ips)

    def allows(self, host: str) -> bool:
        normalized = _normalize_domain(host)
        if not normalized:
            return False
        if self.denies(normalized):
            return False
        if self.allow_all:
            return True
        return any(_match_domain(normalized, pat) for pat in self.allowed_domains)

    def denies(self, host: str) -> bool:
        normalized = _normalize_domain(host)
        return not normalized or any(_match_domain(normalized, pat) for pat in self.denied_domains)


@dataclass(frozen=True)
class ProxyCredential:
    tag: str
    token: str = field(repr=False)

    def proxy_url(self, address: tuple[str, int]) -> str:
        host, port = address
        return f"http://{PROXY_USERNAME}:{self.token}@{host}:{port}"

    def proxy_authorization(self) -> str:
        raw = f"{PROXY_USERNAME}:{self.token}".encode("utf-8")
        return "Basic " + base64.b64encode(raw).decode("ascii")


def _extract_presented_token(header: str) -> str | None:
    parts = header.strip().split(None, 1)
    if len(parts) != 2:
        return None
    scheme, value = parts[0].lower(), parts[1].strip()
    if not value:
        return None
    if scheme == "bearer":
        return value
    if scheme != "basic":
        return None
    try:
        decoded = base64.b64decode(value, validate=True).decode("utf-8")
    except Exception:
        return None
    if ":" not in decoded:
        return None
    username, password = decoded.split(":", 1)
    return password if username == PROXY_USERNAME else None


class CredentialRegistry:
    def __init__(self, session_token: str | None = None):
        self._session_token = session_token or secrets.token_urlsafe(32)
        self._calls: dict[str, ProxyCredential] = {}

    def mint(self, tag: str) -> ProxyCredential:
        cred = ProxyCredential(tag=tag, token="rjpx_" + secrets.token_urlsafe(24))
        self._calls[tag] = cred
        return cred

    def revoke(self, tag: str) -> bool:
        return self._calls.pop(tag, None) is not None

    def revoke_exact(self, credential: ProxyCredential) -> bool:
        if self._calls.get(credential.tag) == credential:
            return self.revoke(credential.tag)
        return False

    def authenticate(self, header: str | None) -> str | None:
        token = _extract_presented_token(header or "")
        if not token or not token.isascii():
            raise ProxyAuthError("missing or malformed proxy credential")
        if hmac.compare_digest(token, self._session_token):
            return None
        for cred in self._calls.values():
            if hmac.compare_digest(token, cred.token):
                return cred.tag
        raise ProxyAuthError("invalid or revoked proxy credential")


@dataclass
class ProxyMetrics:
    allowed: int = 0
    denied_auth: int = 0
    denied_policy: int = 0
    denied_address: int = 0
    errors: int = 0
    held_timeout: int = 0


def _parse_host_port(authority: str, default_port: int) -> tuple[str, int]:
    if not re.fullmatch(r"(?:\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9.-]+)(?::\d+)?", authority):
        raise ValueError("invalid proxy authority")
    parsed = urlsplit("//" + authority)
    host = _normalize_domain(parsed.hostname or "")
    port = parsed.port if parsed.port is not None else default_port
    if not host or len(host) > 253 or not 0 < port < 65536:
        raise ValueError("invalid proxy authority")
    return host, port


async def _default_resolver(host: str, port: int) -> list[str]:
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return [info[4][0] for info in infos]


async def _default_connector(ip: str, port: int) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    return await asyncio.open_connection(ip, port)


class EgressProxy:
    def __init__(
        self,
        policy: WebsitePolicy,
        *,
        resolver: Callable[[str, int], Awaitable[list[str]]] | None = None,
        connector: Callable[[str, int], Awaitable[tuple[asyncio.StreamReader, asyncio.StreamWriter]]] | None = None,
        hold_timeout: float = DEFAULT_HOLD_TIMEOUT,
        max_held: int = DEFAULT_MAX_HELD,
        max_held_per_call: int = DEFAULT_MAX_HELD_PER_CALL,
    ):
        if hold_timeout <= 0 or max_held < 1 or max_held_per_call < 1:
            raise ValueError("invalid egress hold limits")
        self.policy = policy
        self.credentials = CredentialRegistry()
        self.metrics = ProxyMetrics()
        self._resolver = resolver or _default_resolver
        self._connector = connector or _default_connector
        self.hold_timeout = hold_timeout
        self.max_held = max_held
        self.max_held_per_call = max_held_per_call
        self._deciders: dict[str, tuple[Callable[[str], Awaitable[bool]], str]] = {}
        self._clients = {}
        self._start_lock = asyncio.Lock()
        self._held_total = 0
        self._held_per_call: dict[str, int] = {}
        self._server: asyncio.AbstractServer | None = None
        self.address: tuple[str, int] | None = None

    async def start(self) -> tuple[str, int]:
        async with self._start_lock:
            if self._server is None:
                self._server = await asyncio.start_server(self._handle_client, "127.0.0.1", 0, limit=_MAX_HEADER_BYTES)
                self.address = self._server.sockets[0].getsockname()[:2]
            return self.address

    async def close(self) -> None:
        async with self._start_lock:
            if self._server is not None:
                self._server.close()
                await self._server.wait_closed()
                self._server, self.address = None, None
            for tag in list(self.credentials._calls):
                self.revoke_call_credential(tag)
            tasks = list(self._clients)
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    def mint_call_credential(self, tag: str) -> ProxyCredential:
        self.revoke_call_credential(tag)
        return self.credentials.mint(tag)

    def revoke_call_credential(self, tag: str) -> bool:
        if not self.credentials.revoke(tag):
            return False
        self._deciders.pop(tag, None)
        for task, owner in self._clients.items():
            if owner == tag:
                task.cancel()
        return True

    def revoke_credential(self, credential: ProxyCredential) -> bool:
        if self.credentials._calls.get(credential.tag) != credential:
            return False
        return self.revoke_call_credential(credential.tag)

    def register_call_decider(self, tag, decider, *, call_key):
        self._deciders[tag] = decider, call_key

    def unregister_call_decider(self, tag: str) -> bool:
        return self._deciders.pop(tag, None) is not None

    @staticmethod
    def redact(text):
        # The fixed token namespace also redacts output arriving after a call has ended.
        text = re.sub(r"rjpx_[A-Za-z0-9_-]{32}", "[REDACTED]", text)
        return _BASIC_CREDENTIAL.sub("[REDACTED]", text)

    async def _send_error(self, writer: asyncio.StreamWriter, status: int, reason: str, body: str = "") -> None:
        payload = body.encode("utf-8")
        header = (
            f"HTTP/1.1 {status} {reason}\r\n"
            f"Content-Length: {len(payload)}\r\n"
            f"Connection: close\r\n"
            + ("Proxy-Authenticate: Basic realm=\"ruojing\"\r\n" if status == 407 else "")
            + "\r\n"
        ).encode("ascii")
        writer.write(header + payload)
        await writer.drain()

    async def _hold_for_approval(self, host: str, call_tag: str | None) -> bool:
        registered = self._deciders.get(call_tag)
        if registered is None:
            return False
        decider, call_key = registered
        per_call = self._held_per_call.get(call_key, 0)
        if self._held_total >= self.max_held or per_call >= self.max_held_per_call:
            return False
        self._held_total += 1
        self._held_per_call[call_key] = per_call + 1
        try:
            return await asyncio.wait_for(decider(host), self.hold_timeout) is True
        except TimeoutError:
            self.metrics.held_timeout += 1
            return False
        except Exception:
            self.metrics.errors += 1
            return False
        finally:
            self._held_total -= 1
            self._held_per_call[call_key] -= 1
            if not self._held_per_call[call_key]:
                del self._held_per_call[call_key]

    async def _authorize(self, host, origin, call_tag, reader):
        if self.policy.allows(host):
            return b""
        if self.policy.denies(host) or call_tag not in self._deciders:
            raise ProxyPolicyError("domain denied by policy")
        # Bound early body/TLS bytes while held and retire the card if the client leaves.
        prefix = bytearray()
        async def watch_client():
            while len(prefix) <= 65536:
                chunk = await reader.read(8192)
                if not chunk:
                    break
                prefix.extend(chunk)

        approval = asyncio.create_task(self._hold_for_approval(origin, call_tag))
        disconnect = asyncio.create_task(watch_client())
        try:
            done, _ = await asyncio.wait((approval, disconnect), return_when=asyncio.FIRST_COMPLETED)
            if disconnect in done or not approval.result():
                raise ProxyPolicyError("connection not approved")
        finally:
            for task in (approval, disconnect):
                task.cancel()
            await asyncio.gather(approval, disconnect, return_exceptions=True)
        return prefix

    async def _resolve_and_check(self, host: str, port: int) -> list[str]:
        try:
            ips = await asyncio.wait_for(self._resolver(host, port), _DNS_TIMEOUT)
        except Exception as err:
            self.metrics.errors += 1
            raise ProxyError(f"dns resolution failed: {err}") from err
        if not ips:
            self.metrics.errors += 1
            raise ProxyError("no resolved addresses")
        if any(not is_public_ip(ip) for ip in ips):
            self.metrics.denied_address += 1
            raise ProxyAddressError(f"non-public address denied for {host}")
        return ips

    async def _connect_any(self, ips: list[str], port: int) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        last_err: Exception | None = None
        for ip in ips:
            try:
                return await asyncio.wait_for(self._connector(ip, port), _CONNECT_TIMEOUT)
            except Exception as err:
                last_err = err
        self.metrics.errors += 1
        raise ProxyError(f"connect failed: {last_err}")

    @staticmethod
    async def _pipe(reader, writer):
        while chunk := await reader.read(65536):
            writer.write(chunk)
            await writer.drain()
        if writer.can_write_eof():
            writer.write_eof()

    async def _handle_client(self, reader, writer):
        task = asyncio.current_task()
        self._clients[task] = None
        upstream = None
        sending = receiving = None
        try:
            async with asyncio.timeout(10):
                head = await reader.readuntil(b"\r\n\r\n")
            if len(head) > _MAX_HEADER_BYTES or head.count(b"\r\n") > _MAX_HEADERS + 2:
                await self._send_error(writer, 431, "Request Header Fields Too Large")
                return
            incoming = h11.Connection(h11.SERVER, max_incomplete_event_size=_MAX_HEADER_BYTES)
            incoming.receive_data(head)
            request = incoming.next_event()
            if not isinstance(request, h11.Request):
                raise ValueError("invalid request")
            headers = list(request.headers)
            authorization = [v for k, v in headers if k == b"proxy-authorization"]
            if len(authorization) != 1:
                raise ProxyAuthError("missing or ambiguous credential")
            tag = self.credentials.authenticate(authorization[0].decode("ascii"))
            self._clients[task] = tag
            target = request.target.decode("ascii")
            tunnel = request.method == b"CONNECT"
            if tunnel:
                host, port = _parse_host_port(target, 443)
            else:
                url = urlsplit(target)
                if url.scheme != "http" or not url.netloc or url.fragment:
                    raise ValueError("absolute HTTP URL required")
                host, port = _parse_host_port(url.netloc, 80)
            authority = f"[{host}]:{port}" if ":" in host else f"{host}:{port}"
            prefix = await self._authorize(host, authority, tag, reader)
            ips = await self._resolve_and_check(host, port)
            remote, upstream = await self._connect_any(ips, port)
            self.metrics.allowed += 1
            if tunnel:
                writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                await writer.drain()
                upstream.write(prefix)
                sending = asyncio.create_task(self._pipe(reader, upstream))
            else:
                outgoing = h11.Connection(h11.CLIENT)
                hop = {b"connection", b"host", b"proxy-connection", b"proxy-authorization",
                       b"keep-alive", b"upgrade", b"te", b"trailer"}
                for key, value in headers:
                    if key == b"connection":
                        hop.update(part.strip().lower() for part in value.split(b","))
                clean = [(k, v) for k, v in headers if k not in hop]
                clean.extend([(b"host", authority.encode()), (b"connection", b"close")])
                path = (url.path or "/") + (("?" + url.query) if url.query else "")
                upstream.write(outgoing.send(h11.Request(method=request.method, target=path.encode(), headers=clean)))
                await upstream.drain()
                if prefix:
                    incoming.receive_data(bytes(prefix))
                async def send_body():
                    while True:
                        event = incoming.next_event()
                        if event is h11.NEED_DATA:
                            incoming.receive_data(await reader.read(65536))
                        elif isinstance(event, h11.EndOfMessage):
                            upstream.write(outgoing.send(h11.EndOfMessage()))
                            await upstream.drain()
                            return
                        elif isinstance(event, h11.Data):
                            upstream.write(outgoing.send(event))
                            await upstream.drain()
                        else:
                            raise ValueError("invalid request body")
                sending = asyncio.create_task(send_body())
            receiving = asyncio.create_task(self._pipe(remote, writer))
            done, _ = await asyncio.wait((sending, receiving), return_when=asyncio.FIRST_COMPLETED)
            for finished in done:
                finished.result()
            if receiving not in done:
                await receiving
        except ProxyAuthError:
            self.metrics.denied_auth += 1
            await self._send_error(writer, 407, "Proxy Authentication Required")
        except (ProxyPolicyError, ProxyAddressError) as error:
            if isinstance(error, ProxyPolicyError):
                self.metrics.denied_policy += 1
            await self._send_error(writer, 403, "Forbidden")
        except (ValueError, h11.ProtocolError, asyncio.LimitOverrunError):
            if not upstream:
                await self._send_error(writer, 400, "Bad Request")
        except (ProxyError, OSError, TimeoutError, asyncio.IncompleteReadError):
            if not upstream:
                with suppress(OSError):
                    await self._send_error(writer, 502, "Bad Gateway")
        finally:
            for pipe in (sending, receiving):
                if pipe is not None:
                    pipe.cancel()
            writer.close()
            if upstream is not None:
                upstream.close()
            await asyncio.gather(*(p for p in (sending, receiving) if p is not None), return_exceptions=True)
            self._clients.pop(task, None)


def proxy_environment(credential: ProxyCredential, address: tuple[str, int], extra: dict | None = None) -> dict[str, str]:
    url = credential.proxy_url(address)
    env = dict(extra or {})
    env.update({
        "HTTP_PROXY": url,
        "HTTPS_PROXY": url,
        "http_proxy": url,
        "https_proxy": url,
        "ALL_PROXY": url,
        "all_proxy": url,
        "NO_PROXY": "",
        "no_proxy": "",
    })
    return env
