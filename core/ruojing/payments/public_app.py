"""Standalone storefront. This module never imports the creator core or its settings."""
import ipaddress
import os
import time
from collections import defaultdict, deque
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .alipay import Alipay, PayConfig, PaymentError
from .orders import Orders, public_order


class ProductFields(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=80)
    description: str = Field('', max_length=4000)
    price_cents: int = Field(ge=1, le=1000000, strict=True)
    support: str = Field(min_length=1, max_length=200)


class Product(ProductFields):
    id: str = Field(pattern=r'^[a-zA-Z0-9_-]{1,80}$')


class Restore(BaseModel):
    model_config = ConfigDict(extra='forbid')
    code: str = Field(min_length=20, max_length=100)


def game_file(root: Path, path: str) -> Path:
    # Check every component before resolving, including Windows junctions / drive paths.
    if any(p.is_symlink() or getattr(p, 'is_junction', lambda: False)() for p in (root, root.parent)):
        raise HTTPException(404, '文件不存在')
    parts = path.replace('\\', '/').split('/')
    if any(not p or p in {'.', '..'} or p.startswith('.') or ':' in p for p in parts):
        raise HTTPException(404, '文件不存在')
    target = root
    for part in parts:
        target = target / part
        if target.is_symlink() or getattr(target, 'is_junction', lambda: False)():
            raise HTTPException(404, '文件不存在')
    if not target.is_file() or not target.resolve().is_relative_to(root.resolve()):
        raise HTTPException(404, '文件不存在')
    return target


def create_storefront(root: Path, config: PayConfig | None = None):
    root = root.resolve()
    config = config or PayConfig.from_env()
    product = Product.model_validate_json((root / 'product.json').read_text('utf-8')).model_dump()
    provider = Alipay(config)
    orders = Orders(Path(os.getenv('RUOJING_ORDERS_DIR', str(root / 'data'))), product, config)
    app = FastAPI(title='若境游戏商店', docs_url=None, redoc_url=None, openapi_url=None)
    app.state.orders, app.state.provider = orders, provider
    hosts = ['localhost', '127.0.0.1', '[::1]'] if config.mode == 'demo' else (
        [urlsplit(config.public_url).hostname] if config.public_url else ['localhost', '127.0.0.1'])
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[h for h in hosts if h])
    limits = defaultdict(deque)

    def rate(request, action, count):
        key = (request.client.host if request.client else 'unknown', action)
        now = time.monotonic()
        # Bound both request history and key count without trusting forwarded IP headers.
        if key not in limits and len(limits) >= 10000:
            for stale in [k for k, q in limits.items() if not q or q[-1] < now - 60]:
                del limits[stale]
            if len(limits) >= 10000:
                raise HTTPException(429, '请求较多，请稍后重试')
        queue = limits[key]
        while queue and queue[0] < now - 60:
            queue.popleft()
        if len(queue) >= count:
            raise HTTPException(429, '操作过于频繁，请一分钟后重试')
        queue.append(now)

    def buyer(request):
        return orders.buyer(request.cookies.get('ruojing_buyer', ''))

    def cookie(response, token):
        response.set_cookie('ruojing_buyer', token, httponly=True, secure=config.mode != 'demo',
                            samesite='lax', max_age=31536000, path='/')

    def require_buyer(request):
        result = buyer(request)
        if not result:
            raise HTTPException(401, '请刷新商店以建立购买会话，或使用恢复码找回购买')
        return result

    @app.middleware('http')
    async def protect(request, call_next):
        if request.method not in {'GET', 'HEAD'} and request.url.path != '/api/pay/notify':
            origin = request.headers.get('origin')
            expected = config.public_url or str(request.base_url).rstrip('/')
            if request.headers.get('x-ruojing-store') != '1' or (origin and origin != expected):
                return JSONResponse({'detail': '请从商店页面发起操作'}, status_code=403)
        # Bound streaming bodies too; Content-Length alone is insufficient.
        if request.method == 'POST':
            body = bytearray()
            async for chunk in request.stream():
                body.extend(chunk)
                if len(body) > 32768:
                    return JSONResponse({'detail': '请求内容过大'}, status_code=413)
            request._body = bytes(body)
        response = await call_next(request)
        response.headers['Cache-Control'] = 'no-store, private'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['X-Frame-Options'] = 'SAMEORIGIN'
        return response

    @app.exception_handler(PaymentError)
    async def payment_error(_, error):
        return JSONResponse({'detail': str(error)}, status_code=400)

    @app.get('/')
    def home():
        return FileResponse(Path(__file__).with_name('storefront.html'), media_type='text/html')

    @app.get('/api/store')
    def state(request: Request):
        who = buyer(request)
        token = None
        if who is None:
            rate(request, 'session', 30)
            who, token = orders.session()
        response = JSONResponse(dict(product=product, mode=config.mode, ready=provider.ready,
                                     issue=provider.issue, trial=(root / 'game/trial/index.html').is_file(),
                                     entitled=orders.entitled(who), order=public_order(orders.latest(who))))
        if token:
            cookie(response, token)
        return response

    @app.post('/api/checkout')
    def checkout(request: Request):
        rate(request, 'checkout', 20)
        who = require_buyer(request)
        provider.require_ready()
        order, created = orders.checkout(who)
        code = orders.recovery(who) if created else None
        url = provider.checkout_url(order) if order['status'] != 'paid' and config.mode != 'demo' else None
        return dict(order=public_order(order), recovery_code=code, checkout_url=url, mode=config.mode)

    @app.post('/api/recovery')
    def recovery(request: Request):
        rate(request, 'recovery', 10)
        who = require_buyer(request)
        if not orders.latest(who):
            raise HTTPException(400, '请先创建购买订单')
        return {'recovery_code': orders.recovery(who)}

    @app.post('/api/restore')
    def restore(request: Request, body: Restore):
        rate(request, 'restore', 10)
        _, token = orders.restore(body.code.strip())
        response = JSONResponse({'ok': True})
        cookie(response, token)
        return response

    @app.post('/api/orders/{oid}/refresh')
    async def refresh(oid: str, request: Request):
        rate(request, 'refresh', 30)
        order = orders.get(oid, require_buyer(request))
        if config.mode != 'demo' and order['status'] != 'closed' and orders.claim_query(oid):
            result = await provider.query(order)
            if result.get('trade_status') != 'NOT_CREATED':
                if result.get('out_trade_no') != order['id']:
                    raise PaymentError('查单返回的订单不匹配')
                for field, expected in (('app_id', config.app_id), ('seller_id', config.seller_id)):
                    if field in result and result[field] != expected:
                        raise PaymentError('查单返回的收款账户或应用不匹配')
                orders.apply(result)
        return {'order': public_order(orders.get(oid))}

    @app.post('/api/orders/{oid}/demo-complete')
    def demo_complete(oid: str, request: Request):
        if config.mode != 'demo' or not request.client or not ipaddress.ip_address(request.client.host).is_loopback:
            raise HTTPException(404, '接口不存在')
        order = orders.get(oid, require_buyer(request))
        orders.apply(dict(out_trade_no=oid, trade_status='TRADE_SUCCESS', trade_no='DEMO' + oid,
                          total_amount=f"{order['price_cents'] // 100}.{order['price_cents'] % 100:02}"))
        return {'order': public_order(orders.get(oid))}

    @app.post('/api/pay/notify')
    async def notify(request: Request):
        if config.mode == 'demo':
            return PlainTextResponse('failure', status_code=400)
        try:
            pairs = parse_qsl((await request.body()).decode('utf-8'), keep_blank_values=True, max_num_fields=150)
            params = dict(pairs)
            if len(params) != len(pairs):
                raise PaymentError('重复的通知字段')
            provider.verify_notification(params)
            orders.apply(params)
        except (PaymentError, UnicodeError, ValueError):
            return PlainTextResponse('failure', status_code=400)
        return PlainTextResponse('success')

    @app.get('/game/{path:path}')
    def full_game(path: str, request: Request):
        if not orders.entitled(require_buyer(request)):
            raise HTTPException(403, '购买后即可解锁完整游戏')
        return FileResponse(game_file(root / 'game/full', path or 'index.html'))

    @app.get('/trial/{path:path}')
    def trial(path: str):
        return FileResponse(game_file(root / 'game/trial', path or 'index.html'))

    return app


def from_env():
    return create_storefront(Path(os.getenv('RUOJING_STORE_ROOT', '.')))
