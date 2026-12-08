"""Exercise the creator and player routes against one isolated site and signed Alipay fixtures."""
import io
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient

from ruojing.payments.alipay import Alipay, ORDER_TTL, PaymentError
from ruojing.payments.community import NOTIFY_PATH
from test_api import client
from test_payments import keys, notification  # noqa: F401 (pytest fixture)
from test_player_services import published


def configure(monkeypatch, config):
    monkeypatch.setenv('RUOJING_COMMUNITY_PAY_MODE', config.mode)
    monkeypatch.setenv('RUOJING_COMMUNITY_PUBLIC_URL', config.public_url)
    monkeypatch.setenv('ALIPAY_APP_ID', config.app_id)
    monkeypatch.setenv('ALIPAY_SELLER_ID', config.seller_id)
    monkeypatch.setenv('ALIPAY_PRIVATE_KEY', config.private_key)
    monkeypatch.setenv('ALIPAY_PUBLIC_KEY', config.alipay_public_key)
    for name in ('ALIPAY_PRIVATE_KEY_FILE', 'ALIPAY_PUBLIC_KEY_FILE', 'RUOJING_SANDBOX_CONFIG', 'RUOJING_COMMUNITY_NOTIFY_URL'):
        monkeypatch.delenv(name, raising=False)


def package(content):
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w') as archive:
        archive.writestr('Game.exe', content)
    return output.getvalue()


def seller(post):
    return f'/api/community/posts/{post}/sale'


def player(post):
    return f'/community/play/{post}/player'


def upload(creator, post, release, bundle, price=990):
    return creator.put(seller(post), params={'release_id': release['id'], 'price_cents': price, 'filename': '完整版.zip'},
                       headers={'Content-Type': 'application/zip'}, content=bundle)


def selection(product_id, price=990):
    return {'product_id': product_id, 'expected_price_cents': price}


def auth(http, post, name='Alice', command='register'):
    response = http.post(player(post) + '/' + command, json={'name': name, 'password': 'fixture-player-pass'})
    response.raise_for_status()
    session = response.json()
    return {'Authorization': 'Bearer ' + session['token']}, session['player']['id']


def test_site_sells_two_works_and_delivers_the_original_purchase(tmp_path, monkeypatch, keys):
    config, _, _ = keys
    configure(monkeypatch, config)
    original = package(b'MZ original Windows build')
    updated = package(b'MZ updated Windows build')
    with client(tmp_path, monkeypatch) as creator:
        post, release_url, release_input = published(creator, '第一款')
        other, _, _ = published(creator, '第二款')
        release = creator.get(f'/api/community/posts/{post}').json()['latest_release']
        other_release = creator.get(f'/api/community/posts/{other}').json()['latest_release']
        with closing(TestClient(creator.app, base_url=config.public_url)) as visitor:
            shop = player(post) + '/shop'
            other_shop = player(other) + '/shop'
            landing = urlsplit(release['url']).path + 'index.html'
            assert visitor.get(landing).status_code == 200
            assert "form-action 'none'" in visitor.get(landing.replace('index.html', 'play/index.html')).headers['content-security-policy']
            assert visitor.get(seller(post)).status_code == 401
            assert upload(creator, post, release, b'not a ZIP').status_code == 422
            sku = upload(creator, post, release, original).raise_for_status().json()['product']['id']
            second_sku = upload(creator, other, other_release, updated, price=1500).raise_for_status().json()['product']['id']
            assert visitor.get(shop).json()['product']['id'] == sku
            assert visitor.get(landing.replace('index.html', sku + '.zip')).status_code == 404
            assert visitor.post(shop + '/checkout', json=selection(sku)).status_code == 401
            alice, alice_id = auth(visitor, post)
            second_alice, second_alice_id = auth(visitor, other)
            bob, _ = auth(visitor, post, 'Bob')
            assert alice_id == second_alice_id

            def checkout():
                return visitor.post(shop + '/checkout', headers=alice, json=selection(sku)).raise_for_status().json()

            with ThreadPoolExecutor(max_workers=2) as pool:
                first, retry = list(pool.map(lambda _: checkout(), range(2)))
            order = first['order']
            assert retry['order']['id'] == order['id']
            params = parse_qs(urlsplit(first['form']['action']).query)
            assert params['method'] == ['alipay.trade.page.pay']
            assert params['notify_url'] == [config.public_url + NOTIFY_PATH]
            assert params['return_url'] == [config.public_url + landing + '?shop_return=' + order['id']]
            assert visitor.get(params['return_url'][0]).status_code == 200
            download = shop + f'/orders/{order["id"]}/download'
            assert visitor.post(download, headers=alice).status_code == 403
            assert visitor.post(download, headers=bob).status_code == 404
            assert visitor.post(download.replace(shop, other_shop), headers=second_alice).status_code == 404
            assert visitor.get(download).status_code == 401
            wrong = notification(keys, order, total_amount='1.00', notify_id='same_event')
            assert visitor.post(NOTIFY_PATH, data=wrong).status_code == 400
            correct = notification(keys, order, notify_id='same_event')
            for _ in range(2):
                assert visitor.post(NOTIFY_PATH, data=correct).text == 'success'
            assert visitor.get(other_shop, headers=second_alice).json()['orders'] == []
            other_order = visitor.post(other_shop + '/checkout', headers=second_alice, json=selection(second_sku, 1500)).raise_for_status().json()['order']
            assert other_order['id'] != order['id']
            assert other_order['price_cents'] == 1500

            assert upload(creator, post, release, original, price=1300).raise_for_status().json()['product']['id'] == sku
            assert checkout()['order']['price_cents'] == 990
            assert visitor.post(shop + '/checkout', headers=bob, json=selection(sku)).status_code == 409
            assert visitor.get(shop, headers=bob).json()['orders'] == []
            new_release = creator.post(release_url, json=release_input).raise_for_status().json()['latest_release']
            new_sku = upload(creator, post, new_release, updated, price=1500).raise_for_status().json()['product']['id']
            assert new_sku != sku
            creator.patch(seller(post), json={'product_id': new_sku, 'active': False}).raise_for_status()
            assert visitor.post(shop + '/checkout', headers=bob, json=selection(new_sku, 1500)).status_code == 409
            assert creator.delete(f'/api/community/posts/{post}').status_code == 409
            grant = visitor.post(download, headers=alice).raise_for_status()
            assert grant.status_code == 204 and 'HttpOnly' in grant.headers['set-cookie'] and 'Secure' in grant.headers['set-cookie']
            assert visitor.get(download).raise_for_status().content == original
            assert visitor.get(download, headers={'Range': 'bytes=0-1'}).content == original[:2]
            visitor.delete(player(post) + '/session', headers=alice).raise_for_status()
            assert visitor.get(download).status_code == 401

    monkeypatch.setenv('RUOJING_COMMUNITY_PAY_MODE', 'production')
    with client(tmp_path, monkeypatch) as creator:
        visitor = TestClient(creator.app, base_url=config.public_url)
        alice, _ = auth(visitor, post, command='login')
        assert visitor.get(shop, headers=alice).json()['orders'] == []
        assert visitor.post(NOTIFY_PATH, data=correct).status_code == 400

    configure(monkeypatch, config)
    with client(tmp_path, monkeypatch) as creator:
        visitor = TestClient(creator.app, base_url=config.public_url)
        alice, _ = auth(visitor, post, command='login')
        visitor.post(download, headers=alice).raise_for_status()
        assert visitor.get(download).raise_for_status().content == original

        refund_requests = []

        async def refund(self, order, request, amount):
            assert amount == 990
            refund_requests.append(request)
            return {'fund_change': 'N'}

        async def refund_query(self, order, request):
            if len(refund_requests) == 1:
                raise PaymentError('退款单暂未找到', code='ACQ.REFUND_NOT_EXIST')
            return {'refund_status': 'REFUND_SUCCESS', 'out_request_no': request, 'refund_amount': '9.90'}

        monkeypatch.setattr(Alipay, 'refund', refund)
        monkeypatch.setattr(Alipay, 'refund_query', refund_query)
        operator = seller(post) + '/orders/' + order['id']
        assert visitor.post(operator, headers=alice, json={'action': 'refund'}).status_code == 401
        queued = creator.post(operator, json={'action': 'refund'}).raise_for_status().json()['order']
        assert queued['refund_pending'] and queued['status'] == 'paid'
        assert creator.post(operator, json={'action': 'refund-query'}).raise_for_status().json()['order']['refund_pending']
        creator.post(operator, json={'action': 'refund'}).raise_for_status()
        assert refund_requests == [refund_requests[0]] * 2
        refunded = creator.post(operator, json={'action': 'refund-query'}).raise_for_status().json()['order']
        assert refunded['refunded'] and refunded['status'] == 'closed'
        assert visitor.post(NOTIFY_PATH, data=notification(keys, order, notify_id='delayed_success')).text == 'success'
        assert visitor.get(download).status_code == 403


def test_pending_return_is_confirmed_by_query_and_expired_checkout_retries(tmp_path, monkeypatch, keys):
    config, _, _ = keys
    configure(monkeypatch, config)

    async def lookup(self, order):
        return outcomes[order['id']]

    outcomes = {}
    monkeypatch.setattr(Alipay, 'query', lookup)
    with client(tmp_path, monkeypatch) as creator:
        post, _, _ = published(creator, '试玩后付费下载')
        release = creator.get(f'/api/community/posts/{post}').json()['latest_release']
        sku = upload(creator, post, release, package(b'MZ fixture windows build')).raise_for_status().json()['product']['id']
        browser = TestClient(creator.app, base_url=config.public_url)
        headers, _ = auth(browser, post)
        shop = player(post) + '/shop'
        checkout = shop + '/checkout'
        first = browser.post(checkout, headers=headers, json=selection(sku)).raise_for_status().json()['order']
        outcomes[first['id']] = {'trade_status': 'NOT_CREATED'}
        query = shop + '/orders/' + first['id'] + '/query'
        assert browser.post(query, headers=headers).raise_for_status().json()['status'] == 'pending'
        orders = creator.app.state.services.community_payments.orders
        with orders.connect() as db:
            db.execute('UPDATE orders SET created=?, last_query=0 WHERE id=?',
                       (time.time() - ORDER_TTL.total_seconds() - 1, first['id']))
        second = browser.post(checkout, headers=headers, json=selection(sku)).raise_for_status().json()['order']
        assert second['id'] != first['id']
        assert orders.get(first['id'])['status'] == 'closed'
        outcomes[second['id']] = {'trade_status': 'TRADE_SUCCESS', 'out_trade_no': second['id'],
                                  'trade_no': '20260101002', 'total_amount': '9.90'}
        query = shop + '/orders/' + second['id'] + '/query'
        assert browser.post(query, headers=headers).raise_for_status().json()['status'] == 'paid'
