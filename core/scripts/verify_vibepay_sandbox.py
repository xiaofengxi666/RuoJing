"""Real-gateway smoke check for the Vibe Pay sandbox storefront.

Uses the .alipay-sandbox.json created by the official Alipay AI Pay CLI and talks to the real
sandbox gateway. It proves request signing is accepted and that replies are verified with the
Alipay public key. No payment is made and no key is printed or written.

    cd core
    python scripts/verify_vibepay_sandbox.py [--config ../.alipay-sandbox.json]
        [--public-url http://127.0.0.1:8080] [--evidence ../docs/evidence/vibepay-sandbox.json]
"""
import argparse
import asyncio
import json
import secrets
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import httpx  # noqa: E402

from ruojing.payments.alipay import Alipay, GATEWAYS, PayConfig, PaymentError  # noqa: E402

ERROR_MARKERS = ('invalid-signature', 'isv.app-not-exist', 'isv.invalid-app-id', 'isv.insufficient-isv-permissions',
                 'aop.invalid', 'Invalid Arguments')


def page_pay(provider, order):
    """Request the cashier page exactly as a browser would after the redirect."""
    url, hops = provider.checkout_url(order), []
    with httpx.Client(timeout=20, follow_redirects=False) as client:
        for _ in range(4):
            response = client.get(url)
            text = response.text
            hops.append(dict(status=response.status_code, host=httpx.URL(url).host, bytes=len(response.content),
                             error=next((m for m in ERROR_MARKERS if m in text), None),
                             cashier=any(host in text or host == httpx.URL(url).host
                                         for host in ('alipaydev.com', 'alipay.com'))))
            location = response.headers.get('location')
            if response.status_code not in (301, 302, 303, 307, 308) or not location:
                break
            url = str(httpx.URL(url).join(location))
    return hops


async def trade_calls(provider, order):
    calls = {}
    for name, call in (('trade.query', provider.query), ('trade.close', provider.close)):
        started = time.time()
        try:
            result = await call(order)
            calls[name] = dict(outcome=result.get('trade_status'), seconds=round(time.time() - started, 2))
        except PaymentError as error:
            calls[name] = dict(error=str(error), code=error.code)
    started = time.time()
    try:
        await provider.refund(order, 'RF' + secrets.token_hex(8), 100)
        calls['trade.refund'] = dict(outcome='accepted')
    except PaymentError as error:
        calls['trade.refund'] = dict(error=str(error), code=error.code, seconds=round(time.time() - started, 2))
    return calls


def main():
    parser = argparse.ArgumentParser(description='Vibe Pay 沙箱真实网关冒烟检查')
    parser.add_argument('--config', default=str(ROOT / '.alipay-sandbox.json'))
    parser.add_argument('--public-url', default='http://127.0.0.1:8080')
    parser.add_argument('--evidence', default='')
    args = parser.parse_args()
    config = PayConfig.from_sandbox_file(args.config, args.public_url)
    provider = Alipay(config)
    provider.require_ready()
    order = dict(id='RJSMOKE' + secrets.token_hex(11), title='若境沙箱联调', price_cents=100, created=time.time())
    payment_html = provider.page_execute(order)
    form_ok = ('<form name="punchout_form" method="post"' in payment_html
               and 'name="biz_content"' in payment_html
               and 'openapi-sandbox.dl.alipaydev.com/gateway.do' in payment_html)
    report = dict(checked_at=time.strftime('%Y-%m-%d %H:%M:%S'), gateway=GATEWAYS[config.mode], app_id=config.app_id,
                  page_execute_form=form_ok, page_pay=page_pay(provider, order), trade=asyncio.run(trade_calls(provider, order)))
    ok = (form_ok
          and bool(report['page_pay'])
          and all(hop['status'] in (200, 301, 302, 303, 307, 308) and not hop['error'] for hop in report['page_pay'])
          and report['page_pay'][-1]['status'] == 200
          and report['page_pay'][-1]['cashier']
          and report['trade']['trade.query'].get('outcome') == 'NOT_CREATED'
          and report['trade']['trade.close'].get('outcome') == 'TRADE_CLOSED'
          and report['trade']['trade.refund'].get('code') == 'ACQ.TRADE_NOT_EXIST')
    report['passed'] = ok
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.evidence:
        Path(args.evidence).write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
