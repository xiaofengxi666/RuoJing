"""Alipay checkout for packs of cloud model points."""

import asyncio
import html
import logging
import os
import secrets
import sqlite3
import time
from urllib.parse import parse_qsl

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse
from pydantic import TypeAdapter
from starlette.concurrency import run_in_threadpool

from ..payments.alipay import ORDER_TTL, Alipay, PayConfig, PaymentError, yuan
from ..payments.orders import OrderLedger
from . import PointPackage, RechargeInput, RechargeOrder

NOTIFY_PATH = "/recharge/notify"
RETURN_PATH = "/recharge/return"
RETURN_COOKIE = "ruojing_recharge"
RECHECK_SECONDS = 60
log = logging.getLogger(__name__)

# Order state and wallet entries commit together in OrderLedger.apply's transaction.
SCHEMA = """
CREATE TABLE IF NOT EXISTS recharges (
    order_id TEXT PRIMARY KEY REFERENCES orders(id), account INTEGER NOT NULL REFERENCES accounts(id),
    package TEXT NOT NULL, points INTEGER NOT NULL CHECK(points > 0), checkout_key TEXT UNIQUE NOT NULL,
    merchant TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS recharge_account ON recharges(account, merchant, package);
CREATE INDEX IF NOT EXISTS recharge_pending_query ON orders(last_query, created) WHERE status='pending';
CREATE TRIGGER IF NOT EXISTS recharge_credit AFTER UPDATE OF status ON orders
WHEN OLD.status='pending' AND NEW.status='paid' AND EXISTS(SELECT 1 FROM recharges WHERE order_id=NEW.id)
BEGIN
    INSERT INTO credits(reference, account, points, at)
        SELECT 'alipay-' || NEW.id, account, points, CAST(NEW.updated AS INTEGER) FROM recharges WHERE order_id=NEW.id;
    UPDATE accounts SET available=available+(SELECT points FROM recharges WHERE order_id=NEW.id)
        WHERE id=(SELECT account FROM recharges WHERE order_id=NEW.id);
END;
CREATE TRIGGER IF NOT EXISTS recharge_revocation AFTER UPDATE OF status ON orders
WHEN OLD.status='paid' AND NEW.status='closed' AND EXISTS(SELECT 1 FROM recharges WHERE order_id=NEW.id)
BEGIN
    INSERT INTO credits(reference, account, points, at)
        SELECT 'alipay-refund-' || NEW.id, account, -points, CAST(NEW.updated AS INTEGER) FROM recharges WHERE order_id=NEW.id;
    UPDATE accounts SET available=available-(SELECT points FROM recharges WHERE order_id=NEW.id)
        WHERE id=(SELECT account FROM recharges WHERE order_id=NEW.id);
END;
"""
ROWS = ("SELECT orders.*, recharges.account, recharges.package, recharges.points, recharges.checkout_key "
        "FROM orders JOIN recharges ON recharges.order_id=orders.id WHERE recharges.merchant=? ")


class Recharges:
    def __init__(self, path, provider: Alipay, packages: list[PointPackage]):
        provider.require_ready()
        self.provider = provider
        self.packages = {pack.id: pack for pack in packages}
        if not 1 <= len(packages) <= 12 or len(self.packages) != len(packages):
            raise ValueError("积分包须为 1–12 个不同编号的商品")
        cfg = provider.config
        self.merchant = f"{cfg.mode}:{cfg.app_id}:{cfg.seller_id}"
        self.orders = OrderLedger(path, SCHEMA)

    def public(self, order) -> RechargeOrder:
        checkout = (self.provider.config.public_url + "/recharge/checkout/" + order["checkout_key"]
                    if order["status"] == "pending" and not self.orders.expired(order) else None)
        return RechargeOrder(id=order["id"], package=order["package"], points=order["points"],
                             price_cents=order["price_cents"], status=order["status"], checkout_url=checkout)

    def list(self, account):
        with self.orders.connect() as db:
            rows = db.execute(ROWS + "AND account=? ORDER BY created DESC LIMIT 12", (self.merchant, account)).fetchall()
        return [self.public(row) for row in rows]

    def get(self, column, value, account=None):
        condition = {"id": "orders.id", "checkout": "recharges.checkout_key"}[column]
        with self.orders.connect() as db:
            row = db.execute(ROWS + f"AND {condition}=? AND (? IS NULL OR account=?)",
                             (self.merchant, value, account, account)).fetchone()
        if not row:
            raise HTTPException(404, "充值订单不存在")
        return dict(row)

    def checkout(self, account, package):
        with self.orders.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            prior = db.execute(ROWS + "AND account=? AND package=? AND status='pending' ORDER BY created DESC LIMIT 1",
                               (self.merchant, account, package)).fetchone()
            if prior:
                return self.public(prior)
            if package not in self.packages:
                raise HTTPException(404, "积分包已下架，请刷新后重试")
            pack = self.packages[package]
            order = self.orders._insert_order(db, str(account), f"若境云模型 {pack.points} 积分", pack.price_cents)
            key = secrets.token_urlsafe(24)
            db.execute("INSERT INTO recharges VALUES(?,?,?,?,?,?)", (order["id"], account, pack.id, pack.points, key, self.merchant))
            return self.public(dict(order, package=pack.id, points=pack.points, checkout_key=key))

    def pending_for_query(self):
        cutoff = time.time() - RECHECK_SECONDS
        with self.orders.connect() as db:
            return db.execute(ROWS + "AND status='pending' AND created<=? AND last_query<=? "
                              "ORDER BY last_query, created LIMIT 20", (self.merchant, cutoff, cutoff)).fetchall()

    async def reconcile_pending(self):
        while True:
            try:
                for order in await run_in_threadpool(self.pending_for_query):
                    try:
                        await self.refresh(order, min_interval=RECHECK_SECONDS)
                    except PaymentError as error:
                        log.warning("Alipay query pending for recharge %s: %s", order["id"], error)
            except sqlite3.Error:
                log.exception("Could not read or settle pending recharges")
            await asyncio.sleep(RECHECK_SECONDS)

    async def refresh(self, order, *, min_interval=5):
        cfg = self.provider.config
        if order["status"] != "closed" and await run_in_threadpool(self.orders.claim_query, order["id"], min_interval):
            expired_before_query = self.orders.expired(order)
            result = await self.provider.query(order)
            if result.get("trade_status") == "NOT_CREATED":
                if expired_before_query:
                    await run_in_threadpool(self.orders.apply, {"out_trade_no": order["id"], "trade_status": "NOT_CREATED"})
            else:
                if result.get("out_trade_no") != order["id"] or any(
                        key in result and result[key] != expected for key, expected in (
                            ("app_id", cfg.app_id), ("seller_id", cfg.seller_id))):
                    raise PaymentError("查单返回的订单、应用或收款账户不匹配")
                if result.get("total_amount") is None:
                    raise PaymentError("查单结果缺少订单金额")
                await run_in_threadpool(self.orders.apply, result)
                if result["trade_status"] == "WAIT_BUYER_PAY" and expired_before_query:
                    closed = await self.provider.close(order)
                    if closed.get("out_trade_no") != order["id"]:
                        raise PaymentError("关闭返回的订单不匹配")
                    await run_in_threadpool(self.orders.apply, {**closed, "trade_status": "TRADE_CLOSED"})
        return self.public(await run_in_threadpool(self.get, "id", order["id"]))


def _page(title, content, *, policy="default-src 'none'; style-src 'unsafe-inline'"):
    return HTMLResponse(f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{title}</title>
<style>body{{font:16px system-ui,sans-serif;margin:0;background:#f5f7fa;color:#142134}}main{{max-width:32rem;
margin:12vh auto;padding:1.6rem 1.8rem;background:white;border:1px solid #d8e0e9;border-radius:12px}}p{{line-height:1.6}}
button{{padding:.6rem 1rem;border-radius:6px;background:#1677ff;color:white;border:0;font:inherit}}</style>
<main><h1>{title}</h1>{content}</main></html>""", headers={"Content-Security-Policy": policy + "; frame-ancestors 'none'",
    "Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


def add_routes(app, recharges: Recharges, authenticate):
    provider = recharges.provider
    cfg = provider.config

    @app.post("/v1/recharges", response_model=RechargeOrder)
    async def checkout(body: RechargeInput, request: Request):
        return await run_in_threadpool(recharges.checkout, await authenticate(request), body.package)

    @app.post("/v1/recharges/{order_id}/refresh", response_model=RechargeOrder)
    async def refresh(order_id: str, request: Request):
        order = await run_in_threadpool(recharges.get, "id", order_id, await authenticate(request))
        try:
            return await recharges.refresh(order)
        except PaymentError:
            raise HTTPException(502, "暂时无法查询支付宝充值状态") from None

    @app.get("/recharge/checkout/{key}", response_class=HTMLResponse)
    async def checkout_page(key: str):
        order = await run_in_threadpool(recharges.get, "checkout", key)
        if order["status"] != "pending" or recharges.orders.expired(order):
            return _page("若境积分充值", "<p>请回到若境刷新订单状态。</p>")
        return_path = RETURN_PATH + "/" + order["id"]
        form = provider.page_form(order, notify_path=NOTIFY_PATH, return_url=cfg.public_url + return_path)
        action = html.escape(form["action"], quote=True)
        biz = html.escape(form["biz_content"], quote=True)
        # The signed gateway request redirects across Alipay hosts before reaching the cashier.
        cashier = "https://*.alipaydev.com" if cfg.mode == "sandbox" else "https://*.alipay.com"
        nonce = secrets.token_hex(16)
        mode = "沙箱" if cfg.mode == "sandbox" else ""
        response = _page(f"若境积分充值{mode}", f"""<p>{order['points']} 积分 · ¥{yuan(order['price_cents'])}</p>
<form method="post" action="{action}"><input type="hidden" name="biz_content" value="{biz}">
<button type="submit">前往支付宝</button></form><script nonce="{nonce}">document.forms[0].submit()</script>""",
                     policy=f"default-src 'none'; style-src 'unsafe-inline'; script-src 'nonce-{nonce}'; form-action {cashier}")
        # A separate cookie path for each checkout also works with multiple cashier tabs.
        response.set_cookie(RETURN_COOKIE, key, path=return_path, max_age=int(ORDER_TTL.total_seconds()) + 1800,
                            httponly=True, secure=cfg.public_url.startswith("https://"), samesite="lax")
        return response

    @app.get(RETURN_PATH, response_class=HTMLResponse)
    @app.get(RETURN_PATH + "/{order_id}", response_class=HTMLResponse)
    async def return_page(request: Request):
        neutral = "<p>请回到若境刷新订单。积分到账后可在余额和积分明细中查看。</p>"
        key = request.cookies.get(RETURN_COOKIE)
        order_id = request.path_params.get("order_id")
        if not key or not order_id:
            return _page("若境积分充值", neutral)
        try:
            order = await run_in_threadpool(recharges.get, "checkout", key)
        except HTTPException:
            return _page("若境积分充值", neutral)
        if order["id"] != order_id:
            return _page("若境积分充值", neutral)
        receipt = recharges.public(order)
        if receipt.status == "pending":
            try:
                receipt = await recharges.refresh(order)
            except PaymentError:
                pass  # The durable order remains available for the next server-side check.
        message = {"paid": f"已到账 {receipt.points} 积分", "closed": "充值订单已关闭",
                   "pending": "付款结果待确认"}[receipt.status]
        return _page(message, f"<p>订单金额 ¥{yuan(receipt.price_cents)}</p>"
                     "<p>请回到若境，点「刷新余额」查看积分明细。</p>")

    @app.post(NOTIFY_PATH, response_class=PlainTextResponse)
    async def notify(request: Request):
        try:
            raw = bytearray()
            async for part in request.stream():
                if len(raw) + len(part) > 32768:
                    raise ValueError
                raw.extend(part)
            pairs = parse_qsl(raw.decode(), keep_blank_values=True, max_num_fields=100, errors="strict")
            params = dict(pairs)
            if len(params) != len(pairs):
                raise ValueError
            provider.verify_notification(params)
            await run_in_threadpool(recharges.get, "id", params.get("out_trade_no", ""))
            await run_in_threadpool(recharges.orders.apply, params, notification=True)
        except (ValueError, HTTPException):
            return PlainTextResponse("fail", status_code=400)
        return PlainTextResponse("success")


def from_env(path):
    config = os.environ.get("RUOJING_CLOUD_POINT_PACKAGES", "").strip()
    if not config:
        return None
    packages = TypeAdapter(list[PointPackage]).validate_json(config)
    return Recharges(path, Alipay(PayConfig.from_env()), packages)
