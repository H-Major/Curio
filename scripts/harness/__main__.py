"""Run at repo root using uv run --frozen --project app/backend python -m scripts.harness."""

import argparse
import asyncio
import json
import sys
from pathlib import Path

from harness_versions import metadata as md

from . import reports, targets


async def check_releases(options, ids):
    from .audit import audit

    def incomplete(report):
        return any(
            item.state == "failed" or (options.test and item.state == "pending")
            for item in report.results
        )

    if not options.all:
        report = await audit(
            options.output, options.test, options.platform, options.cache, ids=ids
        )
        return int(incomplete(report))
    platform = options.platform or md.system()
    failed = False
    for h in ids:
        path = Path(h) / f"{platform}.json"
        try:
            report = await audit(
                options.output / path,
                options.test,
                platform,
                options.cache / path if options.cache else None,
                ids=(h,),
            )
            failed |= incomplete(report)
        except Exception as exc:  # noqa: BLE001 - isolate one failed target
            print(h, reports.reason(exc), file=sys.stderr)
            failed = True
    return int(failed)


def main(args=None):
    parser = argparse.ArgumentParser(description="CurioTree 维护端版本核对与逐次审核")
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("matrix", help="按注册目录和平台列出 CI 任务")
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
    verify = commands.add_parser(
        "verify-release", help="以公钥核对签发结果、首版副本和已审草稿"
    )
    verify.add_argument("proposal", type=Path)
    verify.add_argument("--sha256", required=True)
    verify.add_argument(
        "--online", action="store_true", help="另核对公开清单，不下载程序"
    )
    rotate = commands.add_parser("rotate", help="离线轮换签名密钥，不修改清单")
    rotate.add_argument("--keys", required=True, type=Path)
    for cmd in (probe, summary, listing, draft):
        family = cmd.add_mutually_exclusive_group()
        family.add_argument("--harness", choices=targets.BUILTINS.ids)
        if cmd is not draft:
            family.add_argument("--all", action="store_true", help="检查所有已注册程序")
        for legacy in ("antigravity", "dsh"):
            if targets.BUILTINS.get(legacy):
                family.add_argument(
                    "--" + legacy,
                    action="store_const",
                    dest="harness",
                    const=legacy,
                    help=argparse.SUPPRESS,
                )
    options = parser.parse_args(args)
    if options.action == "matrix":
        print(json.dumps(reports.matrix(), separators=(",", ":")))
        return 0
    ids: tuple[str, ...] = ()
    if options.action in {"list", "audit", "summary", "draft"}:
        ids = (
            targets.BUILTINS.ids
            if getattr(options, "all", False)
            else (options.harness,)
            if options.harness
            else targets.members(targets.SHARED)
        )
    if options.action == "audit":
        return asyncio.run(check_releases(options, ids))
    if options.action == "summary":
        return int(reports.summarize(options.reports, options.output, ids=ids))
    if options.action == "list":
        failed = False
        for key in dict.fromkeys(
            targets.BUILTINS.require(h).release.catalog_id for h in ids
        ):
            try:
                base = reports.baseline(key)
            except (OSError, ValueError, reports.Fault) as exc:
                print(key, reports.reason(exc), file=sys.stderr)
                failed = True
                continue
            for h in ids:
                if targets.BUILTINS.require(h).release.catalog_id != key:
                    continue
                items = [r for r in base.signed.releases if r.harness == h]
                if not items:
                    print(h, "暂无已审核安装包")
                for release in items:
                    print(
                        md.digest(release.model_dump()),
                        release.platform,
                        release.harness,
                        {k: p.version for k, p in release.components().items()},
                    )
        return int(failed)
    from . import approve as approval

    if options.action == "draft":
        approval.draft(
            options.output,
            options.accept,
            options.withdraw,
            options.revoke,
            options.renew,
            ids=ids,
        )
    elif options.action == "rotate":
        approval.rotate(options.keys)
    elif options.action == "verify-release":
        asyncio.run(
            approval.verify_release(options.proposal, options.sha256, options.online)
        )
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
