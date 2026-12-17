"""CX-01, CX-06/07. No external network, packages or accounts required."""

import asyncio
import base64
import errno
import hashlib
import io
import os
import tarfile
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from version_samples import Samples

from codex_programs.artifacts import extract
from codex_programs.discovery import Program
from codex_programs.manager import Programs
from codex_programs.models import Installation, Source, Target
from codex_programs.routes import Connection
from db import Fault
from harness_versions import download
from harness_versions import files as artifacts
from harness_versions import metadata as md
from harness_versions import staging as installer

OFFICIAL = "registry.npmjs.org"
MIRROR = "registry.npmmirror.com"
BODY = b"curiotree-verified" * 5000


def artifact(content=BODY, target: Target = "cli"):
    digest = base64.b64encode(hashlib.sha512(content).digest()).decode()
    package = md.Package(
        version="1.0.0",
        size=len(content),
        checksum=digest,
        entry=hashlib.sha256(content).hexdigest(),
        origin="npm",
        mirror=True,
    )
    return artifacts.Artifact(target, package, md.system())


def use_packages(monkeypatch, tmp_path, cli, adapter=None):
    samples = Samples(monkeypatch, tmp_path)
    release = samples.initial[0]
    release.program = cli.package
    if adapter:
        release.adapter = adapter.package
    md.EMBEDDED.write_bytes(samples.signed([release]))


class Stream(httpx.AsyncByteStream):
    def __init__(self, data, finish=None):
        self.data = data
        self.finish = finish

    async def __aiter__(self):
        yield self.data
        if self.finish:
            await self.finish()


async def transfer(handler, source: Source = "auto", prefix=b"", progress=None):
    progress = progress or Installation(total=len(BODY))
    stream = io.BytesIO(prefix)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        await download.download(client, artifact(), stream, source, progress)
    assert stream.getvalue() == BODY and progress.downloaded == len(BODY)
    return progress


@pytest.mark.parametrize("source", ["auto", "official", "domestic_first"])
async def test_initial_source_and_verified_cache(source):
    calls = []

    def handler(req):
        calls.append(req.url.host)
        return httpx.Response(200, content=BODY)

    expected = OFFICIAL if source != "domestic_first" else MIRROR
    await transfer(handler, source)
    assert calls == [expected]
    cached = await transfer(handler, source, BODY)
    assert cached.source == "cache" and calls == [expected]


async def test_slow_official_compares_identical_ranges_and_continues_verified_prefix(
    monkeypatch,
):
    calls = []

    def handler(req):
        calls.append((req.url.host, req.headers.get("range")))
        if len(calls) == 1:
            return httpx.Response(200, stream=Stream(BODY[:512]))
        if req.headers.get("range") == "bytes=0-65535":
            if req.url.host == OFFICIAL:
                raise httpx.ReadTimeout("slow")
            return httpx.Response(
                206,
                headers={"Content-Range": f"bytes 0-65535/{len(BODY)}"},
                content=BODY[:65536],
            )
        assert req.url.host == MIRROR
        assert req.headers["range"] == f"bytes=512-{len(BODY) - 1}"
        return httpx.Response(
            206,
            headers={"Content-Range": f"bytes 512-{len(BODY) - 1}/{len(BODY)}"},
            content=BODY[512:],
        )

    monkeypatch.setattr(download, "SLOW_WINDOW", 0)
    monkeypatch.setattr(download, "SLOW_RATE", 10**15)
    progress = await transfer(handler)
    assert progress.source == "domestic"
    assert len(calls) == 4
    assert {host for host, _ in calls[1:3]} == {MIRROR, OFFICIAL}


@pytest.mark.parametrize("source", ["auto", "domestic_first"])
async def test_unavailable_mirror_falls_back_to_official(source):
    calls = []

    def handler(req):
        calls.append(req.url.host)
        if req.url.host == MIRROR:
            return httpx.Response(404)
        if len(calls) == 1:
            raise httpx.ReadTimeout("lost")
        return httpx.Response(200, content=BODY)

    progress = await transfer(handler, source)
    assert MIRROR in calls and calls[-1] == OFFICIAL and progress.source == "official"


@pytest.mark.parametrize("mode", ["ignore", "reject", "wrong", "valid"])
async def test_range_fallback_never_counts_retransmitted_bytes(mode):
    calls = []
    offset = 456

    def handler(req):
        calls.append(req.headers.get("range"))
        if len(calls) == 1:
            assert calls[0] == f"bytes={offset}-{len(BODY) - 1}"
            if mode == "reject":
                return httpx.Response(416)
            if mode == "wrong":
                return httpx.Response(
                    206, headers={"Content-Range": "bytes 1-4/10"}, content=b"bad"
                )
            if mode == "valid":
                return httpx.Response(
                    206,
                    headers={
                        "Content-Range": f"bytes {offset}-{len(BODY) - 1}/{len(BODY)}"
                    },
                    content=BODY[offset:],
                )
        return httpx.Response(200, content=BODY)

    await transfer(handler, "official", BODY[:offset])
    if mode == "reject":
        assert calls[-1] is None


async def test_restricted_redirect_and_damaged_cache():
    calls = []

    def handler(req):
        calls.append(req.url.host)
        if len(calls) == 1:
            return httpx.Response(
                302, headers={"Location": "https://cdn.npmmirror.com/wrong"}
            )
        return httpx.Response(200, content=BODY)

    await transfer(handler, "official", b"X" * len(BODY))
    assert calls == [OFFICIAL, OFFICIAL]

    def broken(req):
        return httpx.Response(200, content=b"X" * len(BODY))

    stream = io.BytesIO()
    async with httpx.AsyncClient(transport=httpx.MockTransport(broken)) as client:
        with pytest.raises(Fault, match="INSTALL_INTEGRITY"):
            await download.download(client, artifact(), stream, "auto", Installation())
        assert stream.getvalue() == b""


async def test_cancel_keeps_prefix_reopens_and_resumes_after_restart(
    tmp_path, monkeypatch
):
    paused = asyncio.Event()
    item = artifact()
    use_packages(monkeypatch, tmp_path, item)

    async def wait():
        paused.set()
        await asyncio.Event().wait()

    def handler(req):
        if req.headers.get("range"):
            assert req.headers["range"] == f"bytes=1000-{len(BODY) - 1}"
            return httpx.Response(
                206,
                headers={"Content-Range": f"bytes 1000-{len(BODY) - 1}/{len(BODY)}"},
                content=BODY[1000:],
            )
        return httpx.Response(200, stream=Stream(BODY[:1000], wait))

    service = Programs(tmp_path)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with artifacts.open_cache(service.root, item) as stream:
            task = asyncio.create_task(
                download.download(client, item, stream, "auto", service.progress)
            )
            await asyncio.wait_for(paused.wait(), 2)
            assert service.progress.downloaded == 1000 and service.progress.cancellable
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        restarted = Programs(tmp_path)
        restarted.restore_progress()
        assert (
            restarted.progress.stage == "cancelled"
            and restarted.progress.downloaded == 1000
        )
        with artifacts.open_cache(restarted.root, item) as stream:
            await download.download(client, item, stream, "auto", restarted.progress)
            assert item.valid(stream)


async def test_single_task_cancellation_id_and_no_scheduler_lock_during_download(
    tmp_path, monkeypatch
):
    service = Programs(tmp_path)
    check = AsyncMock()
    monkeypatch.setattr(service, "check", check)
    jobs = SimpleNamespace(
        stopping=False,
        busy=lambda h: False,
        gate=asyncio.Lock(),
        provider=SimpleNamespace(selection=service.selection),
    )
    page = Connection(service, jobs, SimpleNamespace(state="idle"), AsyncMock())
    start = asyncio.Event()
    sources = []

    @asynccontextmanager
    async def waiting(folder, catalog, release, packages, source, progress):
        assert packages == ["cli", "adapter"]
        progress.cancellable = True
        progress.stage = "downloading"
        sources.append(source)
        start.set()
        await asyncio.Event().wait()
        yield {}

    monkeypatch.setattr(installer, "staged", waiting)
    first, second = await asyncio.gather(page.install("cli"), page.install("cli"))
    assert first.installation.task_id == second.installation.task_id
    await asyncio.wait_for(start.wait(), 2)
    assert not jobs.gate.locked()
    service.source("official")
    await page.cancel("stale")
    assert page.running and sources == ["auto"]
    await page.cancel(first.installation.task_id)
    assert not page.running and service.progress.stage == "cancelled"
    start.clear()
    third = await page.install("cli")
    await asyncio.wait_for(start.wait(), 2)
    await page.cancel(first.installation.task_id)
    assert third.installation.task_id != first.installation.task_id and page.running
    assert sources == ["auto", "official"]
    await page.close()


def archive(names: list[str]):
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w:gz") as out:
        for name in names:
            entry = tarfile.TarInfo(name)
            entry.size = 4
            entry.mode = 0o755
            out.addfile(entry, io.BytesIO(b"stub"))
    return data.getvalue()


async def test_failed_post_install_check_does_not_publish_or_delete_old_release(
    tmp_path, monkeypatch
):
    samples = Samples(monkeypatch, tmp_path)
    service = Programs(tmp_path)
    old = service.root / "releases" / "old"
    old.mkdir(parents=True)
    release = samples.initial[0]
    samples.cache(service.root, release)
    with pytest.raises(Fault, match="INSTALL_CHECK_FAILED"):
        async with installer.staged(
            service.root,
            service.catalog,
            release,
            ["adapter"],
            "official",
            service.progress,
        ):
            raise Fault("INSTALL_CHECK_FAILED", 503)

    assert list(old.parent.iterdir()) == [old] and not service.settings.exists()


def test_no_paths_outside_archive_and_cache(tmp_path):
    for name in (
        "package/../run",
        "/tmp/not-used",
        "package/c:/run",
        r"package/sub\..\run",
    ):
        with pytest.raises(Fault, match="INSTALL_INTEGRITY"):
            extract(io.BytesIO(archive([name])), tmp_path / os.urandom(6).hex())
    assert not (tmp_path / "run").exists()
    if os.name != "nt":
        victim = tmp_path / "important"
        victim.write_bytes(BODY)
        malicious = artifacts.cache_file(tmp_path, artifact())
        malicious.parent.mkdir()
        malicious.symlink_to(victim)
        with pytest.raises(Fault):
            artifacts.open_cache(tmp_path, artifact())
        assert victim.read_bytes() == BODY
    assert installer.failure_code(OSError(errno.ENOSPC, "disk full")) == "INSTALL_SPACE"
    assert installer.failure_code(PermissionError()) == "INSTALL_PERMISSION"


@pytest.mark.parametrize("appears", ["preflight", "downloading", "never"])
async def test_install_recheck_reconciles_before_releasing_gate(
    tmp_path, monkeypatch, appears
):
    service = Programs(tmp_path)
    jobs = SimpleNamespace(
        stopping=False,
        busy=lambda h: False,
        gate=asyncio.Lock(),
        provider=SimpleNamespace(selection=service.selection),
    )
    calls = []

    async def check():
        calls.append("check")
        if appears == "preflight" or (
            appears == "downloading" and calls.count("check") == 2
        ):
            service.revision += 1
            service.candidates["a"] = Program(tmp_path, tmp_path, "path", "1", "test")

    async def reconcile():
        assert jobs.gate.locked()
        calls.append("reconcile")

    @asynccontextmanager
    async def staged(root, catalog, release, packages, source, progress):
        assert not jobs.gate.locked()
        calls.append("staged")
        yield {}
        calls.append("committed")

    def publish(releases, checked):
        assert jobs.gate.locked()
        calls.append("publish")

    monkeypatch.setattr(service, "check", check)
    monkeypatch.setattr(service, "publish", publish)
    monkeypatch.setattr(installer, "staged", staged)
    monkeypatch.setattr(service, "validate", AsyncMock(return_value=(None, None)))
    page = Connection(service, jobs, SimpleNamespace(state="idle"), reconcile)
    await page.install("cli")
    await page.close()
    if appears == "preflight":
        assert calls == ["check", "reconcile"]
        assert (
            service.progress.stage == "failed"
            and service.progress.error == "PROGRAM_CHANGED"
        )
    elif appears == "downloading":
        assert calls == ["check", "staged", "check", "reconcile"]
        assert service.progress.stage == "failed"
        assert service.progress.error == "PROGRAM_CHANGED"
    else:
        assert calls == [
            "check",
            "staged",
            "check",
            "publish",
            "committed",
            "reconcile",
        ]
        assert service.progress.stage == "completed"


async def test_preparing_retains_remaining_adapter_prefix(tmp_path, monkeypatch):
    cli = artifact()
    adapter = artifact(BODY + b"adapter", "adapter")
    use_packages(monkeypatch, tmp_path, cli, adapter)
    service = Programs(tmp_path)
    with artifacts.open_cache(service.root, cli) as f:
        f.write(BODY)
    with artifacts.open_cache(service.root, adapter) as f:
        f.write(BODY[:1234])
    progress = service.prepare("cli", "new")
    assert progress.total == cli.size + adapter.size
    assert progress.downloaded == cli.size + 1234
    assert service.prepare("adapter", "component").downloaded == 1234
    restarted = Programs(tmp_path)
    restarted.restore_progress()
    resumed = restarted.progress
    assert resumed.stage == "cancelled" and resumed.target == "cli"
    assert resumed.total == progress.total and resumed.downloaded == progress.downloaded


def test_no_package_for_unknown_architecture(tmp_path, monkeypatch):
    monkeypatch.setattr(md, "system", lambda: "unsupported-arch")
    service = Programs(tmp_path)
    assert not service.state().installable
    with pytest.raises(Fault, match="INSTALL_UNSUPPORTED"):
        service.needed("cli")
    with pytest.raises(Fault, match="INSTALL_UNSUPPORTED"):
        service.needed("adapter")


async def test_mirror_slow_after_good_sample_resumes_official_without_losing_bytes(
    monkeypatch,
):
    calls = []

    def handler(req):
        calls.append((req.url.host, req.headers.get("range")))
        if req.headers.get("range") == "bytes=0-65535":
            if req.url.host == OFFICIAL:
                raise httpx.ReadTimeout("slow")
            return httpx.Response(200, content=BODY)
        if len(calls) == 1:
            return httpx.Response(200, stream=Stream(BODY[:560]))
        offset = 560 if req.url.host == MIRROR else 2400
        assert req.headers["Range"] == f"bytes={offset}-{len(BODY) - 1}"
        chunk = BODY[560:2400] if offset == 560 else BODY[2400:]
        return httpx.Response(
            206,
            headers={"Content-Range": f"bytes {offset}-{len(BODY) - 1}/{len(BODY)}"},
            stream=Stream(chunk),
        )

    monkeypatch.setattr(download, "SLOW_WINDOW", 0)
    monkeypatch.setattr(download, "SLOW_RATE", 10**15)
    progress = await transfer(handler)
    assert len(calls) == 5
    assert progress.source == "official" and not progress.restarted


@pytest.mark.parametrize("damage", ["length", "checksum"])
async def test_damaged_first_transfer_clears_bad_data_and_reports_restart(damage):
    calls = []

    def handler(req):
        calls.append(req.url.host)
        if len(calls) == 1:
            return httpx.Response(
                200, content=BODY + b"!" if damage == "length" else b"x" * len(BODY)
            )
        assert "range" not in req.headers
        return httpx.Response(200, content=BODY)

    progress = await transfer(handler, "domestic_first")
    assert calls == [MIRROR, OFFICIAL]
    assert progress.restarted and progress.downloaded == len(BODY)


async def test_late_slowdown_compares_routes_after_a_fast_initial_segment(monkeypatch):
    now = 0
    received = []
    segment = 10000

    def handler(req):
        nonlocal now
        start, end = map(int, req.headers["range"].removeprefix("bytes=").split("-"))
        if start and req.url.host == OFFICIAL:
            now = 8
        if req.url.host == MIRROR:
            received.append(start)
        return httpx.Response(
            206,
            headers={"Content-Range": f"bytes {start}-{end}/{len(BODY)}"},
            content=BODY[start : end + 1],
        )

    compare = AsyncMock(return_value="domestic")
    monkeypatch.setattr(download, "SEGMENT", segment)
    monkeypatch.setattr(download, "alternative", compare)
    monkeypatch.setattr(download, "time", SimpleNamespace(monotonic=lambda: now))
    progress = await transfer(handler)
    compare.assert_awaited_once()
    assert min(received) == segment * 2
    assert progress.source == "domestic"
