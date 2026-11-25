"""Thin authenticated transport. Execution and policy live exclusively in the core."""
import json
import os
from contextlib import contextmanager
from urllib.parse import quote, urlsplit

import httpx


def segment(value):
    return quote(value, safe="")


class EventStream:
    def __init__(self, connection):
        self.connection = connection

    def recv(self, timeout):
        """下一帧事件；timeout 秒内没有则返回 None，连接断开抛 ConnectionError。"""
        from websockets.exceptions import ConnectionClosed
        try:
            return json.loads(self.connection.recv(timeout))
        except TimeoutError:
            return None
        except ConnectionClosed as error:
            raise ConnectionError("事件连接已断开") from error


class CoreClient:
    def __init__(self, base_url=None, token=None):
        self.base_url = (base_url or os.environ.get("RUOJING_CORE_URL", "http://127.0.0.1:8765")).rstrip("/")
        self.token = token or os.environ.get("RUOJING_AUTH_TOKEN", "")
        url = urlsplit(self.base_url)
        if url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password or url.query or url.fragment:
            raise ValueError("RUOJING_CORE_URL 必须是完整的 HTTP 服务地址")
        if not self.token:
            raise ValueError("请用 RUOJING_AUTH_TOKEN 设置本次核心服务的创作凭据")

    def request(self, method, path, body=None, *, timeout=30):
        with httpx.Client(timeout=timeout, follow_redirects=False, trust_env=False) as client:
            response = client.request(method, self.base_url + path, json=body,
                                      headers={"Authorization": "Bearer " + self.token})
        if not response.is_success:
            try:
                detail = response.json().get("detail", "请求失败")
            except ValueError:
                detail = "请求失败"
            raise ValueError(f"核心服务返回 {response.status_code}：{detail}")
        return response.json()

    def submit(self, pid, task, *, channel, request_id):
        return self.request("POST", f"/api/projects/{segment(pid)}/runs",
                            {**task, "channel": channel, "request_id": request_id})

    @contextmanager
    def events(self, project_id):
        """Subscribe to one project's /api/ws frames with the same Bearer credential."""
        from websockets.exceptions import InvalidHandshake, InvalidStatus  # 只有 watch 用到，按需加载
        from websockets.sync.client import connect
        url = "ws" + self.base_url[4:] + "/api/ws?project=" + segment(project_id)
        try:
            # 与 request 一致：凭据不经过环境变量里的代理。
            connection = connect(url, additional_headers={"Authorization": "Bearer " + self.token},
                                 proxy=None, max_size=16 * 1024 * 1024)
        except InvalidStatus as error:
            raise ValueError(f"核心服务拒绝了事件连接（HTTP {error.response.status_code}）") from None
        except InvalidHandshake as error:
            raise ConnectionError(f"事件连接握手失败：{error}") from error
        with connection:
            yield EventStream(connection)
