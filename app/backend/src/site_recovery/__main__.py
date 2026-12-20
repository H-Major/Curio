"""Service-account-only offline tool. Private keys are files, never CLI values."""

import argparse
from pathlib import Path

from personal_credentials.safe import VaultError

from .service import capture, finish, restore, resume, witness


def main():
    parser = argparse.ArgumentParser(description="停服后核验及恢复完整账号实例")
    commands = parser.add_subparsers(dest="action", required=True)
    for command in ("witness", "capture", "verify", "restore", "resume", "finish"):
        sub = commands.add_parser(command, allow_abbrev=False)
        if command in ("witness", "capture", "resume"):
            sub.add_argument("--instance", type=Path, required=True)
        if command != "capture":
            sub.add_argument("--ledger", type=Path, required=True)
        if command in ("capture", "verify", "restore"):
            sub.add_argument("--archive", type=Path, required=True)
            sub.add_argument("--key", type=Path, required=True)
        if command in ("verify", "restore", "resume", "finish"):
            sub.add_argument("--generation", type=int, required=True)
        if command in ("verify", "restore", "finish"):
            sub.add_argument("--target", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.action == "witness":
            n = witness(args.instance, args.ledger)
            print(
                f"已登记停服状态，序号 {n}。原实例已封存。请独立保管最新序号，只能选择 resume 或 restore。"
            )
        elif args.action == "resume":
            resume(args.instance, args.ledger, args.generation)
            print("已注销本次恢复资格，原实例可以启动。")
        elif args.action == "finish":
            finish(args.target, args.ledger, args.generation)
            print("已完成上次恢复。入口及程序已关闭，必须离线核对。")
        elif args.action == "capture":
            capture(args.instance, args.archive, args.key)
            print("已创建并验证加密归档，请分别离线保管归档、解密文件与凭据主密钥。")
        else:
            verify = args.action == "verify"
            restore(
                args.archive,
                args.key,
                args.ledger,
                args.generation,
                args.target,
                verify_only=verify,
            )
            if verify:
                print("恢复核验完成，未发布实例。")
            else:
                print(
                    "已恢复至目标下的 instance 目录。入口及程序已关闭，须离线复核后再启用。"
                )
    except (VaultError, KeyboardInterrupt):
        parser.exit(
            1,
            "未完成。请保持停服，检查独占锁、受限目录、完整副本、独立密钥及最新停服记录。\n",
        )


if __name__ == "__main__":
    main()
