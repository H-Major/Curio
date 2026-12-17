"""HS-07, HS-08. No administrator requests, real installations or external downloads."""

import asyncio
import hashlib
import sys
from dataclasses import replace
from unittest.mock import AsyncMock

import httpx
import pytest

from db import Fault
from sandbox import debian, packages
from sandbox.models import Installation
from sandbox.policy import Sandbox

ARCHIVE = b"synthetic signed repository package"
linux = pytest.mark.skipif(
    sys.platform != "linux", reason="APT uses Linux file descriptors"
)
PACKAGE = debian.Package(
    "source.invalid",
    "/ubuntu/pool/main/b/bubblewrap/bubblewrap_1_arm64.deb",
    "pool/main/b/bubblewrap/bubblewrap_1_arm64.deb",
    "ubuntu-ports",
    "1",
    "arm64",
    len(ARCHIVE),
    hashlib.sha256(ARCHIVE).hexdigest(),
)


class Stream(httpx.AsyncByteStream):
    def __init__(self, payload, *, interrupt=False):
        self.payload = payload
        self.interrupt = interrupt

    async def __aiter__(self):
        yield self.payload
        if self.interrupt:
            raise httpx.ReadTimeout("slow mirror")


def mock_network(monkeypatch, handler):
    client = httpx.AsyncClient
    monkeypatch.setattr(
        debian.httpx,
        "AsyncClient",
        lambda **opts: client(transport=httpx.MockTransport(handler), **opts),
    )


@linux
async def test_domestic_resume_official_and_cache(monkeypatch, tmp_path):
    hosts = []

    def remote(request):
        hosts.append(request.url.host)
        assert "/ubuntu-ports/" in request.url.path
        if len(hosts) == 1:
            return httpx.Response(200, stream=Stream(ARCHIVE[:10], interrupt=True))
        assert request.headers["Range"] == "bytes=10-"
        if "edu.cn" in request.url.host:
            return httpx.Response(404)
        return httpx.Response(
            206,
            stream=Stream(ARCHIVE[10:]),
            headers={"Content-Range": f"bytes 10-{len(ARCHIVE) - 1}/{len(ARCHIVE)}"},
        )

    mock_network(monkeypatch, remote)
    progress = Installation()
    assert (
        await debian.download(PACKAGE, tmp_path, "domestic_first", progress) == ARCHIVE
    )
    assert hosts == ["mirrors.tuna.tsinghua.edu.cn"] * 2 + [
        "mirrors.ustc.edu.cn",
        "ports.ubuntu.com",
    ]
    assert progress.source == "official" and not progress.cancellable
    assert await debian.download(PACKAGE, tmp_path, "official", progress) == ARCHIVE
    assert progress.source == "cache" and len(hosts) == 4


@linux
async def test_untrusted_content_never_reaches_privileged_installer(
    monkeypatch, tmp_path
):
    service = Sandbox(tmp_path)
    service.platform = "linux"
    invoked = AsyncMock()
    monkeypatch.setattr(packages, "authorize", invoked)
    monkeypatch.setattr(packages, "manager", lambda: ("apt-get", "/usr/bin/apt-get"))
    monkeypatch.setattr(debian, "package", lambda: PACKAGE)
    seen = []

    def remote(request):
        seen.append(request.url.host)
        return httpx.Response(200, stream=Stream(b"x" * len(ARCHIVE)))

    mock_network(monkeypatch, remote)
    with pytest.raises(Fault) as err:
        await packages.install(service, "official", Installation())
    assert err.value.code == "INSTALL_INTEGRITY"
    assert seen == ["ports.ubuntu.com"]
    invoked.assert_not_awaited()


@linux
async def test_protected_package_proxy_rejects_other_targets(monkeypatch, tmp_path):
    def remote(request):
        assert not request.headers.get("Range")
        return httpx.Response(200, stream=Stream(ARCHIVE))

    mock_network(monkeypatch, remote)
    # A different version with the same digest still needs its own cache entry.
    await debian.download(
        replace(PACKAGE, version="old"), tmp_path, "official", Installation()
    )
    progress = Installation()
    async with debian.serve(PACKAGE, tmp_path, "official", progress) as proxy:
        assert progress.source != "cache"
        assert proxy.startswith(
            "Acquire::http::Proxy::source.invalid=http://127.0.0.1:"
        )
        port = int(proxy.rsplit(":", 1)[1])
        for path, status in [(PACKAGE.path, b"200 OK"), ("/other", b"404 Not Found")]:
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            writer.write(f"GET http://source.invalid{path} HTTP/1.1\r\n\r\n".encode())
            await writer.drain()
            result = await reader.read()
            writer.close()
            await writer.wait_closed()
            assert status in result and (ARCHIVE in result) == (path == PACKAGE.path)
    assert progress.stage == "installing"
    assert len(list((tmp_path / "sandbox-cache").glob("*.part"))) == 2


@pytest.mark.parametrize(
    ("distro", "arch", "repo"),
    [
        ("ubuntu", "amd64", "ubuntu"),
        ("ubuntu", "arm64", "ubuntu-ports"),
        ("debian", "arm64", "debian"),
    ],
)
def test_apt_source_matches_host_and_signed_index(monkeypatch, distro, arch, repo):
    pool = PACKAGE.pool.replace("arm64", arch)

    def query(args, **opts):
        if args[0].endswith("apt-get"):
            return f"'http://source.invalid/{repo}/{pool}' pkg 1 SHA512:test"
        return f"Architecture: {arch}\nSize: {len(ARCHIVE)}\nVersion: 1\nSHA256: {PACKAGE.digest}\nFilename: {pool}\n"

    monkeypatch.setattr(
        debian.platform, "freedesktop_os_release", lambda: {"ID": distro}
    )
    monkeypatch.setattr(debian.subprocess, "check_output", query)
    item = debian.package()
    assert item and item.repository == repo and item.arch == arch


@linux
async def test_download_does_not_follow_another_files_link(tmp_path, monkeypatch):
    import os

    def remote(request):
        return httpx.Response(200, stream=Stream(ARCHIVE))

    mock_network(monkeypatch, remote)
    await debian.download(PACKAGE, tmp_path, "official", Installation())
    (part,) = (tmp_path / "sandbox-cache").glob("*.part")
    part.unlink()
    private = tmp_path / "private"
    private.write_bytes(b"unchanged")
    os.link(private, part)
    with pytest.raises(Fault) as result:
        await debian.download(PACKAGE, tmp_path, "official", Installation())
    assert (
        result.value.code == "INSTALL_INTEGRITY"
        and private.read_bytes() == b"unchanged"
    )


@pytest.mark.parametrize(
    ("status", "expected"),
    [(126, "INSTALL_DENIED"), (127, "INSTALL_AUTH_UNAVAILABLE"), (1, "INSTALL_FAILED")],
)
async def test_package_manager_os_authorization(monkeypatch, status, expected):
    from types import SimpleNamespace

    invoked = AsyncMock(
        return_value=SimpleNamespace(wait=AsyncMock(return_value=status))
    )
    monkeypatch.setattr(packages.os, "geteuid", lambda: 1000, raising=False)
    monkeypatch.setattr(
        packages,
        "system_binary",
        lambda name: "/usr/bin/pkexec" if name == "pkexec" else None,
    )
    monkeypatch.setattr(packages, "wsl_distribution", lambda: None)
    monkeypatch.setattr(packages.asyncio, "create_subprocess_exec", invoked)
    progress = Installation()
    command = ["/usr/bin/apt-get", *packages.MANAGERS["apt-get"]]
    with pytest.raises(Fault) as error:
        await packages.authorize(command, progress)
    assert error.value.code == expected
    assert invoked.await_args is not None
    assert invoked.await_args.args == (
        "/usr/bin/pkexec",
        "--disable-internal-agent",
        *command,
    )
    assert invoked.await_args.kwargs["stdin"] == asyncio.subprocess.DEVNULL
    assert not progress.cancellable and progress.stage == "authorizing"
