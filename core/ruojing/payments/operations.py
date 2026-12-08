"""Refund operations shared by the storefront CLI and community order management."""
from .alipay import PaymentError, cents


def check_refund_result(order, plan, result):
    expected = {'out_trade_no': order['id'], 'trade_no': order['trade_no'], 'out_request_no': plan['request']}
    if any(key in result and result[key] != value for key, value in expected.items()):
        raise PaymentError('支付宝返回的退款单或订单不匹配')
    if 'refund_amount' in result and cents(result['refund_amount']) != plan['amount']:
        raise PaymentError('支付宝返回的退款金额不匹配')


async def refund(provider, orders, oid, amount):
    plan = orders.plan_refund(oid, amount)
    order = orders.get(oid)
    result = await provider.refund(order, plan['request'], plan['amount'])
    check_refund_result(order, plan, result)
    # code=10000 only acknowledges the request. Confirm funds changed before revoking access.
    if result.get('fund_change') == 'Y':
        orders.settle_refund(oid, plan['request'], True)
    return orders.refund(oid, plan['request'])


async def refund_query(provider, orders, oid, request):
    requests = [orders.refund(oid, request)] if request else orders.refunds(oid)
    order = orders.get(oid)
    for plan in requests:
        if plan['status'] != 'pending':
            continue
        try:
            result = await provider.refund_query(order, plan['request'])
        except PaymentError as error:
            if 'NOT_EXIST' not in error.code:
                raise
            # The original submission may still be in flight. Preserve its request number for retries.
            continue
        check_refund_result(order, plan, result)
        if result.get('refund_status') == 'REFUND_SUCCESS':
            orders.settle_refund(oid, plan['request'], True)
    return [orders.refund(oid, plan['request']) for plan in requests]
