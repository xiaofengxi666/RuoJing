"""Thin authenticated transport. Execution and policy live exclusively in the core."""
import os
from urllib.parse import quote, urlsplit

import httpx


def segment(value):
    return quote(value, safe="")


class CoreClient:
    def __init__(self, base_url=None, token=None):
        self.base_url = (base_url or os.environ.get("RUOJING_CORE_URL", "http://127.0.0.1:8765")).rstrip("/")
        self.token = token or os.environ.get("RUOJING_AUTH_TOKEN", "")
        url = urlsplit(self.base_url)
        if url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password or url.query or url.fragment:
            raise ValueError("RUOJING_CORE_URL 必须是完整的 HTTP 服务地址")
        if not self.token:
            raise ValueError("请用 RUOJING_AUTH_TOKEN 设置本次核心服务的创作凭据")

    def request(self, method, path, body=None):
        with httpx.Client(timeout=30, follow_redirects=False, trust_env=False) as client:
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
