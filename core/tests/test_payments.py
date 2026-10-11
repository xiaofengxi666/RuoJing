"""Payment boundary tests use local RSA fixtures, never credentials or live money."""
import base64
import asyncio
import io
import json
import zipfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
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
from ruojing.payments.public_app import create_storefront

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
    url = provider.checkout_url(dict(id='RJ123', title='游戏/&=,测试', price_cents=999999))
    parsed = urlsplit(url)
    assert parsed.hostname == 'openapi-sandbox.dl.alipaydev.com'
    params = {k: v[0] for k, v in parse_qs(parsed.query).items()}
    merchant.public_key().verify(base64.b64decode(params['sign']), canonical(params), padding.PKCS1v15(), hashes.SHA256())
    biz = json.loads(params['biz_content'])
    assert biz['total_amount'] == '9999.99' and biz['product_code'] == 'FAST_INSTANT_TRADE_PAY'
    assert biz['subject'] == '游戏测试' and biz['out_trade_no'] == 'RJ123'
    assert params['notify_url'] == 'https://store.example/api/pay/notify'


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
    assert Alipay(config).ready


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
            assert {'game/full/index.html','game/full/src/main.js','game/trial/index.html','payments/alipay.py','README.md',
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
