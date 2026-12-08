"""Server-side operator commands for a storefront: refunds, refund queries and closing unpaid orders.

Run on the storefront host with the same RUOJING_* environment as the server. Nothing here is
reachable over HTTP, so issuing a refund always requires access to the server and its order database.

    python -m payments.manage --root . orders
    python -m payments.manage --root . refund <order-id> [--amount 9.90]
    python -m payments.manage --root . refund-query <order-id> [request]
    python -m payments.manage --root . close <order-id>
"""
import argparse
import asyncio
import json
import os
from pathlib import Path

from .alipay import Alipay, PayConfig, PaymentError, cents
from .operations import refund, refund_query
from .orders import Orders, public_order
from .public_app import Product


async def close(provider, orders, oid):
    """Confirm the trade with Alipay before closing, so a paid order is never discarded."""
    order = orders.get(oid)
    if order['status'] == 'pending':
        orders.apply(await provider.query(order))
        if orders.get(oid)['status'] == 'pending':
            orders.apply(await provider.close(order))
    return orders.get(oid)


def main(argv=None):
    parser = argparse.ArgumentParser(prog='payments.manage', description='若境商店运维：退款、退款查询、关闭未付款订单')
    parser.add_argument('--root', default=os.getenv('RUOJING_STORE_ROOT', '.'), help='商店目录（含 product.json）')
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('orders', help='列出最近订单')
    issue = commands.add_parser('refund', help='退款；默认全额，结果未知时用相同金额重试会复用原退款单号')
    issue.add_argument('order')
    issue.add_argument('--amount', help='部分退款金额（元），例如 9.90')
    lookup = commands.add_parser('refund-query', help='查询退款结果；省略退款单号时查询全部')
    lookup.add_argument('order')
    lookup.add_argument('request', nargs='?')
    shut = commands.add_parser('close', help='关闭一笔未付款订单')
    shut.add_argument('order')
    args = parser.parse_args(argv)
    try:
        root = Path(args.root).resolve()
        config = PayConfig.from_env()
        product = Product.model_validate_json((root / 'product.json').read_text('utf-8')).model_dump()
        provider = Alipay(config)
        provider.require_ready()
        orders = Orders(Path(os.getenv('RUOJING_ORDERS_DIR', str(root / 'data'))), product, config)
        if args.command == 'orders':
            report = [public_order(order) for order in orders.recent()]
        elif args.command == 'refund':
            report = asyncio.run(refund(provider, orders, args.order, cents(args.amount) if args.amount else None))
        elif args.command == 'refund-query':
            report = asyncio.run(refund_query(provider, orders, args.order, args.request))
        else:
            report = public_order(asyncio.run(close(provider, orders, args.order)))
        print(json.dumps({'ok': True, 'result': report}, ensure_ascii=False, indent=2))
        return 0
    except (PaymentError, OSError, ValueError) as error:
        print(json.dumps({'ok': False, 'error': str(error), 'code': getattr(error, 'code', '')}, ensure_ascii=False))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
