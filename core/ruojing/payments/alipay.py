"""Vibe Pay basic web payments: RSA2 page.pay, verified query and notifications.

Protocol: https://aipay.alipay.com/docs/vibe-pay/ai-web-app-payment-qianyi/
ai-web-app-payment-integration-guide.html
"""
import base64
import json
import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlencode, urlsplit

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

GATEWAYS = {
    "sandbox": "https://openapi-sandbox.dl.alipaydev.com/gateway.do",
    "production": "https://openapi.alipay.com/gateway.do",
}


class PaymentError(ValueError):
    pass


def cents(value) -> int:
    try:
        amount = Decimal(str(value))
        if not amount.is_finite() or amount < 0 or amount * 100 != (amount * 100).to_integral_value():
            raise ValueError
        return int(amount * 100)
    except (InvalidOperation, ValueError, TypeError):
        raise PaymentError("支付金额格式无效") from None


def canonical(params: dict, *, notify: bool = False) -> bytes:
    excluded = {"sign", "sign_type"} if notify else {"sign"}
    return "&".join(f"{key}={params[key]}" for key in sorted(params)
                    if key not in excluded and params[key] not in (None, "")).encode("utf-8")


@dataclass
class PayConfig:
    mode: str = "sandbox"
    app_id: str = ""
    seller_id: str = ""
    private_key: str = ""
    alipay_public_key: str = ""
    public_url: str = ""

    @classmethod
    def from_env(cls):
        mode = os.getenv("RUOJING_PAY_MODE", "sandbox")
        if mode == "demo":
            # Demo must work even if an old .env still refers to unavailable merchant key files.
            return cls(mode="demo")
        def key(name):
            filename = os.getenv(name + "_FILE", "")
            return Path(filename).read_text("utf-8") if filename else os.getenv(name, "").replace("\\n", "\n")
        return cls(mode=mode, app_id=os.getenv("ALIPAY_APP_ID", ""),
                   seller_id=os.getenv("ALIPAY_SELLER_ID", ""), private_key=key("ALIPAY_PRIVATE_KEY"),
                   alipay_public_key=key("ALIPAY_PUBLIC_KEY"), public_url=os.getenv("RUOJING_PUBLIC_URL", "").rstrip("/"))


class Alipay:
    def __init__(self, config: PayConfig):
        self.config = config
        self.private_key = self.public_key = None
        self.issue = ""
        if config.mode == "demo":
            return
        try:
            if config.mode not in GATEWAYS:
                raise PaymentError("收款环境必须是 sandbox、production 或 demo")
            url = urlsplit(config.public_url)
            if url.scheme != "https" or not url.netloc or url.path not in ("", "/") or url.query or url.fragment or url.username:
                raise PaymentError("请配置独立商店的 HTTPS 根域名 RUOJING_PUBLIC_URL")
            if not config.app_id.isdigit() or not config.seller_id.isdigit():
                raise PaymentError("请配置 ALIPAY_APP_ID 和收款账户 ALIPAY_SELLER_ID")
            self.private_key = serialization.load_pem_private_key(config.private_key.encode(), password=None)
            self.public_key = serialization.load_pem_public_key(config.alipay_public_key.encode())
            if not isinstance(self.private_key, rsa.RSAPrivateKey) or not isinstance(self.public_key, rsa.RSAPublicKey):
                raise ValueError
            if self.private_key.key_size < 2048 or self.public_key.key_size < 2048:
                raise ValueError
        except PaymentError as error:
            self.issue = str(error)
        except (ValueError, TypeError):
            self.issue = "请配置 PEM 格式的 RSA 应用私钥和支付宝公钥（至少 2048 位）"

    @property
    def ready(self):
        return self.config.mode == "demo" or bool(self.private_key and self.public_key and not self.issue)

    def require_ready(self):
        if not self.ready:
            raise PaymentError(self.issue or "收款服务尚未配置")

    def params(self, method: str, biz: dict, **extra) -> dict:
        self.require_ready()
        if self.config.mode == "demo":
            raise PaymentError("演示环境不调用支付宝")
        params = dict(app_id=self.config.app_id, method=method, format="JSON", charset="utf-8", sign_type="RSA2",
                      timestamp=datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S"),
                      version="1.0", biz_content=json.dumps(biz, ensure_ascii=False, separators=(",", ":")), **extra)
        params["sign"] = base64.b64encode(self.private_key.sign(canonical(params), padding.PKCS1v15(), hashes.SHA256())).decode()
        return params

    def checkout_url(self, order: dict) -> str:
        subject = "".join(c for c in order["title"] if c not in "/,=&\r\n")[:100] or "游戏完整版本"
        params = self.params("alipay.trade.page.pay", {
            "out_trade_no": order["id"], "total_amount": f'{order["price_cents"] // 100}.{order["price_cents"] % 100:02}',
            "subject": subject, "product_code": "FAST_INSTANT_TRADE_PAY", "timeout_express": "30m",
        }, notify_url=self.config.public_url + "/api/pay/notify", return_url=self.config.public_url + "/?payment_return=1")
        return GATEWAYS[self.config.mode] + "?" + urlencode(params)

    def verify(self, content: bytes, signature: str):
        self.require_ready()
        try:
            self.public_key.verify(base64.b64decode(signature, validate=True), content, padding.PKCS1v15(), hashes.SHA256())
        except (InvalidSignature, ValueError, TypeError, AttributeError):
            raise PaymentError("支付宝响应验签失败，未发放游戏权限") from None

    def verify_notification(self, params: dict):
        if params.get("sign_type") != "RSA2" or params.get("app_id") != self.config.app_id:
            raise PaymentError("通知应用或签名算法不匹配")
        if params.get("seller_id") != self.config.seller_id:
            raise PaymentError("通知收款账户不匹配")
        self.verify(canonical(params, notify=True), params.get("sign", ""))

    def decode_response(self, text: str, method: str) -> dict:
        """Verify the exact JSON bytes signed by Alipay, never a reserialized object."""
        key = method.replace(".", "_") + "_response"
        def unique(pairs):
            result = dict(pairs)
            if len(result) != len(pairs):
                raise ValueError("duplicate JSON keys")
            return result
        decoder = json.JSONDecoder(object_pairs_hook=unique)
        try:
            if not isinstance(decoder.decode(text), dict): raise ValueError
            # Parse top-level members while retaining the business object's exact source slice.
            index = text.index("{") + 1
            values = {}
            raw = None
            while True:
                while text[index].isspace(): index += 1
                if text[index] == "}": break
                name, index = decoder.raw_decode(text, index)
                while text[index].isspace(): index += 1
                if text[index] != ":" or name in values: raise ValueError
                index += 1
                while text[index].isspace(): index += 1
                start = index
                value, index = decoder.raw_decode(text, index)
                values[name] = value
                if name == key: raw = text[start:index]
                while text[index].isspace(): index += 1
                if text[index] == "}": break
                if text[index] != ",": raise ValueError
                index += 1
            if raw is None or not isinstance(values[key], dict): raise ValueError
            self.verify(raw.encode("utf-8"), values.get("sign", ""))
            result = values[key]
            if result.get("code") != "10000":
                if result.get("sub_code") == "ACQ.TRADE_NOT_EXIST":
                    return {"trade_status": "NOT_CREATED"}
                raise PaymentError("支付宝查询暂未成功，请稍后再查；当前不会重复扣款或发放权限")
            return result
        except (ValueError, KeyError, IndexError, TypeError) as error:
            if isinstance(error, PaymentError): raise
            raise PaymentError("支付宝查询返回格式无效") from None

    async def query(self, order: dict) -> dict:
        params = self.params("alipay.trade.query", {"out_trade_no": order["id"]})
        try:
            async with httpx.AsyncClient(timeout=15, follow_redirects=False) as client:
                response = await client.post(GATEWAYS[self.config.mode], data=params)
                response.raise_for_status()
            return self.decode_response(response.text, "alipay.trade.query")
        except httpx.HTTPError:
            raise PaymentError("支付结果暂时无法查询，请稍后刷新；请勿重复付款") from None
