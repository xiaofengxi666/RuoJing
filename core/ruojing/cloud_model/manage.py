"""Provision trial accounts and grant points on the gateway host."""

import argparse
from getpass import getpass

from pydantic import ValidationError

from . import Login
from .ledger import Ledger, database_path


def main():
    parser = argparse.ArgumentParser(description="若境云模型账号和积分管理")
    subcommands = parser.add_subparsers(dest="command", required=True)
    create = subcommands.add_parser("create-account", help="创建账号并从终端读取密码")
    create.add_argument("username")
    grant = subcommands.add_parser("grant", help="为账号发放积分，同一入账编号可安全重试")
    grant.add_argument("username")
    grant.add_argument("points", type=int)
    grant.add_argument("reference")
    args = parser.parse_args()
    try:
        ledger = Ledger(database_path())
        if args.command == "create-account":
            password = getpass("密码（8–128 位）: ")
            if password != getpass("再次输入密码: "):
                raise ValueError("两次密码输入不一致")
            ledger.create_account(Login(username=args.username, password=password))
            print("账号已创建")
        else:
            created = ledger.grant(args.username, args.points, args.reference)
            print("积分已到账" if created else "该笔积分已入账")
    except ValidationError:
        parser.exit(2, "账号须为 3–40 个字母、数字、点、短横线或下划线，并以字母或数字开头。密码须为 8–128 位。\n")
    except ValueError as error:
        parser.exit(2, str(error) + "\n")


if __name__ == "__main__":
    main()
