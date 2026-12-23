"""Bind automatic publication to this checkout, Git destination and instance runner."""

import argparse
import os
import time
from pathlib import Path

from account_programs import version_git, version_sync
from account_programs.workers import binding
from harness_versions import metadata as md
from private_files import write_private


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("enable", "disable", "status"))
    parser.add_argument(
        "--data",
        type=Path,
        default=Path(os.getenv("CURIO_DATA", Path.home() / ".curio-local/instance")),
    )
    options = parser.parse_args()
    root = options.data / binding.DIRECTORY
    path = root / version_sync.CONFIG
    if options.action == "disable":
        path.unlink(missing_ok=True)
        print("已关闭本实例后续的 Git 自动推送。")
        return
    try:
        trust = binding.Trust.model_validate(
            md.strict_json((root / "public.json").read_bytes())
        )
        config = version_sync.enrollment(root, trust.runner)
        if options.action == "status" and not config:
            print("当前仓库与实例未启用 Git 自动推送。")
            return
        target = version_git.destination()
        if not config or config.destination != target:
            if options.action != "enable":
                raise ValueError("origin changed")
            config = version_sync.Enrollment(
                publisher=version_sync.publisher(trust.runner),
                destination=target,
                since=int(time.time()),
            )
            write_private(path, config.model_dump())
    except version_sync.FAILURES:
        parser.exit(
            1, "请先在版本验收页检测环境，并检查当前仓库的 origin 和实例目录。\n"
        )
    print("已绑定当前开发实例。Curio 启动后将自动推送新通过的版本记录到 origin/main。")


if __name__ == "__main__":
    main()
