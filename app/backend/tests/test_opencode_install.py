"""Release verification and retry paths. No network or host installation required."""

import hashlib
import io
import tarfile
import zipfile
from contextlib import contextmanager

import httpx
import pytest

from db import Fault
from opencode import installer, runtime


def archive(name):
    stream = io.BytesIO()
    data = b"test executable"
    if name.endswith(".zip"):
        with zipfile.ZipFile(stream, "w") as z:
            z.writestr(installer.EXE, data)
            z.writestr("unrelated", b"ignored")
    else:
        with tarfile.open(fileobj=stream, mode="w:gz") as tar:
            item = tarfile.TarInfo("./" + installer.EXE)
            item.size = len(data)
            tar.addfile(item, io.BytesIO(data))
    return stream.getvalue()


@pytest.mark.parametrize("name", ["linux-x64.tar.gz", "darwin-arm64.zip"])
@pytest.mark.parametrize("partial", [False, True])
def test_resume_and_verify(monkeypatch, tmp_path, name, partial):
    data = archive(name)
    monkeypatch.setattr(installer, "archive_name", lambda: name)
    monkeypatch.setitem(
        installer.ARCHIVES, name, (len(data), hashlib.sha256(data).hexdigest())
    )
    dest = tmp_path / "bin" / installer.EXE
    dest.parent.mkdir()
    dest.write_bytes(b"original")
    package = dest.with_name(f"{installer.RELEASE}-{name}.part")
    package.write_bytes(data[:10])
    assert installer.progress(tmp_path) == (10, len(data))
    requests = []

    @contextmanager
    def stream(method, url, headers, **kwargs):
        requests.append(headers.get("Range"))
        assert requests[-1] == "bytes=10-"
        assert url.endswith("opencode-" + name)
        yield httpx.Response(
            206 if partial else 200,
            headers={"Content-Range": f"bytes 10-{len(data) - 1}/{len(data)}"}
            if partial
            else {},
            content=data[10:] if partial else data,
            request=httpx.Request(method, url),
        )

    monkeypatch.setattr(httpx, "stream", stream)
    if partial:
        package.write_bytes(b"x" * 10)
        with pytest.raises(Fault, match="OPENCODE_INSTALL"):
            installer.install(tmp_path)
        assert not package.exists()
        assert dest.read_bytes() == b"original"
        package.write_bytes(data[:10])
    assert installer.install(tmp_path) == dest
    assert dest.read_bytes() == b"test executable"
    assert list(dest.parent.iterdir()) == [dest]


def test_install_rejects_wrong_range(monkeypatch, tmp_path):
    package = tmp_path / "download.part"
    package.write_bytes(b"start")

    @contextmanager
    def stream(method, url, **kwargs):
        yield httpx.Response(
            206,
            headers={"Content-Range": "bytes 0-3/4"},
            content=b"oops",
            request=httpx.Request(method, url),
        )

    monkeypatch.setattr(httpx, "stream", stream)
    with pytest.raises(Fault, match="OPENCODE_INSTALL"):
        installer.download(package, "linux-x64.tar.gz")
    assert package.read_bytes() == b"start"


def test_resume_after_transient_network_error(monkeypatch, tmp_path):
    data = archive("linux-x64.tar.gz")
    name = "linux-test.tar.gz"
    package = tmp_path / "download.part"
    monkeypatch.setitem(
        installer.ARCHIVES, name, (len(data), hashlib.sha256(data).hexdigest())
    )
    offsets = []

    def receive(file, name, total, start):
        offsets.append(start)
        if not start:
            file.write_bytes(data[:10])
            raise httpx.ReadError("interrupted")
        with file.open("ab") as out:
            out.write(data[start:])

    monkeypatch.setattr(installer, "transfer", receive)
    installer.download(package, name)
    assert offsets == [0, 10]
    assert package.read_bytes() == data


def test_retry_is_bounded_and_keeps_partial_download(monkeypatch, tmp_path):
    package = tmp_path / "download.part"
    package.write_bytes(b"start")
    offsets = []

    def fail(file, name, total, start):
        offsets.append(start)
        raise httpx.ReadTimeout("unavailable")

    monkeypatch.setattr(installer, "transfer", fail)
    monkeypatch.setattr(installer.time, "sleep", lambda _: None)
    with pytest.raises(Fault, match="OPENCODE_INSTALL"):
        installer.download(package, "linux-x64.tar.gz")
    assert offsets == [5, 5, 5]
    assert package.read_bytes() == b"start"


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


def test_segmented_download_writes_in_order_and_resumes_one_slice(
    monkeypatch, tmp_path
):
    data = bytes(range(120))
    name = "linux-test.tar.gz"
    package = tmp_path / "download.part"
    package.write_bytes(data[:5])
    ranges = []
    monkeypatch.setattr(installer, "SEGMENT", 16)
    monkeypatch.setitem(
        installer.ARCHIVES, name, (len(data), hashlib.sha256(data).hexdigest())
    )

    @contextmanager
    def stream(method, url, headers, **kwargs):
        start, end = map(int, headers["Range"].removeprefix("bytes=").split("-"))
        ranges.append((start, end))
        assert 5 <= start <= end < len(data)
        yield httpx.Response(
            206,
            headers={"Content-Range": f"bytes {start}-{end}/{len(data)}"},
            content=data[start : start + 7 if start == 21 else end + 1],
            request=httpx.Request(method, url),
        )

    monkeypatch.setattr(httpx, "stream", stream)
    monkeypatch.setattr(httpx.Client, "stream", staticmethod(stream))
    installer.download(package, name)
    assert package.read_bytes() == data
    assert (21, 36) in ranges and (28, 36) in ranges
    assert all(end - start < 16 for start, end in ranges)
