"""Discover model IDs from the saved OpenAI-compatible service."""
import asyncio
from ipaddress import ip_address
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, HTTPException, Request

router = APIRouter(prefix="/api/settings")


def _service_url(base_url: str) -> tuple[str, str]:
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
        url = httpx.URL(base_url.rstrip("/") + "/models")
    except (ValueError, httpx.InvalidURL):
        raise HTTPException(422, "模型服务地址无效，请填写不含账号、查询参数或片段的完整 HTTP 地址") from None
    return str(url), parsed.hostname


def _local_service(host: str) -> bool:
    if host.lower().rstrip(".") == "localhost":
        return True
    try:
        address = ip_address(host)
        return address.is_loopback
    except ValueError:
        return False


@router.get("/models")
async def models(request: Request):
    cfg = request.app.state.services.settings.section("llm")
    url, host = _service_url(cfg.get("base_url", ""))
    api_key = cfg.get("api_key", "")
    if not api_key and not _local_service(host):
        raise HTTPException(400, "尚未配置模型服务 API Key，请先在设置中配置")
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    try:
        async with asyncio.timeout(8):
            async with httpx.AsyncClient(timeout=httpx.Timeout(6, connect=3), follow_redirects=False) as client:
                response = await client.get(url, headers=headers)
        response.raise_for_status()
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

    try:
        payload = response.json()
        if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
            raise ValueError
    except (ValueError, UnicodeError):
        raise HTTPException(502, "模型服务返回的列表格式不兼容，请手动填写模型名称") from None

    ids = []
    seen = set()
    for item in payload["data"]:
        model_id = item.get("id") if isinstance(item, dict) else None
        if isinstance(model_id, str):
            model_id = model_id.strip()
            if 0 < len(model_id) <= 200 and model_id not in seen:
                ids.append(model_id)
                seen.add(model_id)
    return {"models": ids}
