"""Run at repo root using uv run --frozen --project app/backend python -m scripts.harness."""

import argparse
import asyncio
import sys
from pathlib import Path

from harness_versions import metadata as md

from . import reports


def main():
    parser = argparse.ArgumentParser(description="CurioTree 维护端版本核对与逐次审核")
    commands = parser.add_subparsers(dest="action", required=True)
    probe = commands.add_parser("audit", help="发现新版并复查地址，默认不运行候选程序")
    probe.add_argument("--output", required=True, type=Path)
    probe.add_argument("--platform", choices=reports.PLATFORMS)
    probe.add_argument(
        "--cache", type=Path, help="仅复用本次校验过且仍有效的旧测试结果"
    )
    probe.add_argument(
        "--test", action="store_true", help="仅在无密钥的专用测试环境执行"
    )
    summary = commands.add_parser("summary", help="汇总各平台结果，包括未测试的平台")
    summary.add_argument("reports", type=Path)
    summary.add_argument("--output", type=Path, required=True)
    listing = commands.add_parser("list", help="列出当前组合和对应的移除标识")
    draft = commands.add_parser(
        "draft", help="生成待逐项核对的变更，现有文件不会被覆盖"
    )
    draft.add_argument("--output", required=True, type=Path)
    draft.add_argument(
        "--accept", nargs=2, action="append", metavar=("REPORT", "HARNESS"), default=[]
    )
    draft.add_argument("--withdraw", action="append", metavar="SHA256", default=[])
    draft.add_argument(
        "--revoke",
        nargs=3,
        action="append",
        default=[],
        metavar=("COMPONENT", "VERSION", "REASON"),
    )
    draft.add_argument("--renew", action="store_true")
    approve = commands.add_parser("approve", help="仅本地执行，重新核验后签名，不推送")
    approve.add_argument("proposal", type=Path)
    approve.add_argument("--sha256", required=True)
    approve.add_argument("--keys", required=True, type=Path)
    rotate = commands.add_parser("rotate", help="离线轮换签名密钥，不修改清单")
    rotate.add_argument("--keys", required=True, type=Path)
    for cmd in (probe, summary, listing, draft):
        family = cmd.add_mutually_exclusive_group()
        family.add_argument(
            "--dsh", action="store_true", help="仅处理独立的 DeepSeek Harness 清单"
        )
        family.add_argument(
            "--antigravity", action="store_true", help="仅处理独立的 Antigravity 清单"
        )
    options = parser.parse_args()
    if options.action == "audit":
        from .audit import audit

        report = asyncio.run(
            audit(
                options.output,
                options.test,
                options.platform,
                options.cache,
                antigravity=options.antigravity,
                dsh=options.dsh,
            )
        )
        return int(any(item.state == "failed" for item in report.results))
    if options.action == "summary":
        return int(
            reports.summarize(
                options.reports,
                options.output,
                antigravity=options.antigravity,
                dsh=options.dsh,
            )
        )
    if options.action == "list":
        for release in reports.baseline(
            options.antigravity, options.dsh
        ).signed.releases:
            if (release.harness == "antigravity") != options.antigravity or (
                release.harness == "dsh"
            ) != options.dsh:
                continue
            print(
                md.digest(release.model_dump()),
                release.platform,
                release.harness,
                {k: p.version for k, p in release.components().items()},
            )
        return 0
    from . import approve as approval

    if options.action == "draft":
        approval.draft(
            options.output,
            options.accept,
            options.withdraw,
            options.revoke,
            options.renew,
            antigravity=options.antigravity,
            dsh=options.dsh,
        )
    elif options.action == "rotate":
        approval.rotate(options.keys)
    else:
        asyncio.run(approval.approve(options.proposal, options.sha256, options.keys))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # noqa: BLE001 - sanitized CLI error
        # Do not log private key paths, arbitrary metadata, tokens or signed URLs.
        detail = str(exc) if type(exc) is ValueError else reports.reason(exc)
        print("未完成。", detail, file=sys.stderr)
        sys.exit(1)
