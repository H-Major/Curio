"""Offline operations only. Key bytes are never accepted as command arguments."""

import argparse
from pathlib import Path

from .maintenance import ACTIONS, maintain
from .safe import VaultError


def main():
    parser = argparse.ArgumentParser(description="停服后维护本实例的凭据主密钥")
    parser.add_argument("action", choices=ACTIONS)
    parser.add_argument("--instance", type=Path, required=True)
    parser.add_argument("--backup", type=Path)
    args = parser.parse_args()
    try:
        count = maintain(args.instance, args.action, args.backup)
    except VaultError as exc:
        parser.exit(
            1, f"未完成维护（{exc.code}）。请核对停服状态、受限路径与独立密钥副本。\n"
        )
    print(f"维护完成，已核对 {count} 项加密授权。")


if __name__ == "__main__":
    main()
