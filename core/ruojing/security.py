"""Per-start authentication and browser origin boundary for the local creator service."""
import hmac
import os
import re
import secrets
import time
from urllib.parse import parse_qsl, urlencode, urlsplit

from starlette.responses import JSONResponse, Response


def origin(value: str) -> str:
    try:
        url = urlsplit(value)
        if url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password:
            return ""
        port = url.port or (443 if url.scheme == "https" else 80)
        hostname = url.hostname.lower()
        if ":" in hostname:
            hostname = f"[{hostname}]"
        return f"{url.scheme}://{hostname}:{port}"
    except ValueError:
        return ""


def target(path: str, query: str = "") -> str:
    # Preserve duplicate-parameter order: FastAPI selects the last value.
    return path + "?" + urlencode(parse_qsl(query, keep_blank_values=True))


RESOURCE_API = re.compile(
    r"^/api/(?:projects/[A-Za-z0-9_-]+/(?:download|artifact|commerce/download)|"
    r"(?:examples|templates)/[a-z0-9_-]+/cover)$"
)


class Access:
    def __init__(self):
        # Do not inherit the creator credential into subsequently launched game/engine processes.
        configured = os.environ.pop("RUOJING_AUTH_TOKEN", "")
        if configured and (len(configured) < 32 or not configured.isascii()):
            raise ValueError("RUOJING_AUTH_TOKEN 须为至少 32 个 ASCII 字符")
        self.token = configured or secrets.token_urlsafe(32)
        self.pair_code = secrets.token_urlsafe(24)
        self.sessions: list[str] = []
        self.tickets: dict[str, tuple[str, float, bool]] = {}
        if not configured:
            print(f"若境本机配对码（仅本次启动有效）：{self.pair_code}", flush=True)

    def valid(self, token: str) -> bool:
        return bool(token) and token.isascii() and any(hmac.compare_digest(token, value) for value in [self.token, *self.sessions])

    def pair(self, code: str) -> str | None:
        if not self.pair_code or not code.isascii() or not hmac.compare_digest(code, self.pair_code):
            return None
        self.pair_code = secrets.token_urlsafe(24)
        print(f"若境本机配对码（仅本次启动有效）：{self.pair_code}", flush=True)
        session = secrets.token_urlsafe(32)
        self.sessions.append(session)
        self.sessions = self.sessions[-16:]
        return session

    def issue(self, path: str, query: str = "", *, websocket=False) -> str:
        self.tickets = {key: value for key, value in self.tickets.items() if value[1] > time.monotonic()}
        while len(self.tickets) >= 2048:
            self.tickets.pop(next(iter(self.tickets)))
        ticket = secrets.token_urlsafe(24)
        self.tickets[ticket] = (target(path, query), time.monotonic() + (30 if websocket else 300), websocket)
        return ticket

    def redeem(self, ticket: str, path: str, query: str, *, websocket=False) -> bool:
        entry = self.tickets.get(ticket)
        if not entry or entry[1] <= time.monotonic() or entry[0] != target(path, query) or entry[2] != websocket:
            return False
        if websocket:
            del self.tickets[ticket]
        return True


class CreatorBoundary:
    """Reject foreign browser requests before handlers, including no-CORS writes and WS."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] not in {"http", "websocket"}:
            return await self.app(scope, receive, send)
        headers = dict(scope.get("headers", []))
        request_origin = headers.get(b"origin", b"").decode("latin1")
        scheme = "https" if scope.get("scheme") in {"https", "wss"} else "http"
        host = headers.get(b"host", b"").decode("latin1")
        own = origin(scheme + "://" + host)
        configured = os.environ.get("RUOJING_CREATOR_ORIGINS", "http://127.0.0.1:5173,http://localhost:5173")
        public_url = os.environ.get("RUOJING_COMMUNITY_PUBLIC_URL", "").strip()
        public_origin = origin(public_url) if public_url else ""
        allowed = {own, public_origin, *(origin(item.strip()) for item in configured.split(","))} - {""}
        protected = scope["type"] == "websocket" or scope["path"].startswith(("/api/", "/files/", "/play/")) or scope["path"] in {"/docs", "/redoc", "/openapi.json"}
        source = origin(request_origin or headers.get(b"referer", b"").decode("latin1"))
        scope.setdefault("state", {})["creator_origin"] = source if source in allowed else own
        trusted_hosts = {item.strip().lower() for item in os.environ.get(
            "RUOJING_CREATOR_HOSTS", "127.0.0.1,localhost,::1").split(",")}
        if public_url:
            try:
                configured_url = urlsplit(public_url)
                if configured_url.hostname:
                    trusted_hosts.add(configured_url.hostname.lower())
            except ValueError:
                pass
        try:
            request_url = urlsplit(scheme + "://" + host)
            host_denied = request_url.hostname not in trusted_hosts
            server_port = (scope.get("server") or (None, 80))[1]
            request_port = request_url.port or (443 if scheme == "https" else 80)
            public_host = bool(public_origin and origin(scheme + "://" + host) == public_origin)
            host_denied = host_denied or (request_port != server_port and not public_host)
        except ValueError:
            host_denied = True
        # The public entry page can be opened from another site; this grants no API access.
        entry_navigation = (scope["type"] == "http" and scope["method"] in {"GET", "HEAD"}
            and scope["path"] in {"/", "/index.html"}
            and headers.get(b"sec-fetch-mode") == b"navigate"
            and headers.get(b"sec-fetch-dest") == b"document")
        player_api = re.match(r"^/community/play/post_[a-f0-9]{12}/player/", scope["path"])
        community_navigation = (scope["type"] == "http" and scope["method"] in {"GET", "HEAD"}
            and (scope["path"] == "/community/play" or scope["path"].startswith("/community/play/")) and not player_api)
        denied = host_denied or bool(request_origin) and origin(request_origin) not in allowed and not community_navigation
        # Forms, images, frames and protected navigations may omit Origin. Check their source too.
        if not request_origin and not entry_navigation and not community_navigation and headers.get(b"sec-fetch-site") in {b"cross-site", b"same-site"}:
            denied = denied or origin(headers.get(b"referer", b"").decode("latin1")) not in allowed
        access = getattr(scope["app"].state, "access", None)
        if access is None:
            if scope["type"] == "websocket":
                return await send({"type": "websocket.close", "code": 4401})
            return await JSONResponse({"detail": "服务尚未就绪"}, 503)(scope, receive, send)
        authorization = headers.get(b"authorization", b"").decode("latin1")
        authenticated = access.valid(authorization[7:]) if authorization.startswith("Bearer ") else False
        pairs = parse_qsl(scope.get("query_string", b"").decode("latin1"), keep_blank_values=True)
        tickets = [value for key, value in pairs if key == "__ticket"]
        query = urlencode([(key, value) for key, value in pairs if key != "__ticket"])
        capability = False
        if tickets:
            scope["query_string"] = query.encode("ascii")  # Do not put tickets in access logs.
        if len(tickets) == 1 and (scope["type"] == "websocket" or scope["method"] in {"GET", "HEAD"}):
            capability = access.redeem(tickets[0], scope["path"], query, websocket=scope["type"] == "websocket")
        if capability and not request_origin:
            # A scoped file link can be opened without a Referer, but WS must have a browser Origin.
            capability = scope["type"] != "websocket"
            denied = host_denied if capability else denied
        if denied:
            if scope["type"] == "websocket":
                return await send({"type": "websocket.close", "code": 1008})
            return await JSONResponse({"detail": "创作接口拒绝来自非受信页面的请求"}, 403)(scope, receive, send)
        if scope["type"] == "http" and protected and scope["method"] == "OPTIONS" and request_origin:
            requested = {s.strip().lower() for s in headers.get(b"access-control-request-headers", b"").decode("latin1").split(",") if s.strip()}
            if requested - {"authorization", "content-type", "range"} or headers.get(b"access-control-request-method") not in {b"GET", b"HEAD", b"POST", b"PUT", b"PATCH", b"DELETE"}:
                return await JSONResponse({"detail": "不允许的预检请求"}, 403)(scope, receive, send)
            return await Response(status_code=204, headers={
                "Access-Control-Allow-Origin": request_origin,
                "Access-Control-Allow-Methods": "GET, HEAD, POST, PUT, PATCH, DELETE, OPTIONS",
                "Access-Control-Allow-Headers": "Authorization, Content-Type, Range",
                "Vary": "Origin",
            })(scope, receive, send)
        public = scope["type"] == "http" and ((scope["path"] == "/api/health" and scope["method"] == "GET")
            or (scope["path"] == "/api/access/pair" and scope["method"] == "POST"))
        if protected and not public and not (authenticated or capability):
            if scope["type"] == "websocket":
                return await send({"type": "websocket.close", "code": 4401})
            response_headers = {"Cache-Control": "no-store"}
            if request_origin:
                response_headers.update({"Access-Control-Allow-Origin": request_origin, "Vary": "Origin"})
            return await JSONResponse({"detail": "请连接本次启动的若境服务"}, 401, headers=response_headers)(scope, receive, send)

        async def guarded_send(message):
            if message["type"] == "http.response.start":
                extra = [(b"x-content-type-options", b"nosniff"), (b"referrer-policy", b"no-referrer"), (b"cache-control", b"no-store")]
                community_play = community_navigation
                if protected:
                    # Approved development UIs also load images/models with no-CORS requests.
                    policy = b"cross-origin" if capability or source in allowed and source != own else b"same-origin"
                    extra += [(b"cross-origin-resource-policy", policy),
                              (b"vary", b"Origin, Referer, Sec-Fetch-Site")]
                if request_origin and not denied and protected:
                    extra += [(b"access-control-allow-origin", request_origin.encode("latin1")), (b"vary", b"Origin"),
                              (b"access-control-expose-headers", b"Content-Disposition")]
                if community_play:
                    trusted_landing = re.fullmatch(r"/community/play/post_[a-f0-9]{12}/releases/rel_[a-f0-9]{12}/index\.html", scope["path"])
                    form_action = b"'self' https://*.alipay.com https://*.alipaydev.com" if trusted_landing else b"'none'"
                    extra += [(b"access-control-allow-origin", b"*"),
                              (b"cross-origin-resource-policy", b"cross-origin"),
                              (b"content-security-policy", b"default-src http: https: data: blob:; "
                               b"script-src http: https: data: blob: 'unsafe-inline' 'unsafe-eval' 'wasm-unsafe-eval'; "
                               b"style-src http: https: data: 'unsafe-inline'; img-src http: https: data: blob:; "
                               b"media-src http: https: data: blob:; font-src http: https: data:; "
                               b"connect-src http: https: ws: wss: data: blob:; worker-src http: https: blob:; "
                               b"frame-src http: https: data: blob:; object-src 'none'; base-uri 'none'; form-action "
                               + form_action + b"; frame-ancestors 'none'")]
                # Artifacts may contain active HTML/SVG. Never execute them with creator authority,
                # even when opened directly instead of through the Play panel.
                game_asset = community_play and bool(re.search(
                    r"/releases/rel_[a-f0-9]{12}/play/", scope["path"]))
                if game_asset:
                    extra[-1] = (b"content-security-policy", b"sandbox allow-scripts allow-pointer-lock; "
                                 b"default-src http: https: data: blob:; "
                                 b"script-src http: https: data: blob: 'unsafe-inline' 'unsafe-eval' 'wasm-unsafe-eval'; "
                                 b"style-src http: https: data: 'unsafe-inline'; img-src http: https: data: blob:; "
                                 b"media-src http: https: data: blob:; font-src http: https: data:; "
                                 b"connect-src http: https: ws: wss: data: blob:; worker-src http: https: blob:; "
                                 b"frame-src http: https: data: blob:; object-src 'none'; base-uri 'none'; form-action 'none'")
                elif community_play:
                    pass
                elif scope["path"] == "/mcp-app-sandbox.html":
                    # Only this fixed relay runs UI code. Its nested srcdoc inherits the sandbox and network policy.
                    extra += [(b"content-security-policy", b"sandbox allow-scripts; default-src 'none'; "
                               b"script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; "
                               b"media-src data: blob:; font-src data:; frame-src about:; base-uri 'none'; form-action 'none'")]
                elif scope["path"].startswith("/files/"):
                    extra += [(b"content-security-policy", b"sandbox; default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'")]
                else:
                    # Bundled model decoders need WebAssembly and local Blob workers; JS eval stays disallowed.
                    extra += [(b"content-security-policy", b"frame-ancestors 'none'; object-src 'none'; base-uri 'self'; script-src 'self' 'wasm-unsafe-eval'; worker-src 'self' blob:")]
                message = {**message, "headers": [*message.get("headers", []), *extra]}
            await send(message)
        await self.app(scope, receive, guarded_send)
