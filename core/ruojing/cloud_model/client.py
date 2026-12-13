"""The local core's session for the operator-configured cloud gateway."""

import asyncio
import json
import os
import re
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from fastapi import HTTPException
from pydantic import BaseModel, Field, ValidationError

from ..credentials import SecretFilter
from ..model_policy import model_context_window
from ..storage import _atomic_write
from . import Login, ModelOffer, RechargeOrder, RunCharges, Wallet, valid_reference
from .catalog import canonical_model_id


class CloudStatus(BaseModel):
    enabled: bool
    active: bool = False
    signed_in: bool = False
    model: str = ""
    vision_model: str = ""
    username: str = ""
    offers: list[ModelOffer] = Field(default_factory=list)


class Session(BaseModel):
    gateway: str
    token: str = Field(repr=False)
    expires: float
    username: str
    offer: ModelOffer
    offers: list[ModelOffer] = Field(default_factory=list)
    active: bool = True
    media_enabled: bool = False

    @property
    def authenticated(self):
        return bool(re.fullmatch(r"[A-Za-z0-9_-]{43}", self.token) and self.expires > time.time())

    @property
    def vision_model(self) -> str:
        if self.offer.vision:
            return self.offer.model
        return next((item.model for item in self.offers if item.vision), "")


def gateway_url() -> str:
    value = os.environ.get("RUOJING_CLOUD_URL", "").strip().rstrip("/")
    if not value:
        return ""
    url = urlsplit(value)
    local = url.hostname in {"127.0.0.1", "::1", "localhost"}
    if ((url.scheme != "https" and not (url.scheme == "http" and local)) or not url.hostname
            or url.username is not None or url.password is not None or url.query or url.fragment
            or "\\" in value or any(char.isspace() or ord(char) < 32 for char in value)):
        raise ValueError("RUOJING_CLOUD_URL 必须为 HTTPS 地址，本机联调可使用 HTTP")
    url.port
    return value


class CloudConnection:
    def __init__(self, profile: Path):
        self.path = profile / ".cloud-model-session.json"
        self.url = gateway_url()
        self.lock = asyncio.Lock()
        self.session: Session | None = None
        self.redact = SecretFilter(())
        if self.url:
            try:
                session = Session.model_validate_json(self.path.read_bytes())
            except (OSError, ValidationError):
                return
            if session.gateway == self.url:
                self.session = session
                self.redact = SecretFilter((session.token,))

    def _save(self, session: Session):
        _atomic_write(self.path, session.model_dump_json().encode())
        self.session = session
        self.redact = SecretFilter((session.token,))

    def status(self) -> CloudStatus:
        session = self.session
        if not session:
            return CloudStatus(enabled=bool(self.url))
        return CloudStatus(enabled=True, active=session.active, signed_in=session.authenticated,
                           model=session.offer.model, vision_model=session.vision_model, username=session.username,
                           offers=session.offers or [session.offer])

    def configure(self, custom: dict) -> dict:
        session = self.session
        if not session or not session.active:
            return custom
        offer = session.offer
        offers = session.offers or [offer]
        output_limit = max(item.max_output_tokens for item in offers if item.model in {offer.model, session.vision_model})
        return {**custom, "managed_cloud": True, "protocol": "openai", "model": offer.model,
                "vision_model": session.vision_model,
                "base_url": f"{self.url}/v1", "api_key": session.token if session.authenticated else "",
                "use_environment_proxy": False, "explicit_cache": False, "reasoning_effort": "auto",
                "max_tokens": min(custom["max_tokens"], output_limit),
                "truncation_max_tokens": min(custom["truncation_max_tokens"], output_limit),
                "expert_connections": [], "model_prices": [],
                "role_models": {}, "task_models": {}, "team_fusion": {"enabled": False, "lead_model": "", "executor_model": ""},
                "model_limits": [{"pattern": item.model, "context_window": model_context_window(item.model),
                                  "max_output": item.max_output_tokens, "tools": True, "vision": item.vision}
                                 for item in sorted(offers, key=lambda item: -len(item.model))]}

    def media_config(self, custom):
        session = self.session
        enabled = session and session.authenticated and session.media_enabled
        return {**custom, "base_url": f"{self.url}/v1/media" if self.url else "",
                "api_key": session.token if enabled else "", "account": session.username if enabled else ""}

    async def _request(self, method, path, *, token="", body=None, params=None):
        if not self.url:
            raise HTTPException(404, "当前版本尚未启用若境云模型")
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(8, connect=3), trust_env=False,
                                         follow_redirects=False) as http:
                return await http.request(method, self.url + "/v1/" + path, headers=headers, json=body, params=params)
        except httpx.HTTPError:
            raise HTTPException(502, "无法连接若境云模型服务，请稍后重试") from None

    async def _session_request(self, method, path, **kwargs):
        session = self.session
        if not session or not session.authenticated:
            raise HTTPException(409, "请登录若境云模型")
        response = await self._request(method, path, token=session.token, **kwargs)
        if response.status_code == 401:
            self._save(session.model_copy(update={"token": "", "expires": 0}))
            raise HTTPException(409, "云模型登录已过期，请重新登录")
        return response

    async def sign_in(self, login: Login) -> CloudStatus:
        async with self.lock:
            response = await self._request("POST", "login", body={"username": login.username,
                                                                "password": login.password.get_secret_value()})
            if response.status_code == 401:
                raise HTTPException(400, "账号或密码错误")
            if response.status_code == 429:
                raise HTTPException(429, "登录尝试过多，请稍后再试")
            try:
                response.raise_for_status()
                data = response.json()
                wallet = Wallet.model_validate(data["wallet"])
                session = Session(gateway=self.url, token=data["token"], username=wallet.username,
                                  expires=time.time() + min(30 * 86400, int(data["expires_in"])),
                                  offer=ModelOffer.model_validate(wallet.model_dump()), offers=wallet.offers,
                                  media_enabled=wallet.media_enabled)
                if not session.authenticated:
                    raise ValueError
            except (httpx.HTTPError, ValueError, TypeError, KeyError):
                raise HTTPException(502, "云模型登录服务暂时不可用") from None
            prior = self.session
            self._save(session)
            if prior and prior.authenticated:
                try:
                    await self._request("DELETE", "session", token=prior.token)
                except HTTPException:
                    pass
            return self.status()

    async def _fetch_wallet(self) -> Wallet:
        response = await self._session_request("GET", "wallet")
        try:
            response.raise_for_status()
            return Wallet.model_validate(response.json())
        except (httpx.HTTPError, ValueError):
            raise HTTPException(502, "暂时无法读取云模型和积分") from None

    def _sync_offers(self, wallet: Wallet, model: str | None = None) -> ModelOffer:
        default = ModelOffer.model_validate(wallet.model_dump())
        offers = wallet.offers or [default]
        selected = canonical_model_id(model if model is not None else self.session.offer.model)
        offer = next((item for item in offers if canonical_model_id(item.model) == selected), None)
        if offer is None and model is not None:
            raise HTTPException(404, "该云模型未开放，请刷新列表后选择")
        offer = offer or default
        if (offer, offers, wallet.media_enabled) != (self.session.offer, self.session.offers, self.session.media_enabled):
            self._save(self.session.model_copy(update={"offer": offer, "offers": offers, "media_enabled": wallet.media_enabled}))
        return offer

    async def wallet(self) -> Wallet:
        async with self.lock:
            wallet = await self._fetch_wallet()
            offer = self._sync_offers(wallet)
            return wallet.model_copy(update=offer.model_dump())

    async def select_model(self, model: str) -> CloudStatus:
        async with self.lock:
            wallet = await self._fetch_wallet()
            self._sync_offers(wallet, model)
            return self.status()

    async def run_charges(self, run_id: str, offset: int, limit: int) -> RunCharges:
        if not valid_reference(run_id):
            raise HTTPException(422, "创作任务编号无效")
        async with self.lock:
            response = await self._session_request("GET", f"runs/{run_id}/charges", params={"offset": offset, "limit": limit})
            try:
                response.raise_for_status()
                return RunCharges.model_validate(response.json())
            except (httpx.HTTPError, ValueError):
                raise HTTPException(502, "暂时无法读取该任务的扣费明细") from None

    async def recharge(self, *, package=None, order_id=None) -> RechargeOrder:
        async with self.lock:
            if order_id and not valid_reference(order_id):
                raise HTTPException(422, "充值订单号无效")
            path = f"recharges/{order_id}/refresh" if order_id else "recharges"
            response = await self._session_request("POST", path, body={"package": package} if package else None)
            if response.status_code == 404:
                raise HTTPException(404, "充值订单或积分包不可用，请刷新后再试")
            try:
                response.raise_for_status()
                return RechargeOrder.model_validate(response.json())
            except (httpx.HTTPError, ValueError):
                raise HTTPException(502, "支付宝充值暂时不可用，请稍后再试") from None

    async def set_active(self, active: bool) -> CloudStatus:
        async with self.lock:
            session = self.session
            if active and (not session or not session.authenticated):
                raise HTTPException(409, "请先登录若境云模型")
            if session and session.active != active:
                self._save(session.model_copy(update={"active": active}))
            return self.status()

    async def sign_out(self) -> CloudStatus:
        async with self.lock:
            if self.session:
                if self.session.authenticated:
                    response = await self._request("DELETE", "session", token=self.session.token)
                    if response.status_code not in {204, 401}:
                        raise HTTPException(502, "暂时无法退出云模型，请稍后重试")
                self.path.unlink(missing_ok=True)
                self.session = None
                self.redact = SecretFilter(())
            return self.status()
