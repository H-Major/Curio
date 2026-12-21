"""Unprivileged discovery and testing. This module has no signing or publishing step."""

import asyncio
import os
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import httpx

from harness_versions import metadata as md
from harness_versions import storage

from . import BACKEND, registry, targets, wheel_runner
from .reports import Report, Result, baseline, check, current, reason, revision

SIMULATED = (
    "test_api.py::test_model_validation_and_freeze",
    "test_api.py::test_stream_matches_displayed_bubble",
    "test_api.py::test_auxiliary_model_preference",
    "test_api.py::test_background_titles",
    "test_api.py::test_limits_and_summary_failure",
    "test_jobs.py::test_queue_freeze_and_running_cancel",
    "test_sandbox.py::test_no_downgrade_after_ambiguous_failure",
    "test_harness_versions.py",
)
NATIVE_OC = (
    "test_opencode_native.py::test_native_chat_and_failures",
    "test_opencode_native.py::test_native_restricted_tools",
    "test_opencode_native.py::test_native_policy_handover",
)


def execute(folder: Path, new: md.Release, result: Result):
    """Run in a disposable runner. No tokens from the host environment are inherited."""
    profile = targets.BUILTINS.require(new.harness).release.profile
    work = folder / "work"
    work.mkdir(mode=0o700)
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        in {
            "PATH",
            "PATHEXT",
            "SYSTEMROOT",
            "SYSTEMDRIVE",
            "COMSPEC",
            "LANG",
            "LC_ALL",
            "WINDIR",
        }
    }
    env.update(
        {
            k: str(work)
            for k in (
                "HOME",
                "USERPROFILE",
                "TEMP",
                "TMP",
                "TMPDIR",
                "APPDATA",
                "LOCALAPPDATA",
            )
        }
    )
    env.update(
        CODEX_HOME=str(work / "empty"),
        CURIOTREE_CANDIDATE=str(folder),
        PYTHONDONTWRITEBYTECODE="1",
        PYTHONUTF8="1",
    )
    tests = ["harness_exercise.py::test_candidate_roundtrip", *SIMULATED]
    isolated = sys.platform == "linux"
    first = not (folder / "current.json").exists()
    independent = (
        targets.BUILTINS.require(new.harness).release.catalog_id != targets.SHARED
    )
    for key, pkg in new.components().items():
        binary = storage.executable(folder / (pkg.key + ".files"), key)
        var = {
            "npm_pair": "CODEX_ACP" if key == "adapter" else "CODEX",
            "github_cli": "OPENCODE",
            "google_cli": "AGY",
            "wheel": "DSH",
        }[profile]
        env["CURIOTREE_TEST_" + var] = str(binary)
    if profile == "wheel":
        env["CURIOTREE_DSH_TEST_PROGRAM"] = env["CURIOTREE_TEST_DSH"]
        env["CURIOTREE_DSH_TEST_VERSION"] = new.program.version
        tests = [
            "harness_exercise.py::test_wheel_roundtrip",
            "test_dsh_native.py",
            "test_dsh_versions.py",
            "test_dsh.py",
            *SIMULATED,
        ]
    elif profile == "google_cli":
        tests[0] = "harness_exercise.py::test_antigravity_roundtrip"
        tests.extend(
            [
                "test_antigravity_native.py",
                "test_antigravity_versions.py",
                "test_antigravity.py",
            ]
        )
    elif profile == "github_cli":
        tests.extend(NATIVE_OC)
    elif profile == "npm_pair" and (isolated or first or independent):
        # First issues have no previous package for the legacy two-version test.
        # They must still run a genuine CLI/ACP exchange before reporting native evidence.
        tests.append("harness_exercise.py::test_candidate_codex_stream")
    if profile in {"npm_pair", "github_cli"} and (first or independent):
        tests[0] = "harness_exercise.py::test_managed_roundtrip"
    else:
        tests.append("harness_exercise.py::test_managed_roundtrip")
    options = []
    if profile == "wheel":
        if not isolated or not shutil.which("bwrap"):
            result.error = "缺少账号版候选隔离环境，未执行程序"
            return
        env["PATH"] = "/usr/bin:/bin"
        options = wheel_runner.sandbox(folder, work)
    elif isolated:
        if not shutil.which("bwrap"):
            result.error = "缺少 Bubblewrap，未执行候选程序"
            return
        options = [
            "bwrap",
            "--unshare-net",
            "--die-with-parent",
            "--ro-bind",
            "/",
            "/",
            "--bind",
            str(work),
            str(work),
            "--dev",
            "/dev",
            "--proc",
            "/proc",
        ]
        for sub in (
            ".codex",
            ".dsh",
            ".gemini",
            ".config",
            ".ssh",
            ".local/state",
            ".aws",
            ".gnupg",
        ):
            path = Path.home() / sub
            if path.is_dir():
                options.extend(["--tmpfs", str(path)])
    cases = run_suite(tests, work / "suite.xml", env, options)
    if cases is None:
        result.error = "真实程序、系统沙箱或模拟测试有跳过项，保留原推荐"
        return
    count = len(cases)
    if profile == "wheel":
        result.isolation = wheel_runner.accounts(folder, new, run_suite)
        count += len(result.isolation.cases)
    result.evidence["native"] = (
        "真实 CLI 与 ACP、原生只读配置、回环流式回答"
        if (isolated or first or independent) and profile == "npm_pair"
        else "真实 CLI 与 ACP 启动和协议握手，流式回答仅模拟"
        if profile == "npm_pair"
        else "真实 CLI、管理认证、ACP、系统沙箱、回环问答与工具限制"
    )
    result.evidence["integration"] = (
        f"共 {count} 项通过。模型列表、流式、取消、标题、摘要和权限使用模拟服务"
    )
    result.evidence["restore"] = "真实包安装、升级、重启读取与恢复旧组合"
    if profile == "wheel":
        result.evidence["native"] = (
            "真实运行时、ACP、账号版隔离。合成上游验证两种协议、双用户、撤权和同轮读搜"
        )
    if profile == "google_cli":
        result.evidence["native"] = (
            "真实 agy ACP、受限工具、模拟 Gemini 回环服务、示例附件和搜索"
        )
    if first:
        result.evidence["restore"] = (
            "首次实包安装、重启与解除绑定后恢复，无旧组合可回退。版本切换另用测试清单验证"
        )
    result.state = "passed"


def run_suite(tests, junit, env, options):
    args = [
        *options,
        *(["--"] if options else []),
        sys.executable,
        "-m",
        "pytest",
        "-q",
        "-p",
        "no:cacheprovider",
        f"--junitxml={junit}",
        *("tests/" + test for test in tests),
    ]
    proc = subprocess.run(
        args,
        check=False,
        cwd=BACKEND,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=1200,
    )
    check(junit.is_file(), "audit: native test process did not produce a result")
    cases = ET.parse(junit).findall(".//testcase")
    check(len(cases) >= len(tests), "audit: incomplete test collection")
    failures = [
        c for c in cases if c.find("failure") is not None or c.find("error") is not None
    ]
    if failures:
        failed = str(failures[0].get("name")).split("[")[0]
        raise ValueError(
            "audit: test failed " + (failed if failed.isidentifier() else "native")
        )
    check(proc.returncode == 0, "audit: tests failed")
    if any(c.find("skipped") is not None for c in cases):
        return None
    return [c.get("name", "") for c in cases]


async def assess(client, base, platform, result, run_tests, reuse, checkpoint):
    spec = targets.BUILTINS.require(result.harness)
    old = current(base, platform, result.harness)
    if not registry.supports(spec, platform):
        result.state = "unsupported"
        result.error = "此平台无受支持的程序包"
        return
    versions, package = await registry.discover(client, spec, platform)
    result.versions = versions
    checkpoint("已获取候选版本")
    for key, version in versions.items():
        check((key, version) not in base.signed.denied(), "audit: revoked version")
    if old:
        for key, pkg in old.components().items():
            check(
                md.program_version(versions[key]) >= md.program_version(pkg.version),
                "audit: upstream is older",
            )
        if versions == {k: p.version for k, p in old.components().items()}:
            if package:
                check(
                    package.key == old.program.key
                    and package.build == old.program.build
                    and package.size == old.program.size,
                    "audit: same version changed in place",
                )
            result.state = "unchanged"
            return
    if not run_tests:
        result.error = "仅检测，未执行程序"
        return
    with tempfile.TemporaryDirectory(prefix="curiotree-candidate-") as directory:
        folder = Path(directory).resolve()
        new = await registry.candidate(
            client, spec, platform, old, versions, package, folder, result.warnings
        )
        result.release = new
        result.evidence["archives"] = (
            "官方摘要、长度、归档和程序入口已验证。只采用内容一致的镜像"
        )
        checkpoint("已核验候选归档")
        if reuse:
            try:
                previous = reuse.get(result.harness, base, int(time.time()))
            except ValueError:
                previous = None
            if new == previous:
                saved = next(x for x in reuse.results if x.harness == result.harness)
                from isolation.process import machine

                if not saved.isolation or saved.isolation.machine == machine():
                    result.state = "passed"
                    result.evidence = saved.evidence
                    result.isolation = saved.isolation
                    result.warnings.append("相同基线、平台、版本和摘要，复用有效测试")
                    return reuse.created
        if old:
            await registry.retrieve_previous(client, folder, old, result.warnings)
        for name, release in (("current", old), ("candidate", new)):
            if not release:
                continue
            (folder / (name + ".json")).write_text(
                release.model_dump_json(), encoding="utf-8"
            )
        checkpoint("开始验证安装、连接和恢复")
        await asyncio.to_thread(execute, folder, new, result)
        if result.state == "passed":
            result.verified(platform, base)


async def audit(
    output: Path,
    run_tests: bool,
    expected: str | None = None,
    cache: Path | None = None,
    *,
    ids: tuple[str, ...] | None = None,
):
    check(
        cache is None or output.resolve() != cache.resolve(),
        "测试缓存和本次报告不能共用同一文件",
    )
    ids = ids if ids is not None else targets.members(targets.SHARED)
    catalog_id = targets.group(ids)
    base = baseline(catalog_id)
    platform = md.system() if run_tests else expected or md.system()
    check(not expected or platform == expected, "运行器与声明平台不一致")
    report = Report(
        commit=revision(),
        platform=platform,
        app=md.application(),
        baseline=md.digest(base.model_dump()),
        created=int(time.time()),
        results=[],
    )
    reuse = None
    if cache and cache.is_file():
        try:
            reuse = Report.read(cache)
        except (OSError, ValueError):
            pass
    async with httpx.AsyncClient(timeout=30) as client:
        report.save(output)
        if not targets.catalog(catalog_id).bootstrap:
            try:
                report.sources = await registry.sources(client, base, platform, ids)
            except Exception as exc:  # noqa: BLE001 - keep discovering when probes fail
                report.sources = {"probe": reason(exc)}
        for h in ids:
            result = Result(harness=h)
            report.results.append(result)

            def checkpoint(stage: str, item=result):
                # An interrupted runner must still leave this candidate pending.
                report.save(output)
                print(item.harness, item.versions, stage, flush=True)

            try:
                reused_at = await assess(
                    client, base, platform, result, run_tests, reuse, checkpoint
                )
                if reused_at:
                    # A cache hit must never extend the original review deadline.
                    report.created = min(report.created, reused_at)
            except Exception as exc:  # noqa: BLE001 - export a sanitized failure for this harness
                result.state = "failed"
                result.error = reason(exc)
            report.save(output)
            print(h, result.versions, result.state, result.error or "", flush=True)
    if cache and run_tests:
        report.save(cache)
    return report
