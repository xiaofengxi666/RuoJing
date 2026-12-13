"""若境托管模型的账号、钱包与调用协议。"""

import json
import re
from typing import Literal

from fastapi import HTTPException, Request
from pydantic import BaseModel, Field, SecretStr, ValidationError, model_validator

USERNAME = r"[a-zA-Z0-9][a-zA-Z0-9_.-]{2,39}"
REFERENCE = r"[a-zA-Z0-9_-]{1,100}"


class Login(BaseModel):
    username: str = Field(pattern=f"^{USERNAME}$")
    password: SecretStr = Field(min_length=8, max_length=128)


class ModelOffer(BaseModel):
    model: str = Field(min_length=1, max_length=200)
    label: str = ""
    vision: bool = True
    max_output_tokens: int = Field(ge=256, le=131072)
    input_points_per_1k: int = Field(gt=0, le=1_000_000_000)
    cached_points_per_1k: int = Field(ge=0, le=1_000_000_000)
    output_points_per_1k: int = Field(gt=0, le=1_000_000_000)
    run_limit_points: int = Field(gt=0, le=1_000_000_000)

    @model_validator(mode="after")
    def cached_rate(self):
        if self.cached_points_per_1k > self.input_points_per_1k:
            raise ValueError("缓存命中积分单价不能超过普通输入单价")
        return self

    def quote(self, input_tokens: int, output_tokens: int, cached_tokens: int = 0) -> int:
        numerator = ((input_tokens - cached_tokens) * self.input_points_per_1k
                     + cached_tokens * self.cached_points_per_1k + output_tokens * self.output_points_per_1k)
        return (numerator + 999) // 1000


class PointEntry(BaseModel):
    reference: str
    kind: Literal["credit", "model"]
    points: int
    at: int
    model: str | None = None
    run: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    cached_tokens: int | None = None


class RunCharge(BaseModel):
    run: str
    calls: int
    spent: int
    at: int


class RunCharges(BaseModel):
    calls: int
    spent: int
    entries: list[PointEntry]


class PointPackage(BaseModel):
    id: str = Field(pattern=r"^[a-z0-9_-]{1,40}$")
    points: int = Field(gt=0, le=1_000_000_000, strict=True)
    price_cents: int = Field(gt=0, le=100_000_000, strict=True)


class RechargeOrder(BaseModel):
    id: str
    package: str
    points: int
    price_cents: int
    status: Literal["pending", "paid", "closed"]
    checkout_url: str | None = None


class RechargeInput(BaseModel):
    package: str = Field(pattern=r"^[a-z0-9_-]{1,40}$")


class Wallet(ModelOffer):
    media_enabled: bool = False
    username: str
    available: int
    reserved: int
    entries: list[PointEntry]
    runs: list[RunCharge]
    offers: list[ModelOffer] = Field(default_factory=list)
    payment_mode: Literal["sandbox", "production"] | None = None
    packages: list[PointPackage] = Field(default_factory=list)
    recharges: list[RechargeOrder] = Field(default_factory=list)


async def read_object(request: Request, limit: int) -> dict:
    body = bytearray()
    async for part in request.stream():
        if len(body) + len(part) > limit:
            raise HTTPException(413, "请求内容超过云模型限制")
        body.extend(part)
    try:
        result = json.loads(body)
    except (ValueError, RecursionError):
        raise HTTPException(422, "请求须为有效的 JSON 对象") from None
    if not isinstance(result, dict):
        raise HTTPException(422, "请求须为有效的 JSON 对象")
    return result


async def read_login(request: Request) -> Login:
    try:
        return Login.model_validate(await read_object(request, 2048))
    except ValidationError:
        raise HTTPException(422, "请输入有效的账号和 8–128 位密码") from None


def valid_reference(value: str) -> bool:
    return re.fullmatch(REFERENCE, value) is not None
