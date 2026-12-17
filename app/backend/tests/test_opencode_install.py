"""Signed OpenCode archives, including the legacy GitHub layout. No real network."""

import hashlib
import io
import tarfile
import zipfile

import httpx
import pytest

from db import Fault
from harness_versions import download, files, staging
from harness_versions import metadata as md
from harness_versions.models import Installation
from opencode import installer, runtime


def archive(name):
    stream = io.BytesIO()
    data = b"test executable"
    if name.endswith(".zip"):
        with zipfile.ZipFile(stream, "w") as z:
            z.writestr(installer.EXE, data)
    else:
        with tarfile.open(fileobj=stream, mode="w:gz") as tar:
            item = tarfile.TarInfo("./" + installer.EXE)
            item.size = len(data)
            tar.addfile(item, io.BytesIO(data))
    return stream.getvalue()


def artifact(data, platform="linux-x64"):
    return files.Artifact(
        "opencode",
        md.Package(
            version="2.5.1",
            origin="github",
            size=len(data),
            checksum=hashlib.sha256(data).hexdigest(),
            mirror=False,
            entry=hashlib.sha256(b"test executable").hexdigest(),
        ),
        platform,
    )


@pytest.mark.parametrize("name", ["linux-x64.tar.gz", "darwin-arm64.zip"])
@pytest.mark.parametrize("partial", [False, True])
async def test_resume_and_verify(monkeypatch, tmp_path, name, partial):
    data = archive(name)
    item = artifact(data, name.split(".")[0])
    monkeypatch.setattr(installer, "archive_name", lambda: name)
    old = tmp_path / "bin" / installer.EXE
    old.parent.mkdir()
    old.write_bytes(b"original")
    calls = []

    def handler(request):
        assert request.url.host == "github.com" and str(request.url).endswith(
            "opencode-" + name
        )
        calls.append(request.headers.get("Range"))
        return httpx.Response(
            206 if partial else 200,
            headers={"Content-Range": f"bytes 10-{len(data) - 1}/{len(data)}"}
            if partial
            else {},
            content=data[10:] if partial else data,
        )

    with files.open_cache(tmp_path, item) as f:
        f.write(data[:10])
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await download.download(client, item, f, "auto", Installation())
        assert item.valid(f)
        staging.unpack(f, tmp_path / "new", item)
    assert calls == [f"bytes=10-{len(data) - 1}"]
    assert (tmp_path / "new" / installer.EXE).read_bytes() == b"test executable"
    assert old.read_bytes() == b"original"


@pytest.mark.parametrize("error", ["oversize", "partial", "redirect", "wrong-range"])
async def test_bad_request_does_not_execute_or_overwrite(monkeypatch, tmp_path, error):
    data = archive("linux-x64.tar.gz")
    item = artifact(data)
    stream = io.BytesIO(data[:5])
    offsets = []

    async def skip(*args):
        pass

    monkeypatch.setattr(download.asyncio, "sleep", skip)

    def handler(req):
        offsets.append(req.headers.get("range"))
        assert req.url.host == "github.com"
        if error == "redirect":
            return httpx.Response(
                302, headers={"Location": "https://untrusted.invalid/"}
            )
        if error == "partial":
            raise httpx.ReadTimeout("unavailable")
        if error == "wrong-range":
            return httpx.Response(
                206, headers={"Content-Range": "bytes 1-2/9"}, content=b"xx"
            )
        return httpx.Response(200, content=data + b"!")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(
            Fault,
            match="INSTALL_INTEGRITY" if error == "oversize" else "INSTALL_NETWORK",
        ):
            await download.download(client, item, stream, "auto", Installation())
    assert 1 <= len(offsets) <= 6
    assert stream.getvalue() == (b"" if error == "oversize" else data[:5])


def test_linux_npm_locator_never_executes_launcher(monkeypatch, tmp_path):
    monkeypatch.setattr(runtime.sys, "platform", "linux")
    monkeypatch.setattr(runtime, "archive_name", lambda: "linux-x64.tar.gz")
    modules = tmp_path / "node_modules"
    launcher = modules / "opencode-ai/bin/opencode.cjs"
    launcher.parent.mkdir(parents=True)
    launcher.write_text("#!/usr/bin/env node\nthrow Error()")
    launcher.chmod(0o700)
    assert runtime.locate(tmp_path, str(launcher)) is None
    binary = modules / "@opencode/cli-linux-x64/bin" / installer.EXE
    binary.parent.mkdir(parents=True)
    binary.write_bytes(b"\x7fELF")
    binary.chmod(0o700)
    assert runtime.locate(tmp_path, str(launcher)) == binary


async def test_segmented_download_writes_in_order_and_resumes_one_slice(monkeypatch):
    data = bytes(range(120))
    stream = io.BytesIO(data[:5])
    ranges = []
    monkeypatch.setattr(download, "SEGMENT", 16)

    def handler(request):
        start, end = map(
            int, request.headers["Range"].removeprefix("bytes=").split("-")
        )
        ranges.append((start, end))
        assert 5 <= start <= end < len(data)
        return httpx.Response(
            206,
            headers={"Content-Range": f"bytes {start}-{end}/{len(data)}"},
            content=data[start : start + 7 if start == 21 else end + 1],
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        await download.download(
            client, artifact(data), stream, "official", Installation()
        )
    assert stream.getvalue() == data
    assert (21, 36) in ranges and (28, 36) in ranges
    assert all(end - start < 16 for start, end in ranges)


@pytest.mark.parametrize("extra", ["package/bin", "package/other", "package/../unsafe"])
def test_npm_directory_records_are_not_files(tmp_path, extra):
    """The macOS/Windows npm archives list package/ and package/bin/."""
    binary = b"verified binary"
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w:gz") as tar:
        for name in ("package", extra):
            entry = tarfile.TarInfo(name)
            entry.type = tarfile.DIRTYPE
            tar.addfile(entry)
        exe = tarfile.TarInfo("package/bin/" + installer.EXE)
        exe.size = len(binary)
        tar.addfile(exe, io.BytesIO(binary))
    import base64

    pkg = md.Package(
        version="2.5.1",
        origin="npm",
        size=len(raw.getvalue()),
        entry=hashlib.sha256(binary).hexdigest(),
        checksum=base64.b64encode(hashlib.sha512(raw.getvalue()).digest()).decode(),
        mirror=True,
    )
    item = files.Artifact("opencode", pkg, md.system())
    folder = tmp_path / "new"
    if extra == "package/bin":
        staging.unpack(raw, folder, item)
        assert (folder / installer.EXE).read_bytes() == binary
    else:
        with pytest.raises(Fault, match="INSTALL_INTEGRITY"):
            staging.unpack(raw, folder, item)
        assert not (folder / installer.EXE).exists()


def test_existing_github_prefix_migrates_only_at_start(tmp_path):
    data = archive("linux-x64.tar.gz")
    item = artifact(data)
    old = tmp_path / "bin/2.5.1-linux-x64.tar.gz.part"
    old.parent.mkdir()
    old.write_bytes(data[:10])
    assert files.cached_bytes(tmp_path, item) == 10 and old.is_file()
    with files.open_cache(tmp_path, item) as stream:
        assert stream.read() == data[:10]
    assert not old.exists()
    assert files.cache_file(tmp_path, item).read_bytes() == data[:10]
