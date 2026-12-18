"""Data-only verification artifacts. Never include programs, credentials or paths."""

import time
from pathlib import Path
from typing import Literal

from pydantic import Field

from contracts import Contract
from db import Fault
from harness_versions import metadata as md

PLATFORMS = (
    "linux-x64",
    "linux-arm64",
    "linux-x64-musl",
    "linux-arm64-musl",
    "darwin-x64",
    "darwin-arm64",
    "windows-x64",
    "windows-arm64",
)
HARNESSES: tuple[md.Harness, ...] = ("codex", "opencode")
MAX_AGE = 7 * 86400
Evidence = Literal["archives", "native", "integration", "restore"]
REQUIRED: set[Evidence] = {"archives", "native", "integration", "restore"}
State = Literal["passed", "failed", "pending", "unchanged"]


def check(ok, message: str):
    if not ok:
        raise ValueError(message)


def baseline(antigravity=False, dsh=False):
    if dsh and (path := md.EMBEDDED.with_name("dsh.json")).exists():
        return md.verify(
            path.read_bytes(), bytes.fromhex(md.PUBLIC.read_text().strip()), dsh=True
        )
    # Until the first Antigravity review, bind reports to the verified v1
    # baseline. No v1 releases or denials may be imported into the v2 list.
    use_v2 = antigravity and md.ANTIGRAVITY.exists()
    return md.verify(
        (md.ANTIGRAVITY if use_v2 else md.EMBEDDED).read_bytes(),
        bytes.fromhex(md.PUBLIC.read_text().strip()),
        antigravity=use_v2,
    )


def current(base: md.Envelope, platform: str, harness: md.Harness):
    return next(
        (
            r
            for r in base.signed.releases
            if r.platform == platform
            and r.harness == harness
            and r.supports(md.application())
            and not any(
                (k, p.version) in base.signed.denied()
                for k, p in r.components().items()
            )
        ),
        None,
    )


def reason(exc: Exception):
    # Never export command lines, signed URLs, arbitrary registry text or local paths.
    if isinstance(exc, Fault):
        return exc.code
    if type(exc) is ValueError and exc.args and str(exc).startswith("audit:"):
        return str(exc)[:160]
    return type(exc).__name__


class Result(Contract):
    harness: md.Harness
    state: State = "pending"
    versions: dict[md.Component, md.Version | md.DshVersion] = Field(
        default_factory=dict
    )
    release: md.Release | None = None
    evidence: dict[Evidence, str] = Field(default_factory=dict)
    error: str | None = None
    warnings: list[str] = Field(default_factory=list)

    def verified(self, platform: str, base: md.Envelope):
        check(
            self.state == "passed"
            and not self.error
            and REQUIRED == self.evidence.keys()
            and all(self.evidence.values()),
            "测试未全部通过",
        )
        release = self.release
        check(release is not None, "缺少已测试的文件")
        assert release is not None
        check(
            release.harness == self.harness
            and release.platform == platform
            and release.supports(md.application()),
            "版本、平台或应用不匹配",
        )
        check(
            self.versions == {k: p.version for k, p in release.components().items()},
            "组件和报告不一致",
        )
        old = current(base, platform, self.harness)
        if self.harness in ("antigravity", "dsh") and not old:
            check(
                release.app_from == md.application()
                and release.app_until == "1.0.0"
                and release.data_format == 1
                and (self.harness, release.program.version) not in base.signed.denied(),
                "首次推荐范围或版本无效",
            )
            return release
        check(
            old
            and self.versions != {k: p.version for k, p in old.components().items()},
            "不存在可升级的组合",
        )
        assert old is not None
        check(
            release.app_from == old.app_from
            and release.app_until == old.app_until
            and release.data_format == old.data_format,
            "兼容范围变化需要单独验证",
        )
        for key, package in release.components().items():
            previous = old.components()[key]
            check((key, package.version) not in base.signed.denied(), "包含已停用版本")
            check(
                md.program_version(package.version)
                >= md.program_version(previous.version),
                "不能自动降级",
            )
            if package.version == previous.version:
                check(
                    (package.entry, package.key, package.size)
                    == (previous.entry, previous.key, previous.size),
                    "同版本文件发生变化",
                )
        return release


class Report(Contract):
    platform: md.Platform
    app: md.Version
    baseline: md.Digest
    created: md.Number
    sources: dict[str, str] = Field(default_factory=dict)
    results: list[Result] = Field(max_length=2)

    def get(self, harness: md.Harness, base: md.Envelope, now: int):
        check(
            self.baseline == md.digest(base.model_dump())
            and self.app == md.application(),
            "报告基线已变化，请重新测试",
        )
        check(0 <= now - self.created <= MAX_AGE, "报告已过期或时间不正确")
        items = [r for r in self.results if r.harness == harness]
        check(len(items) == 1, "缺少报告或报告重复")
        return items[0].verified(self.platform, base)

    @classmethod
    def read(cls, path: Path):
        return cls.model_validate(md.strict_json(path.read_bytes()))

    def save(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.model_dump_json(indent=2) + "\n", encoding="utf-8")


def summarize(folder: Path, output: Path, *, antigravity=False, dsh=False):
    base = baseline(antigravity, dsh)
    now = int(time.time())
    days = (base.signed.expires - now) // 86400
    lines = [
        "## DeepSeek Harness 版本核对"
        if dsh
        else "## Antigravity 版本核对"
        if antigravity
        else "## Harness 版本核对",
        "",
        f"当前清单 {base.signed.revision}，剩余 {days} 天。"
        + ("**需要审核续期。**" if days <= 30 else ""),
        "",
        "只有通过验证的组合可提交人工审核。完整校验值和各步结果见 JSON 报告。",
        "",
        "| 平台 | 程序 | 发现的版本 | 结果 | 现有地址异常数 |",
        "| --- | --- | --- | --- | --- |",
    ]
    reports = {}
    failed = False
    duplicate = set()
    for path in folder.rglob("*.json"):
        if (
            not antigravity and "antigravity" in path.relative_to(folder).parts[:-1]
        ) or (not dsh and "dsh" in path.relative_to(folder).parts[:-1]):
            continue
        try:
            report = Report.read(path)
            check(report.baseline == md.digest(base.model_dump()), "基线不同")
            if report.platform in reports:
                duplicate.add(report.platform)
                failed = True
                continue
            reports[report.platform] = report
        except (ValueError, OSError):
            failed = True
    labels = {
        "passed": "通过，待审核",
        "failed": "未通过",
        "unchanged": "无新版",
        "pending": "未完成",
    }
    for platform in PLATFORMS:
        entry = reports.get(platform)
        missing = sum(v != "ok" for v in entry.sources.values()) if entry else None
        for h in ("dsh",) if dsh else ("antigravity",) if antigravity else HARNESSES:
            item = (
                next((r for r in entry.results if r.harness == h), None)
                if entry
                else None
            )
            versions = " / ".join(item.versions.values()) if item else ""
            status = labels[item.state] if item else "未测试，保留原推荐"
            if platform in duplicate:
                status = "报告重复，请重新测试"
            elif item and entry:
                try:
                    check(
                        entry.app == md.application()
                        and 0 <= now - entry.created <= MAX_AGE,
                        "报告过期",
                    )
                    if item.state == "passed":
                        entry.get(h, base, now)
                except ValueError:
                    status = "报告无效或过期，请重新测试"
                    failed = True
            if item and item.warnings:
                status += "（有提示）"
            if (
                (item and item.state == "failed")
                or missing
                or (
                    not platform.endswith("-musl")
                    and (not item or item.state == "pending")
                )
            ):
                failed = True
            lines.append(
                f"| {platform} | {h} | {versions} | {status} | {missing if missing is not None else '—'} |"
            )
    text = "\n".join(lines) + "\n"
    output.write_text(text, encoding="utf-8")
    print(text)
    return failed or days <= 30 or not reports
