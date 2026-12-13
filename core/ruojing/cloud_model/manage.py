"""Manage accounts, points and Alipay recharges on the gateway host."""

import argparse
import asyncio
from getpass import getpass

from fastapi import HTTPException
from pydantic import ValidationError

from ..payments.alipay import GATEWAYS, yuan
from ..payments.operations import refund, refund_query
from . import Login
from .ledger import Ledger, database_path
from .recharge import from_env as load_recharges


def main(argv=None):
    parser = argparse.ArgumentParser(description="若境云模型账号和积分管理")
    subcommands = parser.add_subparsers(dest="command", required=True)
    create = subcommands.add_parser("create-account", help="创建账号并从终端读取密码")
    create.add_argument("username")
    grant = subcommands.add_parser("grant", help="为账号发放积分，同一入账编号可安全重试")
    grant.add_argument("username")
    grant.add_argument("points", type=int)
    grant.add_argument("reference")
    subcommands.add_parser("check-payment", help="检查网关收款配置、积分包和账本")
    subcommands.add_parser("show-recharge", help="按若境订单号查看充值金额、状态及支付宝交易号").add_argument("order")
    subcommands.add_parser("refund-recharge", help="按充值订单号向支付宝申请全额退款").add_argument("order")
    subcommands.add_parser("refund-query", help="查询充值订单的退款结果并同步积分").add_argument("order")
    args = parser.parse_args(argv)
    try:
        ledger = Ledger(database_path())
        if args.command == "create-account":
            password = getpass("密码（8–128 位）: ")
            if password != getpass("再次输入密码: "):
                raise ValueError("两次密码输入不一致")
            ledger.create_account(Login(username=args.username, password=password))
            print("账号已创建")
        elif args.command == "grant":
            created = ledger.grant(args.username, args.points, args.reference)
            print("积分已到账" if created else "该笔积分已入账")
        else:
            payments = load_recharges(ledger.path)
            if payments is None:
                raise ValueError("请设置 RUOJING_CLOUD_POINT_PACKAGES 启用积分充值")
            if args.command == "check-payment":
                cfg = payments.provider.config
                print(f"收款环境 {cfg.mode}\n支付宝网关 {GATEWAYS[cfg.mode]}\n充值站点 {cfg.public_url}")
                for pack in payments.packages.values():
                    print(f"{pack.id}  {pack.points} 积分  {yuan(pack.price_cents)} 元")
                return
            # One wallet DB can have orders for multiple merchant applications.
            order = payments.get("id", args.order)
            if args.command == "show-recharge":
                mode = payments.provider.config.mode
                status = {"pending": "待付款确认", "paid": "已到账", "closed": "已关闭"}[order["status"]]
                print(f"收款环境 {mode}\n若境订单号 {order['id']}\n订单状态 {status}\n订单金额 {yuan(order['price_cents'])} 元")
                number_label = "支付宝沙箱交易号" if mode == "sandbox" else "支付宝交易号"
                if order["trade_no"]:
                    print(f"{number_label} {order['trade_no']}")
            elif args.command == "refund-recharge":
                result = asyncio.run(refund(payments.provider, payments.orders, args.order, None))
                print(result["request"], result["status"])
            else:
                results = asyncio.run(refund_query(payments.provider, payments.orders, args.order, None))
                for item in results:
                    print(item["request"], item["status"])
                if not results:
                    print("该充值订单没有退款申请")
    except ValidationError:
        message = ("账号须为 3–40 个字母、数字、点、短横线或下划线，并以字母或数字开头。密码须为 8–128 位。"
                   if args.command == "create-account" else "积分包配置无效，请核对编号、积分数量与人民币分价。")
        parser.exit(2, message + "\n")
    except HTTPException as error:
        parser.exit(2, str(error.detail) + "\n")
    except (OSError, ValueError) as error:
        parser.exit(2, str(error) + "\n")


if __name__ == "__main__":
    main()
