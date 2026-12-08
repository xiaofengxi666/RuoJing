"""Discover model IDs from the configured model service."""
import asyncio
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, HTTPException, Request

from .llm import is_local_model_host
from .model_protocols import api_base, model_headers

router = APIRouter(prefix="/api/settings")


def _service_url(base_url: str, protocol: str = "openai") -> tuple[str, str]:
    if not isinstance(base_url, str) or not base_url.strip():
        raise HTTPException(400, "尚未配置模型服务地址，请先在设置中配置")
    base_url = base_url.strip()
    try:
        parsed = urlsplit(base_url)
        if (parsed.scheme not in {"http", "https"} or not parsed.hostname
                or parsed.username is not None or parsed.password is not None
                or parsed.query or parsed.fragment or "\\" in base_url
                or any(char.isspace() or ord(char) < 32 for char in base_url)):
            raise ValueError
        # Reading port validates malformed or out-of-range ports before any request.
        parsed.port
        url = httpx.URL(api_base(base_url, protocol) + "/models")
    except (ValueError, httpx.InvalidURL):
        raise HTTPException(422, "模型服务地址无效，请填写不含账号、查询参数或片段的完整 HTTP 地址") from None
    return str(url), parsed.hostname


@router.get("/models")
async def models(request: Request):
    settings = request.app.state.services.settings
    cfg = settings.section("llm")
    if cfg.get("managed_cloud"):
        if not cfg.get("api_key"):
            raise HTTPException(409, "请重新登录若境云模型")
        return {"models": [offer.model for offer in settings.cloud.status().offers]}
    protocol = cfg.get("protocol", "openai")
    url, host = _service_url(cfg.get("base_url", ""), protocol)
    api_key = cfg.get("api_key", "")
    if not api_key and not is_local_model_host(host):
        raise HTTPException(400, "尚未配置模型服务 API Key，请先在设置中配置")
    headers = model_headers(protocol, api_key)
    params, cursors, items = {}, set(), []
    try:
        async with asyncio.timeout(8):
            async with httpx.AsyncClient(timeout=httpx.Timeout(6, connect=3), follow_redirects=False,
                                         trust_env=cfg.get("use_environment_proxy", True)) as client:
                while True:
                    response = await client.get(url, headers=headers, params=params)
                    response.raise_for_status()
                    try:
                        payload = response.json()
                        page = payload.get("models" if protocol == "google" else "data") if isinstance(payload, dict) else None
                        if not isinstance(page, list):
                            raise ValueError
                        items.extend(page)
                        cursor = (payload.get("nextPageToken") if protocol == "google"
                                  else payload.get("last_id") if protocol == "anthropic" and payload.get("has_more") else None)
                        if not cursor:
                            break
                        if not isinstance(cursor, str) or cursor in cursors:
                            raise ValueError
                        cursors.add(cursor)
                        params = {"pageToken" if protocol == "google" else "after_id": cursor}
                    except (ValueError, UnicodeError):
                        raise HTTPException(502, "模型服务返回的列表格式不兼容，请手动填写模型名称") from None
    except (TimeoutError, httpx.TimeoutException):
        raise HTTPException(504, "获取模型列表超时，请稍后重试或手动填写模型名称") from None
    except httpx.HTTPStatusError as error:
        if error.response.status_code in {401, 403}:
            raise HTTPException(400, "模型服务鉴权失败，请检查 API Key 和访问权限") from None
        if error.response.status_code in {404, 405, 501}:
            raise HTTPException(502, "当前服务不支持获取模型列表，请手动填写模型名称") from None
        raise HTTPException(502, "模型服务暂时无法返回列表，请稍后重试或手动填写模型名称") from None
    except (httpx.HTTPError, ValueError):
        # Never expose provider bodies or exception text, which can contain credentials.
        raise HTTPException(502, "无法连接模型服务，请检查服务地址和网络，或手动填写模型名称") from None

    ids = []
    seen = set()
    for item in items:
        if protocol == "google" and isinstance(item, dict):
            methods = item.get("supportedGenerationMethods")
            if methods is not None and (not isinstance(methods, list) or "generateContent" not in methods):
                continue
            model_id = item.get("name")
            if isinstance(model_id, str):
                model_id = model_id.removeprefix("models/")
        else:
            model_id = item.get("id") if isinstance(item, dict) else None
        if isinstance(model_id, str):
            model_id = model_id.strip()
            if 0 < len(model_id) <= 200 and model_id not in seen:
                ids.append(model_id)
                seen.add(model_id)
    return {"models": ids}
