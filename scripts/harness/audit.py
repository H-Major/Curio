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

from harness_versions import files, storage
from harness_versions import metadata as md

from . import BACKEND, registry
from .reports import HARNESSES, Report, Result, baseline, check, current, reason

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
    for key, pkg in new.components().items():
        binary = storage.executable(folder / (pkg.key + ".files"), key)
        var = {
            "cli": "CODEX",
            "adapter": "CODEX_ACP",
            "opencode": "OPENCODE",
            "antigravity": "AGY",
            "dsh": "DSH",
        }[key]
        env["CURIOTREE_TEST_" + var] = str(binary)
    if new.harness == "dsh":
        env["CURIOTREE_DSH_TEST_PROGRAM"] = env["CURIOTREE_TEST_DSH"]
        env["CURIOTREE_DSH_TEST_VERSION"] = new.program.version
        tests = [
            "test_dsh_native.py",
            "test_dsh_versions.py",
            "test_dsh.py",
            *SIMULATED,
        ]
    elif new.harness == "antigravity":
        tests[0] = "harness_exercise.py::test_antigravity_roundtrip"
        tests.extend(
            [
                "test_antigravity_native.py",
                "test_antigravity_versions.py",
                "test_antigravity.py",
            ]
        )
    elif new.harness == "opencode":
        tests.extend(NATIVE_OC)
    elif isolated:
        tests.append("harness_exercise.py::test_candidate_codex_stream")
    junit = work / "suite.xml"
    args = [
        sys.executable,
        "-m",
        "pytest",
        "-q",
        "-p",
        "no:cacheprovider",
        f"--junitxml={junit}",
        *("tests/" + test for test in tests),
    ]
    if isolated:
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
        args = [*options, "--", *args]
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
        result.error = "真实程序、系统沙箱或模拟测试有跳过项，保留原推荐"
        return
    result.evidence["native"] = (
        "真实 CLI 与 ACP、原生只读配置、回环流式回答"
        if isolated and new.harness == "codex"
        else "真实 CLI 与 ACP 启动和协议握手，流式回答仅模拟"
        if new.harness == "codex"
        else "真实 CLI、管理认证、ACP、系统沙箱、回环问答与工具限制"
    )
    result.evidence["integration"] = (
        f"共 {len(cases)} 项通过。模型列表、流式、取消、标题、摘要和权限使用模拟服务"
    )
    result.evidence["restore"] = "真实包安装、升级、重启读取与恢复旧组合"
    if new.harness == "dsh":
        result.evidence["native"] = (
            "真实运行时核对版本和 ACP，回环模拟两类接口并读取测试附件"
        )
        result.evidence["restore"] = (
            "真实程序重启恢复会话，安装、更新、恢复和停用使用独立测试清单"
        )
    if new.harness == "antigravity":
        result.evidence["native"] = (
            "真实 agy ACP、受限工具、模拟 Gemini 回环服务、示例附件和搜索"
        )
        if not (folder / "current.json").exists():
            result.evidence["restore"] = (
                "首次安装、重启验证、解除程序绑定和重新选择，模拟版本切换和回退"
            )
    result.state = "passed"


async def assess(client, base, platform, result, run_tests, reuse, checkpoint):
    if result.harness == "dsh":
        package = await registry.dsh_package(client, platform)
        result.versions = {"dsh": package.version}
        old = current(base, platform, "dsh")
        if old and package.version == old.program.version:
            check(
                package.key == old.program.key and package.size == old.program.size,
                "audit: wheel changed",
            )
            result.state = "unchanged"
            return
        if not run_tests:
            return
        check(
            ("dsh", package.version) not in base.signed.denied(),
            "audit: version revoked",
        )
        with tempfile.TemporaryDirectory(prefix="curiotree-dsh-audit-") as tmp:
            folder = Path(tmp)
            item = files.Artifact("dsh", package, platform)
            path = await registry.retrieve(client, folder, item)
            await registry.retrieve(client, folder, item, mirror=True)
            package = await asyncio.to_thread(registry.inspect_dsh, path, folder, item)
            result.evidence["archives"] = (
                "官方和国内镜像的 SHA-256、长度一致，已核对入口及辅助程序"
            )
            result.release = md.Release(
                platform=platform,
                harness="dsh",
                app_from=old.app_from if old else md.application(),
                app_until=old.app_until if old else "1.0.0",
                data_format=1,
                capability="dsh-acp-v1",
                program=package,
                adapter=None,
            )
            checkpoint("开始验证 dsh 运行时及模拟问答")
            await asyncio.to_thread(execute, folder, result.release, result)
            if result.state == "passed":
                result.verified(platform, base)
        return
    google = (
        await registry.google(client, platform)
        if result.harness == "antigravity"
        else None
    )
    versions = (
        {"antigravity": google.version}
        if google
        else await registry.latest(client, result.harness)
    )
    result.versions = versions
    checkpoint("已获取正式版信息")
    old = current(base, platform, result.harness)
    if google:
        check(
            ("antigravity", google.version) not in base.signed.denied(),
            "audit: revoked version",
        )
        if old and google.version == old.program.version:
            check(
                google.key == old.program.key
                and google.build == old.program.build
                and google.size == old.program.size,
                "audit: same version changed in place",
            )
    if not old and not google:
        result.error = "没有本平台可验证的旧组合，需补充人工测试"
        return
    for key, pkg in old.components().items() if old else ():
        check(
            md.semver(versions[key]) >= md.semver(pkg.version),
            "audit: upstream is older",
        )
        check(
            (key, versions[key]) not in base.signed.denied(), "audit: revoked version"
        )
    if old and versions == {k: p.version for k, p in old.components().items()}:
        result.state = "unchanged"
        return
    if not run_tests:
        result.error = "仅检测，未执行程序"
        return
    with tempfile.TemporaryDirectory(prefix="curiotree-candidate-") as directory:
        folder = Path(directory).resolve()
        if google:
            package = await registry.tested_package(
                client, folder, "antigravity", platform, google, result.warnings
            )
            new = md.Release(
                platform=platform,
                harness="antigravity",
                app_from=old.app_from if old else md.application(),
                app_until=old.app_until if old else "1.0.0",
                program=package,
                adapter=None,
                data_format=1,
                capability="antigravity-acp-v1",
            )
        else:
            new = await registry.inspect(client, old, versions, folder, result.warnings)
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
                result.state = "passed"
                result.evidence = saved.evidence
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
    antigravity=False,
    dsh=False,
):
    check(
        cache is None or output.resolve() != cache.resolve(),
        "测试缓存和本次报告不能共用同一文件",
    )
    base = baseline(antigravity, dsh)
    platform = md.system() if run_tests else expected or md.system()
    check(not expected or platform == expected, "运行器与声明平台不一致")
    report = Report(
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
        if (not antigravity and not dsh) or base.signed.format in (2, 3):
            report.sources = await registry.sources(client, base, platform)
        report.save(output)
        for h in ("dsh",) if dsh else ("antigravity",) if antigravity else HARNESSES:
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
