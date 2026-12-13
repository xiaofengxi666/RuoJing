"""Payment boundary tests use local RSA fixtures, never credentials or live money."""
import base64
import asyncio
import io
import json
import re
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from fastapi.testclient import TestClient

from ruojing.payments.alipay import Alipay, PayConfig, PaymentError, canonical, cents
from ruojing.payments.orders import Orders
from ruojing.payments.public_app import DemoPay, create_storefront

HEADERS = {'X-Ruojing-Store': '1'}
PRODUCT = dict(id='prj_paid', title='夜航游戏', description='独立冒险', price_cents=990, support='support@example.com')


@pytest.fixture(scope='module')
def keys():
    merchant = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    alipay = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    config = PayConfig(mode='sandbox', app_id='202610100001', seller_id='208800001', public_url='https://store.example',
                       private_key=merchant.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                         serialization.NoEncryption()).decode(),
                       alipay_public_key=alipay.public_key().public_bytes(serialization.Encoding.PEM,
                                                                         serialization.PublicFormat.SubjectPublicKeyInfo).decode())
    return config, merchant, alipay


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.delenv('RUOJING_ORDERS_DIR', raising=False)
    (tmp_path / 'product.json').write_text(json.dumps(PRODUCT), encoding='utf-8')
    for name, content in [('full/index.html', '<h1>FULL GAME</h1>'), ('full/assets/level.json', '{"secret_level":3}'),
                          ('trial/index.html', '<h1>TRIAL ONLY</h1>')]:
        path = tmp_path / 'game' / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding='utf-8')
    return tmp_path


def client(root, config):
    return TestClient(create_storefront(root, config), base_url=config.public_url or 'http://localhost',
                      client=('127.0.0.1', 51000), headers=HEADERS)


def checkout(http):
    assert http.get('/api/store').status_code == 200
    response = http.post('/api/checkout', json={})
    assert response.status_code == 200, response.text
    return response.json()


def notification(keys, order, **patch):
    config, _, private = keys
    payload = dict(app_id=config.app_id, seller_id=config.seller_id, sign_type='RSA2',
                   out_trade_no=order['id'], total_amount='9.90', trade_status='TRADE_SUCCESS',
                   trade_no='20260000001', subject='夜航 + & 中文')
    payload.update(patch)
    payload['sign'] = base64.b64encode(private.sign(canonical(payload, notify=True), padding.PKCS1v15(), hashes.SHA256())).decode()
    return payload


def signed_response(keys, result, *, raw=None):
    raw = raw or json.dumps(result, ensure_ascii=False, indent=2)
    signature = base64.b64encode(keys[2].sign(raw.encode(), padding.PKCS1v15(), hashes.SHA256())).decode()
    return '{ "alipay_trade_query_response" : ' + raw + ', "sign": ' + json.dumps(signature) + ' }'


def test_pagepay_signs_exact_amount_and_callbacks(keys):
    config, merchant, _ = keys
    provider = Alipay(config)
    url = provider.checkout_url(dict(id='RJ123', title='游戏/&=,测试', price_cents=999999, created=1700000000.0))
    parsed = urlsplit(url)
    assert parsed.hostname == 'openapi-sandbox.dl.alipaydev.com'
    params = {k: v[0] for k, v in parse_qs(parsed.query).items()}
    merchant.public_key().verify(base64.b64decode(params['sign']), canonical(params), padding.PKCS1v15(), hashes.SHA256())
    biz = json.loads(params['biz_content'])
    assert biz['total_amount'] == '9999.99' and biz['product_code'] == 'FAST_INSTANT_TRADE_PAY'
    assert biz['subject'] == '游戏测试' and biz['out_trade_no'] == 'RJ123'
    assert params['notify_url'] == 'https://store.example/api/pay/notify'
    assert params['return_url'] == 'https://store.example/?payment_return=1'
    # Only the business parameters listed by the Vibe Pay page.pay document are sent.
    assert set(biz) == {'out_trade_no', 'total_amount', 'subject', 'product_code', 'time_expire'}
    assert re.fullmatch(r'\d{4}-\d\d-\d\d \d\d:\d\d:\d\d', biz['time_expire'])
    expire = datetime.strptime(biz['time_expire'], '%Y-%m-%d %H:%M:%S').replace(tzinfo=timezone(timedelta(hours=8)))
    # The absolute expiry follows the order's creation time, matching the local pending period.
    assert expire.timestamp() == 1700000000 + 1800


@pytest.mark.parametrize('value', ['NaN', 'Infinity', '-0.01', '0.001', None, 'bad'])
def test_amount_rejects_invalid_currency(value):
    with pytest.raises(PaymentError):
        cents(value)


def test_query_verifies_original_json_and_rejects_ambiguous_or_tampered_payload(keys):
    provider = Alipay(keys[0])
    result = dict(code='10000', trade_status='TRADE_SUCCESS', subject='中文 / \\"测试')
    raw = json.dumps(result, ensure_ascii=False, indent=3)
    valid = signed_response(keys, result, raw=raw)
    assert provider.decode_response(valid, 'alipay.trade.query') == result
    for bad in (valid + 'garbage', valid.replace('TRADE_SUCCESS', 'TRADE_CLOSED'),
                valid.replace('"sign":', '"sign":"fake", "sign":'),
                signed_response(keys, {}, raw='{"code":"10000","code":"40004"}')):
        with pytest.raises(PaymentError):
            provider.decode_response(bad, 'alipay.trade.query')
    missing = signed_response(keys, dict(code='40004', sub_code='ACQ.TRADE_NOT_EXIST'))
    assert provider.decode_response(missing, 'alipay.trade.query') == {'trade_status': 'NOT_CREATED'}
    refund_reply = missing.replace('alipay_trade_query_response', 'alipay_trade_refund_response')
    with pytest.raises(PaymentError) as error:
        provider.decode_response(refund_reply, 'alipay.trade.refund')
    assert error.value.code == 'ACQ.TRADE_NOT_EXIST'


def test_query_transport_checks_signed_response_and_fails_closed_on_network_error(keys, monkeypatch):
    config, merchant, _ = keys
    provider = Alipay(config)
    real_client = httpx.AsyncClient
    def handler(request):
        params = {k:v[0] for k,v in parse_qs(request.content.decode()).items()}
        assert params['method'] == 'alipay.trade.query'
        assert json.loads(params['biz_content']) == {'out_trade_no':'RJ123'}
        merchant.public_key().verify(base64.b64decode(params['sign']), canonical(params), padding.PKCS1v15(), hashes.SHA256())
        return httpx.Response(200, text=signed_response(keys, dict(code='10000', trade_status='WAIT_BUYER_PAY')))
    monkeypatch.setattr(httpx, 'AsyncClient', lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw))
    assert asyncio.run(provider.query({'id':'RJ123'}))['trade_status'] == 'WAIT_BUYER_PAY'
    def offline(request):
        raise httpx.ConnectTimeout('network unavailable', request=request)
    monkeypatch.setattr(httpx, 'AsyncClient', lambda **kw: real_client(transport=httpx.MockTransport(offline), **kw))
    with pytest.raises(PaymentError, match='请勿重复付款'):
        asyncio.run(provider.query({'id':'RJ123'}))


@pytest.mark.parametrize('patch', [{'app_id':'999'}, {'seller_id':'999'}, {'total_amount':'0.01'},
                                  {'out_trade_no':'unknown'}, {'sign_type':'RSA'}, {'trade_status':'WAIT_BUYER_PAY'}])
def test_mismatches_and_pending_never_grant(root, keys, patch):
    with client(root, keys[0]) as http:
        order = checkout(http)['order']
        result = http.post('/api/pay/notify', data=notification(keys, order, **patch))
        assert result.status_code == (200 if patch.get('trade_status') == 'WAIT_BUYER_PAY' else 400)
        assert not http.get('/api/store').json()['entitled']
        assert http.get('/game/assets/level.json').status_code == 403


def test_verified_notify_is_idempotent_and_refund_is_terminal(root, keys):
    with client(root, keys[0]) as http:
        data = checkout(http)
        order = data['order']
        assert http.get('/?payment_return=1&trade_status=TRADE_SUCCESS').status_code == 200
        assert http.get('/game/index.html').status_code == 403
        payload = notification(keys, order)
        bad = dict(payload, sign=payload['sign'][:-4] + 'AAAA')
        assert http.post('/api/pay/notify', data=bad).status_code == 400
        for _ in range(2):
            assert http.post('/api/pay/notify', data=payload).text == 'success'
        assert http.post('/api/pay/notify', data=notification(keys, order, trade_status='WAIT_BUYER_PAY')).text == 'success'
        assert http.get('/game/index.html').text == '<h1>FULL GAME</h1>'
        assert http.get('/game/assets/level.json').headers['cache-control'] == 'no-store, private'
        assert http.post('/api/checkout').json()['order']['id'] == order['id']
        assert http.post('/api/pay/notify', data=notification(keys, order, trade_status='TRADE_CLOSED')).text == 'success'
        assert http.post('/api/pay/notify', data=payload).text == 'success'
        assert not http.get('/api/store').json()['entitled']
        assert http.get('/game/index.html').status_code == 403
        replacement = http.post('/api/checkout').json()['order']
        assert replacement['id'] != order['id']
        assert http.post('/api/pay/notify', data=notification(keys, replacement)).status_code == 400


def test_lookup_bound_to_owner_order_amount_and_signature(root, keys):
    with client(root, keys[0]) as http, client(root, keys[0]) as stranger:
        order = checkout(http)['order']
        checkout(stranger)
        assert stranger.post('/api/orders/' + order['id'] + '/refresh').status_code == 400
        provider = http.app.state.provider
        async def wrong_query(_):
            return provider.decode_response(signed_response(keys, dict(code='10000', out_trade_no='someone_else',
                total_amount='9.90', trade_no='123', trade_status='TRADE_SUCCESS')), 'alipay.trade.query')
        provider.query = wrong_query
        assert http.post('/api/orders/' + order['id'] + '/refresh').status_code == 400
        assert not http.get('/api/store').json()['entitled']
        with http.app.state.orders.connect() as db:
            db.execute('UPDATE orders SET last_query=0')
        calls = []
        async def query(_):
            calls.append(1)
            return provider.decode_response(signed_response(keys, dict(code='10000', out_trade_no=order['id'],
                total_amount='9.90', trade_no='123', trade_status='TRADE_SUCCESS')), 'alipay.trade.query')
        provider.query = query
        for _ in range(2):
            assert http.post('/api/orders/' + order['id'] + '/refresh').json()['order']['status'] == 'paid'
        assert len(calls) == 1
        assert http.get('/api/store').json()['entitled']


def test_session_recovery_persistence_and_environment_isolation(root, keys):
    demo = PayConfig(mode='demo')
    with client(root, demo) as http:
        data = checkout(http)
        assert data['checkout_url'] is None
        reused = http.post('/api/checkout', json={'price_cents':1, 'buyer':'injected', 'status':'paid'}).json()
        assert reused['order']['id'] == data['order']['id'] and reused['order']['price_cents'] == 990
        assert reused['recovery_code'] is None
        assert http.post('/api/orders/' + data['order']['id'] + '/demo-complete').status_code == 200
        cookie = http.cookies.get('ruojing_buyer')
        recovery = data['recovery_code']
    with client(root, demo) as restarted:
        restarted.cookies.set('ruojing_buyer', cookie)
        assert restarted.get('/api/store').json()['entitled']
    with client(root, demo) as other:
        assert other.get('/game/index.html').status_code == 401
        assert other.post('/api/restore', json={'code':recovery}).status_code == 200
        assert other.get('/game/index.html').status_code == 200
        new_code = other.post('/api/recovery').json()['recovery_code']
        assert other.post('/api/restore', json={'code':recovery}).status_code == 400
        assert other.post('/api/restore', json={'code':new_code}).status_code == 200
        with other.app.state.orders.connect() as db:
            assert db.execute('SELECT token FROM sessions').fetchone()[0] != cookie
            assert db.execute('SELECT recovery FROM buyers WHERE recovery IS NOT NULL').fetchone()[0] != new_code
    for config in (keys[0], replace(keys[0], mode='production'), replace(demo, seller_id='different')):
        with client(root, config) as isolated:
            isolated.cookies.set('ruojing_buyer', cookie)
            assert not isolated.get('/api/store').json()['entitled']
            assert isolated.post('/api/restore', json={'code':recovery}).status_code == 400


def test_checkout_concurrency_does_not_create_duplicate_orders(root):
    orders = Orders(root / 'data', PRODUCT, PayConfig(mode='demo'))
    buyer, _ = orders.session()
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: orders.checkout(buyer), range(16)))
    assert len({r[0]['id'] for r in results}) == 1
    assert sum(r[1] for r in results) == 1
    orders.product = dict(PRODUCT, price_cents=1500)
    assert orders.checkout(buyer)[0]['price_cents'] == 990


@pytest.mark.parametrize('field', ['seller_id', 'app_id', 'total_amount'])
def test_signed_query_business_mismatch_never_grants(root, keys, field):
    with client(root, keys[0]) as http:
        order = checkout(http)['order']
        provider = http.app.state.provider
        result = dict(code='10000', out_trade_no=order['id'], total_amount='9.90', trade_status='TRADE_SUCCESS', trade_no='2026')
        result[field] = '1'
        async def query(_):
            return provider.decode_response(signed_response(keys, result), 'alipay.trade.query')
        provider.query = query
        assert http.post('/api/orders/' + order['id'] + '/refresh').status_code == 400
        assert not http.get('/api/store').json()['entitled']


def test_public_surface_csrf_limits_and_no_configuration_or_file_bypass(root, keys):
    with client(root, keys[0]) as http:
        checkout(http)
        for path in ('/api/settings','/api/projects','/product.json','/data','/.env','/game/full/index.html',
                     '/trial/%2e%2e/full/index.html','/trial/..%5cfull%5cindex.html', '/trial/C:%5cWindows%5cwin.ini'):
            assert http.get(path).status_code in (401, 403, 404)
        assert http.get('/trial/index.html').text == '<h1>TRIAL ONLY</h1>'
        assert http.post('/api/checkout', headers={'Origin':'https://evil.example'}).status_code == 403
        assert http.post('/api/checkout', headers={'X-Ruojing-Store':''}).status_code == 403
        assert http.post('/api/pay/notify', content=b'x' * 32769).status_code == 413
        order = http.get('/api/store').json()['order']
        body = urlencode(notification(keys, order)) + '&total_amount=9.90'
        assert http.post('/api/pay/notify', content=body).status_code == 400
        assert http.post('/api/orders/' + order['id'] + '/demo-complete').status_code == 404
        response = http.get('/api/store')
        assert 'private_key' not in response.text
        for _ in range(10):
            assert http.post('/api/restore', json={'code':'not-a-real-recovery-code'}).status_code == 400
        assert http.post('/api/restore', json={'code':'not-a-real-recovery-code'}).status_code == 429


def test_unconfigured_store_is_browsable_but_fails_closed(root):
    with client(root, PayConfig()) as http:
        assert http.get('/').status_code == 200
        state = http.get('/api/store')
        assert 'Secure' in state.headers['set-cookie'] and 'HttpOnly' in state.headers['set-cookie']
        assert not state.json()['ready']
        assert http.post('/api/checkout').status_code in (400, 401)
        assert not state.json()['entitled']


def test_demo_env_does_not_read_merchant_keys_or_reuse_public_domain(monkeypatch):
    monkeypatch.setenv('RUOJING_PAY_MODE', 'demo')
    monkeypatch.setenv('ALIPAY_PRIVATE_KEY_FILE', '/unavailable/private.pem')
    monkeypatch.setenv('ALIPAY_PUBLIC_KEY_FILE', '/unavailable/public.pem')
    monkeypatch.setenv('RUOJING_PUBLIC_URL', 'https://production.example')
    config = PayConfig.from_env()
    assert config.mode == 'demo' and config.public_url == '' and config.private_key == ''
    assert DemoPay().ready
    # The verified provider has no demo branch: without keys it is never ready, whatever the mode says.
    assert not Alipay(replace(config, mode='sandbox')).ready
    assert not Alipay(config).ready


def sandbox_document(keys, tmp_path, **patch):
    """Mirror the bare base64 layout written by the official Alipay AI Pay CLI."""
    config, merchant, alipay = keys
    data = dict(appIds=[dict(appId=config.app_id, appPrivateKey=base64.b64encode(merchant.private_bytes(
        serialization.Encoding.DER, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())).decode(),
        alipayPublicKey=base64.b64encode(alipay.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)).decode())],
        sandboxAccounts=dict(partner=dict(userId=config.seller_id), user=dict(email='buyer@example.com')))
    for target, value in patch.items():
        data['appIds'][0][target] = value
    path = tmp_path / '.alipay-sandbox.json'
    path.write_text(json.dumps(data), encoding='utf-8')
    return path


def test_official_sandbox_file_loads_bare_base64_keys_and_stays_sandbox(root, keys, tmp_path, monkeypatch):
    monkeypatch.setenv('RUOJING_PAY_MODE', 'sandbox')
    monkeypatch.setenv('RUOJING_PUBLIC_URL', 'https://store.example')
    monkeypatch.setenv('RUOJING_SANDBOX_CONFIG', str(sandbox_document(keys, tmp_path)))
    provider = Alipay(PayConfig.from_env())
    assert provider.ready and provider.config.mode == 'sandbox' and provider.config.seller_id == keys[0].seller_id
    assert urlsplit(provider.checkout_url(dict(id='RJ1', title='游戏', price_cents=990, created=1.0))).hostname == (
        'openapi-sandbox.dl.alipaydev.com')
    monkeypatch.setenv('RUOJING_PAY_MODE', 'production')
    with pytest.raises(PaymentError, match='只能用于 sandbox'):
        PayConfig.from_env()
    for broken in (sandbox_document(keys, tmp_path, alipayPublicKey=''), tmp_path / 'missing.json'):
        monkeypatch.setenv('RUOJING_SANDBOX_CONFIG', str(broken))
        with pytest.raises(PaymentError, match='沙箱配置文件无效'):
            PayConfig.from_sandbox_file(broken)


def test_key_formats_and_public_url_rules_follow_environment(keys):
    config, merchant, _ = keys
    pkcs1 = merchant.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                   serialization.NoEncryption()).decode()
    assert Alipay(replace(config, private_key=pkcs1)).ready
    assert Alipay(replace(config, private_key='not a key')).issue
    for url in ('http://store.example', 'https://user@store.example', 'https://store.example/shop', 'https://store.example?x=1'):
        assert 'HTTPS' in Alipay(replace(config, public_url=url)).issue
    local = replace(config, public_url='http://127.0.0.1:8080')
    assert Alipay(local).ready and not Alipay(replace(local, mode='production')).ready


def test_local_demo_cannot_be_completed_from_remote_address(root):
    app = create_storefront(root, PayConfig(mode='demo'))
    with TestClient(app, base_url='http://localhost', client=('203.0.113.1',1234), headers=HEADERS) as http:
        data = checkout(http)
        assert http.post('/api/orders/' + data['order']['id'] + '/demo-complete').status_code == 404


def test_linked_files_and_trial_root_cannot_expose_server_files(root):
    from test_storage_api import directory_link
    outside = root / 'private'
    outside.mkdir()
    (outside / 'secret.txt').write_text('private')
    directory_link(root / 'game/trial/leak', outside)
    with client(root, PayConfig(mode='demo')) as http:
        assert http.get('/trial/leak/secret.txt').status_code == 404
    (root / 'game/trial/index.html').unlink()
    # A linked trial root is rejected even if its contents look like a normal game.
    directory_link(root / 'game/linked', outside)
    from ruojing.payments.public_app import game_file
    from fastapi import HTTPException
    with pytest.raises(HTTPException):
        game_file(root / 'game/linked', 'secret.txt')


def test_store_export_is_independent_and_contains_only_publishable_snapshot(tmp_path, monkeypatch):
    monkeypatch.setenv('RUOJING_HOME', str(tmp_path / 'creator'))
    monkeypatch.delenv('RUOJING_ORDERS_DIR', raising=False)
    from conftest import creator_client
    with creator_client(monkeypatch) as creator:
        pid = creator.post('/api/projects', json={'name':'商业化测试','engine':'web','dimension':'2d'}).json()['id']
        url = f'/api/projects/{pid}/commerce'
        assert creator.get(url).json()['product'] is None
        assert creator.get(url + '/download').status_code == 400
        fields = {k:v for k,v in PRODUCT.items() if k != 'id'}
        for amount in (0, -1, 0.5, '990', 1000001, True):
            assert creator.put(url, json=dict(fields, price_cents=amount)).status_code == 422
        assert creator.put(url, json=fields).json()['product']['id'] == pid
        team = creator.app.state.team
        team.runs['busy'] = {'project_id':pid}
        team.active['busy'] = SimpleNamespace(done=lambda: False)
        try:
            assert creator.get(url + '/download').status_code == 409
        finally:
            team.runs.clear()
            team.active.clear()
        storage = creator.app.state.services.storage
        for file in ('.env','settings.json','credentials.json','private.pem','server/config.json','node_modules/package/a.js'):
            storage.write_game_file(pid, file, 'TOP SECRET')
        storage.write_game_file(pid, 'trial/index.html', '<h1>FREE TRIAL</h1>')
        storage.write_game_file(pid, 'trial/trial.js', '// public')
        storage.write_game_file(pid, 'data/levels.json', '{"levels":3}')
        storage.write_game_file(pid, 'vendor/library/build/runtime.js', '// runtime dependency')
        response = creator.get(url + '/download')
        assert response.status_code == 200
        destination = tmp_path / 'store'
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            names = set(archive.namelist())
            assert {'game/full/index.html','game/full/src/main.js','game/trial/index.html','payments/alipay.py',
                    'payments/manage.py','README.md',
                    'game/full/data/levels.json','game/full/vendor/library/build/runtime.js'} <= names
            assert 'game/full/trial/index.html' not in names
            assert not any(b'TOP SECRET' in archive.read(name) for name in names)
            assert not any('ruojing/app.py' in name or 'runs/' in name for name in names)
            archive.extractall(destination)
        storage.write_game_file(pid, 'index.html', 'changed after export')
        assert 'changed after export' not in (destination / 'game/full/index.html').read_text('utf-8')
        with client(destination, PayConfig(mode='demo')) as http:
            order = checkout(http)['order']
            assert http.post('/api/orders/' + order['id'] + '/demo-complete').status_code == 200
            assert http.get('/game/index.html').status_code == 200
            assert http.get('/trial/index.html').text == '<h1>FREE TRIAL</h1>'


def test_refund_and_royalty_notifications_never_grant_or_restore_access(root, keys):
    with client(root, keys[0]) as http:
        order = checkout(http)['order']
        event = dict(out_biz_no='HZRF001', gmt_refund='2026-12-07 10:00:00', refund_fee='9.90')
        # A refund or royalty notification still says TRADE_SUCCESS; it is not a new payment.
        assert http.post('/api/pay/notify', data=notification(keys, order, **event)).text == 'success'
        assert not http.get('/api/store').json()['entitled']
        assert http.post('/api/pay/notify', data=notification(keys, order)).text == 'success'
        assert http.get('/api/store').json()['entitled']
        assert http.post('/api/pay/notify', data=notification(keys, order, trade_status='TRADE_CLOSED', **event)).text == 'success'
        state = http.get('/api/store').json()
        assert not state['entitled'] and state['order']['status'] == 'closed'
        assert http.post('/api/pay/notify', data=notification(keys, order)).text == 'success'
        assert not http.get('/api/store').json()['entitled']


def test_new_order_waits_for_the_alipay_verdict_on_the_expired_one(root, keys):
    with client(root, keys[0]) as http:
        pending = checkout(http)['order']
        provider, calls, closed = http.app.state.provider, [], []
        answer = {}
        async def query(order):
            calls.append(order['id'])
            return provider.decode_response(signed_response(keys, answer), 'alipay.trade.query')
        async def close(order):
            closed.append(order['id'])
            return dict(out_trade_no=order['id'], trade_status='TRADE_CLOSED')
        provider.query, provider.close = query, close
        # A pending order inside its payment window is reused without contacting Alipay.
        assert http.post('/api/checkout').json()['order']['id'] == pending['id'] and not calls
        def age(oid):
            with http.app.state.orders.connect() as db:
                db.execute('UPDATE orders SET created=? WHERE id=?', (time.time() - 1900, oid))
        answer.clear(), answer.update(code='40004', sub_code='ACQ.TRADE_NOT_EXIST')
        age(pending['id'])
        never_opened = http.post('/api/checkout').json()
        assert never_opened['order']['id'] != pending['id'] and not closed
        assert http.app.state.orders.get(pending['id'])['status'] == 'closed'
        waiting = never_opened['order']
        answer.clear(), answer.update(code='10000', out_trade_no=waiting['id'], total_amount='9.90', trade_status='WAIT_BUYER_PAY', trade_no='T1')
        age(waiting['id'])
        unpaid = http.post('/api/checkout').json()
        assert unpaid['order']['id'] != waiting['id'] and closed == [waiting['id']]
        assert urlsplit(unpaid['checkout_url']).path.endswith('gateway.do')
        paid = unpaid['order']
        answer.clear(), answer.update(code='10000', out_trade_no=paid['id'], total_amount='9.90', trade_status='TRADE_SUCCESS', trade_no='T2')
        age(paid['id'])
        settled = http.post('/api/checkout').json()
        assert settled['order']['id'] == paid['id'] and settled['order']['status'] == 'paid'
        assert settled['checkout_url'] is None and closed == [waiting['id']]
        assert http.get('/game/index.html').status_code == 200


def test_operator_refund_and_close_commands_are_bounded_and_idempotent(root, keys, monkeypatch, capsys):
    config = keys[0]
    for name in ('RUOJING_PAY_MODE', 'RUOJING_PUBLIC_URL', 'ALIPAY_APP_ID', 'ALIPAY_SELLER_ID'):
        monkeypatch.setenv(name, {'RUOJING_PAY_MODE': 'sandbox', 'RUOJING_PUBLIC_URL': 'https://store.example',
                                  'ALIPAY_APP_ID': config.app_id, 'ALIPAY_SELLER_ID': config.seller_id}[name])
    for name in ('RUOJING_SANDBOX_CONFIG', 'ALIPAY_PRIVATE_KEY_FILE', 'ALIPAY_PUBLIC_KEY_FILE'):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv('ALIPAY_PRIVATE_KEY', config.private_key.replace('\n', '\\n'))
    monkeypatch.setenv('ALIPAY_PUBLIC_KEY', config.alipay_public_key.replace('\n', '\\n'))
    monkeypatch.setenv('RUOJING_ORDERS_DIR', str(root / 'data'))
    from ruojing.payments import manage
    calls, answer = [], {}
    class FakeAlipay:
        def require_ready(self):
            pass
        async def refund(self, order, request, amount):
            calls.append(('refund', request, amount))
            return dict(code='10000', fund_change=answer['fund_change'])
        async def refund_query(self, order, request):
            calls.append(('refund-query', request))
            return dict(code='10000', refund_status=answer['refund_status'])
        async def query(self, order):
            return dict(out_trade_no=order['id'], total_amount='9.90', trade_status='WAIT_BUYER_PAY', trade_no='T5')
        async def close(self, order):
            calls.append(('close', order['id']))
            return dict(out_trade_no=order['id'], trade_status='TRADE_CLOSED')
    monkeypatch.setattr(manage, 'Alipay', lambda config: FakeAlipay())
    def run(*argv):
        code = manage.main(['--root', str(root), *argv])
        return code, json.loads(capsys.readouterr().out)
    with client(root, config) as http:
        paid = checkout(http)['order']
        assert http.post('/api/pay/notify', data=notification(keys, paid)).text == 'success'
        orders = http.app.state.orders
        waiting = orders.checkout(orders.session()[0])[0]
    assert run('orders')[1]['result'][0]['id'] in {paid['id'], waiting['id']}
    # An accepted request without fund change stays pending; retrying reuses the same refund number.
    answer.update(fund_change='N')
    code, first = run('refund', paid['id'])
    assert code == 0 and first['result']['status'] == 'pending' and calls[-1][2] == 990
    assert run('refund', paid['id'])[1]['result']['request'] == first['result']['request']
    assert len(calls) == 2 and orders.get(paid['id'])['status'] == 'paid'
    answer.update(fund_change='Y', refund_status='REFUND_SUCCESS')
    code, settled = run('refund-query', paid['id'], first['result']['request'])
    assert code == 0 and settled['result'][0]['status'] == 'success'
    assert orders.get(paid['id'])['status'] == 'closed'
    assert run('refund', paid['id'])[0] == 1
    # Partial refunds keep access until the whole price has been returned.
    order = orders.checkout(orders.session()[0])[0]
    orders.apply(dict(out_trade_no=order['id'], trade_status='TRADE_SUCCESS', total_amount='9.90', trade_no='T9'))
    assert run('refund', order['id'], '--amount', '4.00')[0] == 0
    assert orders.get(order['id'])['status'] == 'paid'
    assert run('refund', order['id'], '--amount', '6.00')[0] == 1
    assert run('refund', order['id'], '--amount', '5.90')[0] == 0
    assert orders.get(order['id'])['status'] == 'closed'
    code, result = run('close', waiting['id'])
    assert code == 0 and result['result']['status'] == 'closed' and calls[-1] == ('close', waiting['id'])
    assert run('close', order['id'])[1]['result']['status'] == 'closed' and calls[-1] == ('close', waiting['id'])


def test_page_execute_form_pkcs1_sandbox_and_notify_id_idempotency(root, keys, tmp_path):
    config, merchant, alipay = keys
    pkcs1_der = base64.b64encode(merchant.private_bytes(
        serialization.Encoding.DER, serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()
    )).decode()
    pkcs8_der = base64.b64encode(merchant.private_bytes(
        serialization.Encoding.DER, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )).decode()
    pub_der = base64.b64encode(alipay.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )).decode()
    sandbox_file = tmp_path / '.alipay-sandbox.json'
    sandbox_file.write_text(json.dumps(dict(
        appIds=[dict(appId=config.app_id, appPrivateKey=pkcs8_der, appPrivatePkcsKey=pkcs1_der, alipayPublicKey=pub_der)],
        sandboxAccounts=dict(partner=dict(userId=config.seller_id), user=dict(email='buyer@example.com')),
    )), encoding='utf-8')
    local_cfg = PayConfig.from_sandbox_file(sandbox_file, public_url='http://127.0.0.1:8080')
    assert local_cfg.private_key == pkcs1_der
    provider = Alipay(local_cfg)
    assert provider.ready
    order = dict(id='RJFORM1', title='表单测试', price_cents=990, created=1700000000.0)
    params = provider.page_pay_params(order)
    assert 'notify_url' not in params
    assert params['return_url'] == 'http://127.0.0.1:8080/?payment_return=1'
    form_html = provider.page_execute(order)
    assert '<form name="punchout_form" method="post"' in form_html
    assert 'name="biz_content"' in form_html
    with client(root, config) as http:
        res = checkout(http)
        assert '<form name="punchout_form" method="post"' in res['payment_html']
        bad = dict(notification(keys, res['order']), sign='AAAA')
        rejected = http.post('/api/pay/notify', data=bad)
        assert rejected.status_code == 400 and rejected.text == 'fail'
        payload = notification(keys, res['order'], notify_id='NID-2026-001')
        assert http.post('/api/pay/notify', data=payload).text == 'success'
        assert http.post('/api/pay/notify', data=payload).text == 'success'
        assert http.get('/api/store').json()['entitled']
