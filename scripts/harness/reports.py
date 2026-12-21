"""Data-only verification artifacts. Never include programs, credentials or paths."""

import subprocess
import time
from pathlib import Path
from typing import Literal

from pydantic import Field

from contracts import Contract
from db import Fault
from harness_versions import metadata as md

from . import ROOT, targets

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
RUNNERS = {
    "linux-x64": "ubuntu-24.04",
    "linux-arm64": "ubuntu-24.04-arm",
    "darwin-arm64": "macos-15",
    "darwin-x64": "macos-15-intel",
    "windows-x64": "windows-2025",
    "windows-arm64": "windows-11-arm",
    "linux-x64-musl": "ubuntu-24.04",
    "linux-arm64-musl": "ubuntu-24.04",
}


def matrix(directory=targets.BUILTINS):
    return {
        "include": [
            {
                "harness": h,
                "platform": platform,
                "runner": RUNNERS[platform],
                "native": not platform.endswith("-musl"),
            }
            for h in directory.ids
            for platform in PLATFORMS
        ]
    }


def revision() -> str:
    """Bind tests and cache reuse to the reviewed checkout, including local runs."""
    return subprocess.check_output(
        ["git", "rev-parse", "--verify", "HEAD"],
        cwd=ROOT,
        timeout=10,
        text=True,
    ).strip()


MAX_AGE = 7 * 86400
Evidence = Literal["archives", "native", "integration", "restore"]
REQUIRED: set[Evidence] = {"archives", "native", "integration", "restore"}
State = Literal["passed", "failed", "pending", "unchanged", "unsupported"]


def check(ok, message: str):
    if not ok:
        raise ValueError(message)


def baseline(catalog_id: str = targets.SHARED):
    selected = targets.catalog(catalog_id)
    if not selected.path.exists():
        check(
            selected.bootstrap,
            "已签清单缺失，请恢复后再审核",
        )
        selected = targets.catalog(targets.SHARED)
    base = selected.verify(selected.path.read_bytes())
    if selected.format == 3:
        check(
            selected.first.is_file() and not selected.first.is_symlink(),
            "请恢复首次签发的签名清单",
        )
    if selected.first.exists():
        first = selected.verify(selected.first.read_bytes())
        check(first.signed.revision == 1, "首次清单修订无效")
        base.successor(first)
    return base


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


WHEEL_CASES = frozenset(
    {
        "test_account_wheel_lifecycle[official]",
        "test_account_wheel_lifecycle[domestic]",
        "test_account_wheel_tools_and_integrity",
        "test_dsh_two_accounts_and_immediate_withdrawal",
        "test_two_independent_subscriptions_and_loopback_callbacks",
        "test_custom_shared_destination_keyed_and_anonymous[openai_chat]",
        "test_custom_shared_destination_keyed_and_anonymous[anthropic_messages]",
    }
)


class WheelEvidence(Contract):
    machine: Literal["wsl2", "linux"]
    release: md.Digest
    cases: list[str]

    def verify(self, release: md.Release):
        from account_programs.qualification import qualified_wheel

        check(
            self.release == md.digest(release.model_dump())
            and sorted(self.cases) == sorted(WHEEL_CASES)
            and release.platform == "linux-x64"
            and release.program.mirror
            and qualified_wheel(release.harness, release.program, self.machine),
            "实包与账号版隔离证据或运行资格不匹配",
        )


class Result(Contract):
    harness: md.Harness
    state: State = "pending"
    versions: dict[md.Component, md.Version | md.DshVersion] = Field(
        default_factory=dict
    )
    release: md.Release | None = None
    evidence: dict[Evidence, str] = Field(default_factory=dict)
    isolation: WheelEvidence | None = None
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
        if release.program.wheel:
            if not self.isolation:
                raise ValueError("缺少账号版实包隔离证据")
            self.isolation.verify(release)
        else:
            check(not self.isolation, "隔离证据与清单类别不匹配")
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
        if not old:
            check(
                release.app_from == md.application()
                and release.app_until == "1.0.0"
                and release.data_format == 1
                and all(
                    (k, p.version) not in base.signed.denied()
                    for k, p in release.components().items()
                ),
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
    commit: str = Field(pattern=r"^[0-9a-f]{40}$")

    platform: md.Platform
    app: md.Version
    baseline: md.Digest
    created: md.Number
    sources: dict[str, str] = Field(default_factory=dict)
    results: list[Result] = Field(max_length=256)

    def get(self, harness: md.Harness, base: md.Envelope, now: int):
        check(
            self.commit == revision()
            and self.baseline == md.digest(base.model_dump())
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


def summarize(folder: Path, output: Path, *, ids: tuple[str, ...] | None = None):
    """Compare the report set against the complete expected matrix, even on failures."""
    if ids is None:
        ids = targets.members(targets.SHARED)
    now = int(time.time())
    commit = revision()
    lines = [
        "## Harness 版本核对",
        "",
        f"提交 `{commit}`",
        "",
    ]
    failed = False
    bases = {}
    for key in dict.fromkeys(
        targets.BUILTINS.require(h).release.catalog_id for h in ids
    ):
        try:
            base = baseline(key)
            bases[key] = base
            if targets.catalog(key).bootstrap:
                lines.append(
                    f"- {key} 尚未签发，首次审核绑定共享清单修订 {base.signed.revision}。"
                )
                continue
            days = (base.signed.expires - now) // 86400
            lines.append(
                f"- {key} 清单修订 {base.signed.revision}，剩余 {days} 天。"
                + ("**需要审核续期。**" if days <= 30 else "")
            )
            failed |= days <= 30
        except (OSError, ValueError, Fault):
            failed = True
            lines.append(f"- {key} 清单缺失或验证失败，禁止审核。")
    lines.extend(
        [
            "",
            "只有通过验证的组合可提交人工审核。完整校验值和各步结果见 JSON 报告。",
            "",
            "| 平台 | 程序 | 发现的版本 | 结果 | 现有地址异常数 |",
            "| --- | --- | --- | --- | --- |",
        ]
    )
    reports = {}
    duplicate = set()
    for path in folder.rglob("*.json"):
        parts = path.relative_to(folder).parts
        if len(parts) > 1 and parts[0] in targets.BUILTINS.ids and parts[0] not in ids:
            continue
        try:
            report = Report.read(path)
            if len(parts) > 1 and parts[0] in targets.BUILTINS.ids:
                check(
                    parts == (parts[0], report.platform + ".json")
                    and [x.harness for x in report.results] == [parts[0]],
                    "报告路径不匹配",
                )
            for result in report.results:
                if result.harness not in ids:
                    continue
                pair = result.harness, report.platform
                if pair in reports:
                    duplicate.add(pair)
                    failed = True
                reports[pair] = report, result
        except (ValueError, OSError):
            failed = True
    labels = {
        "passed": "通过，待审核",
        "failed": "未通过",
        "unchanged": "无新版",
        "unsupported": "此平台无受支持的程序包",
        "pending": "未完成",
    }
    for h in ids:
        spec = targets.BUILTINS.require(h)
        base = bases.get(spec.release.catalog_id)
        for platform in PLATFORMS:
            entry, item = reports.get((h, platform), (None, None))
            missing = sum(v != "ok" for v in entry.sources.values()) if entry else None
            versions = " / ".join(item.versions.values()) if item else ""
            status = labels[item.state] if item else "未测试，保留原推荐"
            if (h, platform) in duplicate:
                status = "报告重复，请重新测试"
            elif item and entry:
                try:
                    check(
                        base
                        and entry.baseline == md.digest(base.model_dump())
                        and entry.commit == commit
                        and entry.app == md.application()
                        and 0 <= now - entry.created <= MAX_AGE,
                        "报告过期",
                    )
                    if item.state == "passed":
                        entry.get(h, base, now)
                        if item.isolation:
                            status += f"（账号隔离 {item.isolation.machine}）"
                    if item.state == "unsupported":
                        check(
                            spec.release.profile == "wheel"
                            and platform not in md.WHEEL_TAGS,
                            "未验证的平台",
                        )
                except ValueError:
                    status = "报告无效或过期，请重新测试"
                    failed = True
            if item and item.warnings:
                status += "（有提示）"
            if (
                not item
                or item.state == "failed"
                or missing
                or (not platform.endswith("-musl") and item.state == "pending")
            ):
                failed = True
            lines.append(
                f"| {platform} | {h} | {versions} | {status} | {missing if missing is not None else '—'} |"
            )
    text = "\n".join(lines) + "\n"
    output.write_text(text, encoding="utf-8")
    print(text)
    return failed or not reports
