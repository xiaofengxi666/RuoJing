"""Vibe Pay basic web payments (AI 网页应用收款) without the official SDK.

Protocol: https://aipay.alipay.com/docs/vibe-pay/ai-web-app-payment-qianyi/
ai-web-app-payment-integration-guide.html

Covers alipay.trade.page.pay, trade.query, trade.refund, trade.fastpay.refund.query,
alipay.trade.close and notification verification. Signing and verification are identical
in sandbox and production; this module has no demo or bypass path.
"""
import base64
import html
import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlencode, urlsplit

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SANDBOX_CONFIG = PROJECT_ROOT / ".alipay-sandbox.json"

GATEWAYS = {
    "sandbox": "https://openapi-sandbox.dl.alipaydev.com/gateway.do",
    "production": "https://openapi.alipay.com/gateway.do",
}
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
BEIJING = timezone(timedelta(hours=8))
# 订单绝对超时时间 time_expire 的允许范围是 1m~15d。
ORDER_TTL = timedelta(minutes=30)


class PaymentError(ValueError):
    def __init__(self, message: str, code: str = ""):
        super().__init__(message)
        self.code = code


def cents(value) -> int:
    try:
        amount = Decimal(str(value))
        if not amount.is_finite() or amount < 0 or amount * 100 != (amount * 100).to_integral_value():
            raise ValueError
        return int(amount * 100)
    except (InvalidOperation, ValueError, TypeError):
        raise PaymentError("支付金额格式无效") from None


def yuan(value: int) -> str:
    return f"{value // 100}.{value % 100:02}"


def pem(text: str, label: str) -> str:
    """Accept PEM, or the bare base64 DER written by the Alipay key tool and sandbox config."""
    if "-----BEGIN" in text:
        return text
    body = "".join(text.split())
    if not re.fullmatch(r"[A-Za-z0-9+/=]+", body):
        raise ValueError("not base64")
    return "\n".join([f"-----BEGIN {label}-----", *(body[i:i + 64] for i in range(0, len(body), 64)),
                      f"-----END {label}-----", ""])


def canonical(params: dict, *, notify: bool = False) -> bytes:
    excluded = {"sign", "sign_type"} if notify else {"sign"}
    return "&".join(f"{key}={params[key]}" for key in sorted(params)
                    if key not in excluded and params[key] not in (None, "")).encode("utf-8")


@dataclass
class PayConfig:
    mode: str = "sandbox"
    app_id: str = ""
    seller_id: str = ""
    seller_email: str = ""
    private_key: str = ""
    alipay_public_key: str = ""
    public_url: str = ""
    notify_url: str = ""

    @classmethod
    def from_sandbox_file(cls, filename, public_url: str = "", notify_url: str = ""):
        """Load the .alipay-sandbox.json written by the official Alipay AI Pay CLI."""
        try:
            path = Path(filename)
            if path.is_symlink() or not path.is_file():
                raise OSError("invalid sandbox config path")
            data = json.loads(path.read_text("utf-8"))
            app, accounts = data["appIds"][0], data["sandboxAccounts"]
            def need(value):
                if not isinstance(value, str) or not value.strip():
                    raise KeyError("empty")
                return value
            # Python convention prefers PKCS#1 (appPrivatePkcsKey); fall back to PKCS#8 (appPrivateKey) when absent.
            raw_private_key = app.get("appPrivatePkcsKey") or app.get("appPrivateKey")
            return cls(mode="sandbox", app_id=need(app["appId"]), seller_id=need(accounts["partner"]["userId"]),
                       private_key=need(raw_private_key), alipay_public_key=need(app["alipayPublicKey"]),
                       public_url=public_url.rstrip("/"), notify_url=notify_url.strip())
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            raise PaymentError("沙箱配置文件无效，请用支付宝 AI 付 CLI 重新生成 .alipay-sandbox.json") from None

    @classmethod
    def from_env(cls, *, mode=None, public_url=None, notify_url=None):
        mode = os.getenv("RUOJING_PAY_MODE", "sandbox") if mode is None else mode
        public_url = (os.getenv("RUOJING_PUBLIC_URL", "") if public_url is None else public_url).rstrip("/")
        notify_url = (os.getenv("ALIPAY_NOTIFY_URL", "") if notify_url is None else notify_url).strip()
        if mode == "demo":
            # Demo must work even if an old .env still refers to unavailable merchant key files.
            return cls(mode="demo")
        sandbox_file = os.getenv("RUOJING_SANDBOX_CONFIG", "").strip()
        if sandbox_file:
            if mode != "sandbox":
                raise PaymentError("沙箱配置文件只能用于 sandbox 模式，正式环境请改用 ALIPAY_* 凭证")
            return cls.from_sandbox_file(sandbox_file, public_url, notify_url)
        if mode == "sandbox" and not os.getenv("ALIPAY_APP_ID", "").strip() and DEFAULT_SANDBOX_CONFIG.is_file():
            return cls.from_sandbox_file(DEFAULT_SANDBOX_CONFIG, public_url, notify_url)
        def key(name):
            filename = os.getenv(name + "_FILE", "")
            return Path(filename).read_text("utf-8") if filename else os.getenv(name, "").replace("\\n", "\n")
        return cls(mode=mode, app_id=os.getenv("ALIPAY_APP_ID", ""), seller_id=os.getenv("ALIPAY_SELLER_ID", ""),
                   seller_email=os.getenv("ALIPAY_SELLER_EMAIL", ""), private_key=key("ALIPAY_PRIVATE_KEY"),
                   alipay_public_key=key("ALIPAY_PUBLIC_KEY"), public_url=public_url, notify_url=notify_url)


def _load_rsa_private_key(raw_key: str):
    if "-----BEGIN" in raw_key:
        return serialization.load_pem_private_key(raw_key.encode("utf-8"), password=None)
    # Try PKCS#1 (Python standard appPrivatePkcsKey) first, then PKCS#8 (appPrivateKey).
    for label in ("RSA PRIVATE KEY", "PRIVATE KEY"):
        try:
            return serialization.load_pem_private_key(pem(raw_key, label).encode("utf-8"), password=None)
        except ValueError:
            continue
    raise ValueError("invalid RSA private key")


class Alipay:
    def __init__(self, config: PayConfig):
        self.config = config
        self.private_key = self.public_key = None
        self.issue = ""
        try:
            if config.mode not in GATEWAYS:
                raise PaymentError("收款环境必须是 sandbox 或 production")
            url = urlsplit(config.public_url)
            # 沙箱允许本机回环地址走 HTTP，便于在没有公网域名时用回跳 + 查单联调。
            local = config.mode == "sandbox" and url.hostname in LOOPBACK_HOSTS
            if (url.scheme != "https" and not (local and url.scheme == "http")) or not url.netloc \
                    or url.path not in ("", "/") or url.query or url.fragment or url.username:
                raise PaymentError("请配置独立商店的 HTTPS 根域名 RUOJING_PUBLIC_URL")
            if config.notify_url:
                nurl = urlsplit(config.notify_url)
                if nurl.scheme not in ("http", "https") or not nurl.netloc or any(c.isspace() or c in "<>" for c in config.notify_url):
                    raise PaymentError("ALIPAY_NOTIFY_URL 必须是合法的 HTTP/HTTPS 地址")
            if not config.app_id.isdigit() or not config.seller_id.isdigit():
                raise PaymentError("请配置 ALIPAY_APP_ID 和收款账户 ALIPAY_SELLER_ID")
            self.private_key = _load_rsa_private_key(config.private_key)
            self.public_key = serialization.load_pem_public_key(pem(config.alipay_public_key, "PUBLIC KEY").encode())
            if not isinstance(self.private_key, rsa.RSAPrivateKey) or not isinstance(self.public_key, rsa.RSAPublicKey):
                raise ValueError
            if self.private_key.key_size < 2048 or self.public_key.key_size < 2048:
                raise ValueError
        except PaymentError as error:
            self.issue = str(error)
        except (ValueError, TypeError):
            self.issue = "请配置 RSA 应用私钥和支付宝公钥（PEM 或密钥工具导出的 base64，至少 2048 位）"

    @property
    def ready(self):
        return bool(self.private_key and self.public_key and not self.issue)

    def require_ready(self):
        if not self.ready:
            raise PaymentError(self.issue or "收款服务尚未配置")

    def params(self, method: str, biz: dict, **extra) -> dict:
        self.require_ready()
        params = dict(app_id=self.config.app_id, method=method, format="JSON", charset="utf-8", sign_type="RSA2",
                      timestamp=datetime.now(BEIJING).strftime("%Y-%m-%d %H:%M:%S"),
                      version="1.0", biz_content=json.dumps(biz, ensure_ascii=False, separators=(",", ":")), **extra)
        params["sign"] = base64.b64encode(self.private_key.sign(canonical(params), padding.PKCS1v15(), hashes.SHA256())).decode()
        return params

    def _resolve_notify_url(self, path: str) -> str:
        if self.config.notify_url:
            return self.config.notify_url
        url = urlsplit(self.config.public_url)
        if url.hostname in LOOPBACK_HOSTS:
            # Local loopback addresses are unreachable from Alipay servers; omit notify_url and rely on active query.
            return ""
        return self.config.public_url + path

    def page_pay_params(self, order: dict, *, return_url=None, notify_path="/api/pay/notify") -> dict:
        subject = "".join(c for c in order["title"] if c not in "/,=&\r\n")[:100] or "游戏完整版本"
        # 只传 Vibe Pay 接口文档列出的业务参数；超时以订单创建时间计算，与本地待支付期限一致。
        expire = datetime.fromtimestamp(order["created"], BEIJING) + ORDER_TTL
        extra = {"return_url": return_url or self.config.public_url + "/?payment_return=1"}
        notify_url = self._resolve_notify_url(notify_path)
        if notify_url:
            extra["notify_url"] = notify_url
        return self.params("alipay.trade.page.pay", {
            "out_trade_no": order["id"], "total_amount": yuan(order["price_cents"]), "subject": subject,
            "product_code": "FAST_INSTANT_TRADE_PAY", "time_expire": expire.strftime("%Y-%m-%d %H:%M:%S"),
        }, **extra)

    def checkout_url(self, order: dict) -> str:
        params = self.page_pay_params(order)
        return GATEWAYS[self.config.mode] + "?" + urlencode(params)

    def page_form(self, order: dict, **urls) -> dict:
        params = self.page_pay_params(order, **urls)
        biz_content = params.pop("biz_content")
        return dict(action=GATEWAYS[self.config.mode] + "?" + urlencode(params), biz_content=biz_content)

    def page_execute(self, order: dict) -> str:
        """Build an auto-submitting POST HTML form for alipay.trade.page.pay."""
        form = self.page_form(order)
        action = html.escape(form["action"], quote=True)
        biz_value = html.escape(form["biz_content"], quote=True)
        return (
            f'<form name="punchout_form" method="post" action="{action}">'
            f'<input type="hidden" name="biz_content" value="{biz_value}">'
            f'<input type="submit" value="立即支付" style="display:none">'
            f'</form>'
            f'<script>document.forms[0].submit();</script>'
        )

    checkout_form = page_execute

    def verify(self, content: bytes, signature: str):
        self.require_ready()
        try:
            self.public_key.verify(base64.b64decode(signature, validate=True), content, padding.PKCS1v15(), hashes.SHA256())
        except (InvalidSignature, ValueError, TypeError, AttributeError):
            raise PaymentError("支付宝响应验签失败，未发放游戏权限") from None

    def verify_notification(self, params: dict):
        if params.get("sign_type") != "RSA2" or params.get("app_id") != self.config.app_id:
            raise PaymentError("通知应用或签名算法不匹配")
        seller = params.get("seller_id") == self.config.seller_id if params.get("seller_id") else (
            bool(self.config.seller_email) and params.get("seller_email") == self.config.seller_email)
        if not seller:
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
                if method in ("alipay.trade.query", "alipay.trade.close") and result.get("sub_code") == "ACQ.TRADE_NOT_EXIST":
                    return {"trade_status": "NOT_CREATED"}
                raise PaymentError("支付宝暂未确认本次操作，请稍后查询；当前不会重复扣款、退款或发放权限",
                                   code=str(result.get("sub_code") or ""))
            return result
        except (ValueError, KeyError, IndexError, TypeError) as error:
            if isinstance(error, PaymentError): raise
            raise PaymentError("支付宝响应格式无效") from None

    async def call(self, method: str, biz: dict, message: str) -> dict:
        params = self.params(method, biz)
        try:
            async with httpx.AsyncClient(timeout=15, follow_redirects=False) as client:
                response = await client.post(GATEWAYS[self.config.mode] + "?charset=utf-8", data=params)
                response.raise_for_status()
        except httpx.HTTPError:
            raise PaymentError(message) from None
        return self.decode_response(response.text, method)

    async def query(self, order: dict) -> dict:
        return await self.call("alipay.trade.query", {"out_trade_no": order["id"]},
                               "支付结果暂时无法查询，请稍后刷新；请勿重复付款")

    async def close(self, order: dict) -> dict:
        """Close an unpaid trade. A trade Alipay never created is already closed."""
        result = await self.call("alipay.trade.close", {"out_trade_no": order["id"]}, "订单暂时无法关闭，请稍后重试")
        if "out_trade_no" in result and result["out_trade_no"] != order["id"]:
            raise PaymentError("支付宝返回的关单订单不匹配")
        return dict(result, out_trade_no=order["id"], trade_status="TRADE_CLOSED")

    async def refund(self, order: dict, request: str, amount: int) -> dict:
        return await self.call("alipay.trade.refund", {
            "out_trade_no": order["id"], "refund_amount": yuan(amount), "out_request_no": request, "refund_reason": "创作者退款",
        }, "退款请求结果未知，请稍后用同一退款单号查询或重试；请勿发起新的退款")

    async def refund_query(self, order: dict, request: str) -> dict:
        return await self.call("alipay.trade.fastpay.refund.query", {"out_trade_no": order["id"], "out_request_no": request},
                               "退款结果暂时无法查询，请稍后用同一退款单号重试")
