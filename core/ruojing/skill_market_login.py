"""Loopback OAuth handoff; access tokens stay in the Core process."""
import asyncio
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

from .config import SkillMarketSettings
from .skill_market import MarketError, SkillMarket


class MarketLogin:
    def __init__(self, services):
        self.services = services
        self._lock = threading.Lock()
        self._attempts = {}

    async def start(self):
        client = SkillMarket(self.services)
        loop = asyncio.get_running_loop()
        identity = secrets.token_urlsafe(24)
        client_state = secrets.token_urlsafe(32)
        attempt = {"status": "waiting", "error": "", "account": None, "expires": time.monotonic() + 300}
        manager = self

        class Callback(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                parsed = urlsplit(self.path)
                query = parse_qs(parsed.query)
                state = query.get("client_state", [""])[0]
                valid = (parsed.path == "/callback" and secrets.compare_digest(state, client_state)
                         and query.get("oauth_provider", [client.config.oauth_provider])[0] == client.config.oauth_provider)
                with manager._lock:
                    valid = valid and attempt["status"] == "waiting" and time.monotonic() < attempt["expires"]
                    if valid:
                        attempt["status"] = "exchanging"
                if not valid:
                    self.send_error(400, "Login session is no longer available")
                    return
                session = query.get("oauth_session", [""])[0]
                if not session or len(session) > 4096:
                    with manager._lock:
                        attempt.update(status="failed", error="市场登录未完成，请返回若境重新登录")
                else:
                    future = asyncio.run_coroutine_threadsafe(manager._complete(client, session, attempt), loop)
                    try:
                        future.result(timeout=60)
                    except Exception:
                        future.cancel()
                        with manager._lock:
                            attempt.update(status="failed", error="市场登录未完成，请在若境查看状态后重试")
                body = ("<!doctype html><html lang='zh-CN'><meta charset='utf-8'><title>若境市场登录</title>"
                        "<h1>市场登录结果已返回若境</h1><p>请关闭此页面，回到若境查看连接状态。</p></html>").encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
                self.end_headers()
                self.wfile.write(body)

        class LoopbackServer(HTTPServer):
            def get_request(self):
                connection, address = super().get_request()
                connection.settimeout(2)
                return connection, address

        server = LoopbackServer(("127.0.0.1", 0), Callback)
        server.timeout = 0.5
        with self._lock:
            for old in self._attempts.values():
                if old["status"] in {"waiting", "exchanging"}:
                    old.update(status="cancelled", error="已开始新的登录")
            self._attempts = {identity: attempt}

        def serve():
            try:
                while attempt["status"] == "waiting" and time.monotonic() < attempt["expires"]:
                    server.handle_request()
            finally:
                server.server_close()
                with self._lock:
                    if attempt["status"] == "waiting":
                        attempt.update(status="expired", error="登录已超时，请重新登录")

        threading.Thread(target=serve, daemon=True, name="skill-market-oauth").start()
        redirect = "http://127.0.0.1:" + str(server.server_port) + "/callback?" + urlencode({"client_state": client_state})
        return {"id": identity, "url": client.base + "/api/v1/auth/oauth/" + client.config.oauth_provider
                + "/start?" + urlencode({"redirect_to": redirect}), "expires_in": 300}

    async def _complete(self, client, session, attempt):
        try:
            result = await client.request("POST", "/auth/oauth/" + client.config.oauth_provider + "/session",
                                           authenticated=False, json={"session": session})
            token = result.get("access_token")
            if not isinstance(token, str) or not token:
                raise MarketError("市场没有返回有效的登录令牌")
            new_config = SkillMarketSettings(base_url=client.base, api_key=token, oauth_provider=client.config.oauth_provider)
            account = result.get("user")
            if not isinstance(account, dict) or not account.get("id"):
                raise MarketError("市场没有返回有效的用户信息")
            with self._lock:
                current = SkillMarketSettings(**self.services.settings.section("skill_market"))
                if attempt["status"] != "exchanging" or current != client.config:
                    attempt.update(status="cancelled", error="市场连接已修改，本次登录未保存")
                    return
                self.services.settings.update({"skill_market": new_config.model_dump()})
                attempt.update(status="complete", account={key: account.get(key) for key in ("id", "login", "username", "name")})
        except (MarketError, ValueError, OSError) as error:
            with self._lock:
                attempt.update(status="failed", error=str(error) if isinstance(error, MarketError) else "无法保存市场登录，请重新连接")

    def status(self, identity):
        with self._lock:
            attempt = self._attempts.get(identity)
            if not attempt:
                return {"status": "expired", "error": "登录会话不存在或已过期", "account": None}
            return {key: attempt[key] for key in ("status", "error", "account")}

    def cancel(self, identity):
        with self._lock:
            attempt = self._attempts.get(identity)
            if attempt and attempt["status"] in {"waiting", "exchanging"}:
                attempt.update(status="cancelled", error="已取消登录")

    def close(self):
        with self._lock:
            for attempt in self._attempts.values():
                if attempt["status"] in {"waiting", "exchanging"}:
                    attempt.update(status="cancelled", error="若境已关闭")
