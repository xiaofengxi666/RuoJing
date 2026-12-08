"""Creator sales management and authenticated delivery on the public player site."""
import hashlib
import re
import tempfile
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import parse_qsl

from fastapi import APIRouter, HTTPException, Path as PathParam, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field

from .community_api import _path, _post, _post_id, _read, _release_record, player_data_lock
from .payments.alipay import PaymentError
from .payments.community import DOWNLOAD_SECONDS, MAX_BUNDLE_BYTES, MAX_PRICE_CENTS, NOTIFY_PATH, buyer_key, validate_bundle
from .payments.operations import refund, refund_query
from .player_api import authenticated, database, session_player


router = APIRouter(prefix='/api/community/posts/{post_id}/sale', tags=['community-sales'])
public_router = APIRouter(tags=['community-sales-public'])
PLAYER = '/community/play/{post_id}/player/shop'
ORDER = PLAYER + '/orders/{oid}'
OrderId = Annotated[str, PathParam(pattern=r'^RJ[0-9a-f]{30}$')]
ProductId = Annotated[str, Field(pattern=r'^sku_[0-9a-f]{24}$')]
DOWNLOAD_COOKIE = 'ruojing_download'


class ProductSelection(BaseModel):
    model_config = ConfigDict(extra='forbid')
    product_id: ProductId


class Checkout(ProductSelection):
    expected_price_cents: int = Field(strict=True, ge=1, le=MAX_PRICE_CENTS)


class SaleStatus(ProductSelection):
    active: bool = Field(strict=True)


class OrderAction(BaseModel):
    model_config = ConfigDict(extra='forbid')
    action: Literal['query', 'close', 'refund', 'refund-query']


def _payments(request):
    return request.app.state.services.community_payments


def _post_at(request, post_id):
    return _post(_read(_path(request)), _post_id(post_id))


def _ready(payments):
    if not payments.ready:
        raise HTTPException(503, payments.issue)


def _trial_at(request, post_id, release_id):
    post = _post_at(request, post_id)
    release = _release_record(post, release_id)
    if release['scope'] != 'trial':
        raise HTTPException(409, '请选择已发布的免费试玩版本')
    return post, release


@router.get('')
def sale_status(post_id: str, request: Request, offset: int = Query(default=0, ge=0)):
    _post_at(request, post_id)
    payments = _payments(request)
    return _sale_view(payments, post_id, offset)


def _sale_view(payments, post_id, offset=0):
    rows = payments.orders.sales(post_id, offset)
    return dict(ready=payments.ready, issue=payments.issue, mode=payments.mode,
                product=payments.orders.product(post_id), orders=[payments.order_view(row) for row in rows[:50]],
                has_more=len(rows) > 50)


def _publish_bundle(request, post_id, release_id, staged, filename, size, sha256, price_cents):
    validate_bundle(staged)
    payments = _payments(request)
    with player_data_lock(request, post_id):
        post, release = _trial_at(request, post_id, release_id)
        payments.orders.publish_product(staged, post_id=post_id, release=release, title=post['title'],
                                        filename=filename, size=size, sha256=sha256, price_cents=price_cents)
    return _sale_view(payments, post_id)


@router.put('')
async def sell_bundle(post_id: str, request: Request,
                      release_id: Annotated[str, Query(pattern=r'^rel_[0-9a-f]{12}$')],
                      price_cents: Annotated[int, Query(ge=1, le=MAX_PRICE_CENTS)],
                      filename: Annotated[str, Query(min_length=5, max_length=180)]):
    _trial_at(request, post_id, release_id)
    payments = _payments(request)
    _ready(payments)
    if (not filename.lower().endswith('.zip') or filename != filename.strip()
            or re.search(r'[\x00-\x1f\x7f/\\:<>|?*"\u202a-\u202e\u2066-\u2069]', filename)):
        raise HTTPException(422, '请选择文件名有效的 ZIP 文件')
    if request.headers.get('content-type', '').split(';', 1)[0].strip().lower() != 'application/zip':
        raise HTTPException(415, '请上传 ZIP 文件')
    length = request.headers.get('content-length', '')
    if length.isdecimal() and int(length) > MAX_BUNDLE_BYTES:
        raise HTTPException(413, '完整版 ZIP 最大为 512 MiB')
    staged = None
    try:
        with tempfile.NamedTemporaryFile(dir=payments.orders.bundles, suffix='.upload', delete=False) as handle:
            staged = Path(handle.name)
            size = 0
            checksum = hashlib.sha256()
            async for chunk in request.stream():
                size += len(chunk)
                if size > MAX_BUNDLE_BYTES:
                    raise HTTPException(413, '完整版 ZIP 最大为 512 MiB')
                if chunk:
                    await run_in_threadpool(handle.write, chunk)
                    checksum.update(chunk)
        return await run_in_threadpool(_publish_bundle, request, post_id, release_id, staged, filename, size,
                                       checksum.hexdigest(), price_cents)
    except PaymentError as error:
        raise HTTPException(422, str(error)) from None
    except OSError:
        raise HTTPException(503, '暂时无法保存完整版文件，请检查服务器存储') from None
    finally:
        if staged is not None:
            staged.unlink(missing_ok=True)


@router.patch('')
def change_sale_status(post_id: str, body: SaleStatus, request: Request):
    payments = _payments(request)
    with player_data_lock(request, _post_id(post_id)):
        _post_at(request, post_id)
        if body.active:
            _ready(payments)
        try:
            payments.orders.set_selling(post_id, body.product_id, body.active)
        except PaymentError as error:
            raise HTTPException(409, str(error)) from None
    return _sale_view(payments, post_id)


@router.post('/orders/{oid}')
async def manage_sale_order(post_id: str, oid: OrderId, body: OrderAction, request: Request):
    _post_at(request, post_id)
    payments = _payments(request)
    order = payments.orders.sale(oid, post_id)
    if not order:
        raise HTTPException(404, '订单不存在')
    if not payments.manages(order):
        raise HTTPException(409, '请使用此订单所属的支付宝商户和环境处理订单')
    try:
        if body.action in {'query', 'close'}:
            order = await payments.query(order, close_unpaid=body.action == 'close')
        elif body.action == 'refund':
            await refund(payments.provider, payments.orders, oid, None)
            order = payments.orders.sale(oid)
        else:
            await refund_query(payments.provider, payments.orders, oid, None)
            order = payments.orders.sale(oid)
    except PaymentError as error:
        raise HTTPException(409, str(error)) from None
    return dict(order=payments.order_view(order))


@public_router.get(PLAYER)
def player_shop(post_id: str, request: Request):
    _post_at(request, post_id)
    payments = _payments(request)
    product = payments.orders.product(post_id)
    orders = []
    if request.headers.get('authorization'):
        with database(request, post_id) as db:
            player = authenticated(db, request)
            orders = payments.orders.purchases(post_id, player['id'], payments.purchase_mode)
    return dict(product=product, ready=payments.ready, mode=payments.purchase_mode,
                orders=[payments.order_view(order) for order in orders])


def _owned_order(payments, post_id, oid, player):
    order = payments.orders.sale(oid, post_id)
    if not order or order['buyer'] != buyer_key(post_id, player['id']) or order['mode'] != payments.purchase_mode:
        raise HTTPException(404, '订单不存在')
    return order


def _paid_bundle(payments, order):
    if order['status'] != 'paid':
        raise HTTPException(403, '该订单没有下载权限')
    bundle = payments.orders.bundle(order['product_id'])
    if not bundle.is_file() or bundle.stat().st_size != order['size']:
        raise HTTPException(410, '完整版文件暂时无法下载，请联系创作者')
    return bundle


@public_router.post(PLAYER + '/checkout')
async def start_checkout(post_id: str, body: Checkout, request: Request):
    payments = _payments(request)
    _ready(payments)

    def prepare():
        with database(request, post_id) as db:
            player = authenticated(db, request)
            return payments.orders.prepare_checkout(post_id, player['id'], body.product_id,
                                                    body.expected_price_cents, payments.purchase_mode, payments.merchant)

    try:
        order = await run_in_threadpool(prepare)
        if order['status'] == 'pending' and payments.orders.expired(order) and payments.manages(order):
            order = await payments.query(order, close_unpaid=True)
            if order['status'] == 'closed':
                order = await run_in_threadpool(prepare)
        form = None
        if order['status'] == 'pending':
            if order['price_cents'] != body.expected_price_cents:
                raise PaymentError('待付款订单的金额已更新，请核对金额后继续支付')
            if not payments.manages(order):
                raise PaymentError('此订单的收款配置已更换，请联系创作者')
            if payments.orders.expired(order):
                raise PaymentError('正在确认过期订单，请稍后重试')
            provider = payments.provider
            landing = f"/community/play/{post_id}/releases/{order['release_id']}/index.html"
            return_url = provider.config.public_url + landing + '?shop_return=' + order['id']
            form = provider.page_form(order, return_url=return_url, notify_path=NOTIFY_PATH)
    except PaymentError as error:
        raise HTTPException(409, str(error)) from None
    return dict(order=payments.order_view(order), form=form)


@public_router.post(ORDER + '/query')
async def player_query(post_id: str, oid: OrderId, request: Request):
    payments = _payments(request)

    def owned():
        with database(request, post_id) as db:
            return _owned_order(payments, post_id, oid, authenticated(db, request))

    order = await run_in_threadpool(owned)
    try:
        if order['status'] == 'pending' and payments.manages(order):
            order = await payments.query(order, close_unpaid=payments.orders.expired(order))
    except PaymentError as error:
        raise HTTPException(409, str(error)) from None
    return payments.order_view(order)


@public_router.post(NOTIFY_PATH, include_in_schema=False)
async def payment_notification(request: Request):
    payments = _payments(request)
    if not payments.ready:
        return PlainTextResponse('fail', status_code=400)
    try:
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > 65536:
                raise PaymentError('通知正文太长')
            body.extend(chunk)
        pairs = parse_qsl(body.decode('utf-8'), keep_blank_values=True, max_num_fields=150, errors='strict')
        params = dict(pairs)
        if len(params) != len(pairs) or params.get('trade_status') == 'NOT_CREATED':
            raise PaymentError('无效的通知参数')

        def apply_notification():
            payments.provider.verify_notification(params)
            order = payments.orders.sale(params.get('out_trade_no'))
            if not order or not payments.manages(order):
                raise PaymentError('通知订单不属于当前商户')
            payments.orders.apply(params, notification=True)

        await run_in_threadpool(apply_notification)
    except (UnicodeError, ValueError):
        return PlainTextResponse('fail', status_code=400)
    return PlainTextResponse('success')


@public_router.post(ORDER + '/download', status_code=204)
def grant_player_download(post_id: str, oid: OrderId, request: Request):
    payments = _payments(request)
    with database(request, post_id) as db:
        player = authenticated(db, request)
        order = _owned_order(payments, post_id, oid, player)
        _paid_bundle(payments, order)
        token = payments.orders.grant_download(oid, player['digest'])
    response = Response(status_code=204)
    response.set_cookie(DOWNLOAD_COOKIE, token, max_age=DOWNLOAD_SECONDS, path=request.url.path,
                        httponly=True, secure=request.url.scheme == 'https', samesite='strict')
    return response


@public_router.get(ORDER + '/download')
@public_router.head(ORDER + '/download', include_in_schema=False)
def player_download(post_id: str, oid: OrderId, request: Request):
    payments = _payments(request)
    with database(request, post_id) as db:
        grant = payments.orders.download_session(oid, request.cookies.get(DOWNLOAD_COOKIE, ''))
        player = session_player(db, grant) if grant else None
        if not player:
            raise HTTPException(401, '请登录并从作品页重新下载')
        order = _owned_order(payments, post_id, oid, player)
        bundle = _paid_bundle(payments, order)
    return FileResponse(bundle, media_type='application/zip', filename=order['filename'])
