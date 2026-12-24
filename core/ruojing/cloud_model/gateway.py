"""Standalone inference gateway. The local creator API and MaaS key live in separate processes."""

import asyncio
import base64
import io
import json
import logging
import math
import os
import re
import time
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

import httpx
from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from PIL import Image
from starlette.concurrency import run_in_threadpool

from ..http_sse import sse_payloads
from ..llm import cached_tokens
from ..model_policy import MAAS_FLASH
from . import ModelOffer, RunCharges, Wallet, read_login, read_object, valid_reference
from .catalog import MAAS_MODELS, canonical_model_id, offers_from_env
from .ledger import SESSION_SECONDS, AdmissionError, Ledger, database_path

MAAS_CHAT = "https://api.modelarts-maas.com/v2/chat/completions"
CALL_TIMEOUT = 270
MAX_REQUEST_BYTES = 12 * 1024 * 1024
MAX_TEXT_BYTES = 1024 * 1024
MAX_IMAGES = 12
MAX_STREAM_BYTES = 8 * 1024 * 1024
FINISH_REASONS = {"stop", "tool_calls", "length", "content_filter", "sensitive"}
IMAGE_TYPES = {"image/jpeg": "JPEG", "image/png": "PNG", "image/gif": "GIF", "image/webp": "WEBP"}
log = logging.getLogger(__name__)


def _bearer(request: Request) -> str:
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        raise HTTPException(401, "请登录若境云模型")
    return token


def _image_budget(url, offer: ModelOffer):
    if not isinstance(url, str):
        raise HTTPException(422, "图片须为若境上传的 JPEG、PNG、GIF 或 WebP")
    header, _, data = url.partition(",")
    mime = header.removeprefix("data:").removesuffix(";base64")
    if mime not in IMAGE_TYPES or header != f"data:{mime};base64":
        raise HTTPException(422, "图片须为若境上传的 JPEG、PNG、GIF 或 WebP")
    if offer.model == "glm-5.4" and mime not in {"image/jpeg", "image/png"}:
        raise HTTPException(422, "GLM-5.4 仅支持单张不超过 5 MB 的 JPEG、PNG 图片")
    try:
        decoded = base64.b64decode(data, validate=True)
        if offer.model == "glm-5.4" and len(decoded) > 5_000_000:
            raise HTTPException(422, "GLM-5.4 的单张图片须小于 5 MB")
        with Image.open(io.BytesIO(decoded)) as image:
            if image.format != IMAGE_TYPES[mime] or max(image.size) > 4096 or getattr(image, "is_animated", False):
                raise ValueError
            return 256 + math.ceil(image.width / 14) * math.ceil(image.height / 14)
    except (OSError, ValueError, Image.DecompressionBombError):
        raise HTTPException(422, "无法读取图片，请使用单边不超过 4096 像素的静态图片") from None


def _chat_body(body: dict, offer: ModelOffer) -> tuple[dict, int]:
    if body.get("stream") is not True:
        raise HTTPException(422, "若境云模型须使用流式调用")
    messages = body.get("messages")
    if not isinstance(messages, list) or not 1 <= len(messages) <= 500:
        raise HTTPException(422, "云模型需要 1–500 条消息")
    turns, metered_turns = [], []
    images, image_tokens = 0, 0
    for message in messages:
        if not isinstance(message, dict) or message.get("role") not in ("system", "user", "assistant", "tool"):
            raise HTTPException(422, "云模型消息的角色无效")
        content = message.get("content")
        fields = ("role", "name", "reasoning_content", "tool_calls", "tool_call_id")
        turn = {key: message[key] for key in fields if key in message}
        if isinstance(content, list):
            parts, metered_parts = [], []
            for part in content:
                if isinstance(part, dict) and part.get("type") == "text" and isinstance(part.get("text"), str):
                    text = {"type": "text", "text": part["text"]}
                    parts.append(text)
                    metered_parts.append(text)
                elif (message["role"] == "user" and isinstance(part, dict) and part.get("type") == "image_url"
                      and isinstance(part.get("image_url"), dict)):
                    if not offer.vision:
                        raise HTTPException(422, "该云模型仅支持文本输入，请选用支持图片的模型")
                    images += 1
                    if images > MAX_IMAGES:
                        raise HTTPException(422, f"云模型每次最多处理 {MAX_IMAGES} 张图片")
                    url = part["image_url"].get("url")
                    image_tokens += _image_budget(url, offer)
                    parts.append({"type": "image_url", "image_url": {"url": url}})
                else:
                    raise HTTPException(422, "云模型消息内容类型无效")
            if offer.model == "glm-5.4" and len(parts) > len(metered_parts):
                # MaaS GLM-5.4 expects image blocks before the accompanying text.
                parts.sort(key=lambda part: part["type"] == "text")
            # Some providers accept multimodal arrays only in user turns.
            content = parts if message["role"] == "user" else "\n".join(part["text"] for part in parts)
            metered_content = metered_parts
        elif isinstance(content, str) or (content is None and message["role"] == "assistant"):
            if content is None and offer.model in MAAS_MODELS:
                content = ""
            metered_content = content
        else:
            raise HTTPException(422, "云模型消息内容类型无效")
        turns.append({**turn, "content": content})
        metered_turns.append({**turn, "content": metered_content})
    tools = body.get("tools", [])
    if not isinstance(tools, list) or len(tools) > 128 or any(
            not isinstance(tool, dict) or tool.get("type") != "function"
            or not isinstance(tool.get("function"), dict) for tool in tools):
        raise HTTPException(422, "云模型工具须为函数定义，数量最多 128 个")
    limit = body.get("max_tokens", body.get("max_completion_tokens", offer.max_output_tokens))
    if type(limit) is not int or not 1 <= limit <= offer.max_output_tokens:
        raise HTTPException(422, f"云模型单次最多输出 {offer.max_output_tokens} 个 Token")
    temperature = body.get("temperature", 0.4)
    if type(temperature) not in (int, float) or not 0 <= temperature <= 2:
        raise HTTPException(422, "云模型温度须在 0–2 之间")
    payload = dict(model=offer.model, messages=turns, stream=True, stream_options={"include_usage": True},
                   temperature=temperature)
    # V2 counts both the response and reasoning tokens against this limit.
    output_field = "max_completion_tokens" if offer.model in MAAS_MODELS else "max_tokens"
    payload[output_field] = limit
    # Only the known image-review switch may cross the managed gateway.
    if images and offer.model == MAAS_FLASH and body.get("thinking") == {"type": "disabled"}:
        payload["thinking"] = {"type": "disabled"}
    if tools:
        payload.update(tools=tools, tool_choice="auto")
    # Byte length plus chat-template overhead is deliberately conservative. The
    # hold caps the charge even if the provider counts more input than expected.
    try:
        size = len(json.dumps([metered_turns, tools], ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode())
    except (ValueError, RecursionError):
        raise HTTPException(422, "云模型消息或工具定义无效") from None
    if size > MAX_TEXT_BYTES:
        raise HTTPException(413, "本次对话或工具定义过长，请缩小任务范围")
    input_ceiling = size + image_tokens + 256 + 16 * (len(turns) + len(tools))
    return payload, offer.quote(input_ceiling, limit)


def _usage_counts(value) -> tuple[int, int, int] | None:
    if isinstance(value, dict):
        prompt, completion = value.get("prompt_tokens"), value.get("completion_tokens")
        if all(type(tokens) is int and 0 <= tokens <= 10_000_000 for tokens in (prompt, completion)):
            cached = cached_tokens(value)
            return prompt, completion, cached if cached is not None and cached <= prompt else 0
    return None


class ModelStream:
    """Finish the upstream request after the receiving client has disconnected."""

    def __init__(self):
        self.queue: asyncio.Queue[str | None] = asyncio.Queue()
        self.listening = True

    def send(self, payload):
        if self.listening:
            self.queue.put_nowait(payload)

    async def respond(self):
        try:
            while (payload := await self.queue.get()) is not None:
                yield f"data: {payload}\n\n"
        finally:
            self.listening = False


async def _generate(http, ledger, offer, key, account, reference, body, stream):
    usage, usage_event, finish, done = None, None, None, False
    size = 0
    error = "云模型服务暂时不可用，请查看积分明细后重试"
    try:
        async with (asyncio.timeout(CALL_TIMEOUT),
                    http.stream("POST", MAAS_CHAT, headers={"Authorization": f"Bearer {key}"}, json=body) as response):
            response.raise_for_status()
            async for payload in sse_payloads(response):
                size += len(payload.encode("utf-8"))
                if size > MAX_STREAM_BYTES:
                    raise ValueError("upstream stream too large")
                if payload == "[DONE]":
                    done = True
                    break
                chunk = json.loads(payload)
                if not isinstance(chunk, dict) or chunk.get("error"):
                    raise ValueError("upstream stream error")
                if (counts := _usage_counts(chunk.get("usage"))) is not None:
                    usage, usage_event = counts, chunk["usage"]
                choices = chunk.get("choices") or []
                for choice in choices:
                    if choice.get("index", 0) == 0 and choice.get("finish_reason"):
                        finish = choice["finish_reason"]
                        # A terminal choice is sent only after the ledger commits.
                        choice["finish_reason"] = None
                if choices:
                    chunk.pop("usage", None)
                    stream.send(json.dumps(chunk, ensure_ascii=True))
    except (TimeoutError, httpx.HTTPError, ValueError, TypeError, AttributeError, RecursionError) as failure:
        log.warning("MaaS request %s interrupted (%s)", reference, type(failure).__name__)
    finally:
        try:
            settled = await run_in_threadpool(ledger.settle, account, reference, offer, usage)
            if settled and done and finish in FINISH_REASONS and usage is not None:
                stream.send(json.dumps({"choices": [{"index": 0, "delta": {}, "finish_reason": finish}]}))
                stream.send(json.dumps({"choices": [], "usage": usage_event}))
                stream.send("[DONE]")
            else:
                stream.send(json.dumps({"error": {"code": "cloud_model_upstream", "message": error}}))
        except Exception:
            log.exception("Could not settle MaaS request %s", reference)
            stream.send(json.dumps({"error": {"code": "cloud_model_upstream", "message": error}}))
        finally:
            stream.send(None)


def create_gateway(path: Path, offer: ModelOffer, key: str, *, additional_offers=(),
                   transport=None, configure_recharges=None, media_accounts=()) -> FastAPI:
    if not key or not key.isascii() or any(char.isspace() or ord(char) < 33 or ord(char) == 127 for char in key):
        raise ValueError("请配置有效的 RUOJING_MAAS_API_KEY")
    catalog = [offer, *additional_offers]
    by_model = {item.model: item for item in catalog}
    if len(by_model) != len(catalog) or any(item.run_limit_points != offer.run_limit_points for item in catalog):
        raise ValueError("云模型编号须唯一，所有模型共用单任务积分上限")
    ledger = Ledger(path)
    enabled_media = ledger.media_account_ids(media_accounts)
    recharges = configure_recharges(path) if configure_recharges else None
    jobs: set[asyncio.Task] = set()
    attempts: deque[tuple[float, str]] = deque()

    @asynccontextmanager
    async def lifespan(app):
        async with httpx.AsyncClient(timeout=httpx.Timeout(120, connect=10), follow_redirects=False,
                                     trust_env=False, transport=transport) as http:
            app.state.http = http
            reconcile = asyncio.create_task(recharges.reconcile_pending()) if recharges is not None else None
            try:
                yield
            finally:
                if reconcile is not None:
                    reconcile.cancel()
                    await asyncio.gather(reconcile, return_exceptions=True)
                await asyncio.gather(*jobs, return_exceptions=True)

    app = FastAPI(title="若境云模型", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    async def authenticate(request):
        account = await run_in_threadpool(ledger.authenticate, _bearer(request))
        if account is None:
            raise HTTPException(401, "云模型登录已过期，请重新登录")
        return account

    def read_wallet(account):
        wallet = ledger.wallet(account, offer)
        wallet.offers = catalog
        wallet.media_enabled = account in enabled_media
        if recharges is not None:
            wallet.payment_mode = recharges.provider.config.mode
            wallet.packages = list(recharges.packages.values())
            wallet.recharges = recharges.list(account)
        return wallet

    @app.get("/health")
    async def health():
        return {"ok": True}

    @app.post("/v1/login")
    async def sign_in(request: Request):
        login = await read_login(request)
        now = time.monotonic()
        while attempts and attempts[0][0] <= now - 60:
            attempts.popleft()
        host = request.client.host if request.client else ""
        if len(attempts) >= 60 or sum(address == host for _, address in attempts) >= 8:
            raise HTTPException(429, "登录尝试过多，请稍后再试")
        attempts.append((now, host))
        session = await run_in_threadpool(ledger.sign_in, login)
        if session is None:
            raise HTTPException(401, "账号或密码错误")
        account, token = session
        wallet = await run_in_threadpool(read_wallet, account)
        return JSONResponse({"token": token, "expires_in": SESSION_SECONDS, "wallet": wallet.model_dump()},
                            headers={"Cache-Control": "no-store"})

    @app.get("/v1/wallet", response_model=Wallet)
    async def wallet(request: Request, response: Response):
        account = await authenticate(request)
        response.headers["Cache-Control"] = "no-store"
        return await run_in_threadpool(read_wallet, account)

    @app.get("/v1/runs/{run_id}/charges", response_model=RunCharges)
    async def run_charges(run_id: str, request: Request, response: Response,
                          offset: int = Query(0, ge=0, le=2_000_000_000), limit: int = Query(30, ge=1, le=100)):
        account = await authenticate(request)
        if not valid_reference(run_id):
            raise HTTPException(422, "创作任务编号无效")
        response.headers["Cache-Control"] = "no-store"
        return await run_in_threadpool(ledger.run_charges, account, run_id, offset, limit)

    @app.delete("/v1/session", status_code=204)
    async def sign_out(request: Request):
        await run_in_threadpool(ledger.sign_out, _bearer(request))
        return Response(status_code=204)

    @app.post("/v1/chat/completions")
    async def chat(request: Request):
        account = await authenticate(request)
        reference = request.headers.get("idempotency-key", "") or uuid4().hex
        run = request.headers.get("x-ruojing-run-id", "") or reference
        if not valid_reference(reference) or not valid_reference(run):
            raise HTTPException(422, "云模型请求编号无效")
        payload = await read_object(request, MAX_REQUEST_BYTES)
        model = canonical_model_id(payload.get("model"))
        if not isinstance(model, str) or model not in by_model:
            raise HTTPException(422, "该云模型未开放，请刷新模型列表后重新选择")
        selected = by_model[model]
        body, hold = _chat_body(payload, selected)
        try:
            await run_in_threadpool(ledger.reserve, account, reference, run, selected, hold, CALL_TIMEOUT + 60)
        except AdmissionError as error:
            return JSONResponse({"error": {"code": error.code, "message": str(error)}}, status_code=error.status)
        stream = ModelStream()
        job = asyncio.create_task(_generate(app.state.http, ledger, selected, key, account, reference, body, stream))
        jobs.add(job)
        job.add_done_callback(jobs.discard)
        return StreamingResponse(stream.respond(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    if enabled_media:
        from .media import add_routes as add_media_routes
        add_media_routes(app, ledger, key, authenticate, enabled_media)
    if recharges is not None:
        from .recharge import add_routes

        add_routes(app, recharges, authenticate)
    return app


def from_env() -> FastAPI:
    from .recharge import from_env as configure_recharges

    offer, *additional_offers = offers_from_env()
    return create_gateway(database_path(), offer, os.environ.get("RUOJING_MAAS_API_KEY", ""),
                          additional_offers=additional_offers, configure_recharges=configure_recharges,
                          media_accounts=os.environ.get("RUOJING_MAAS_MEDIA_ACCOUNTS", "").split(","))
