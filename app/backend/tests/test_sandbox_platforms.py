"""Platform boundaries with synthetic targets. Operating system tests are separate."""

import asyncio
import hashlib
import json
from unittest.mock import AsyncMock

import httpx
import pytest

from db import Fault
from sandbox import bundled, macos, windows, windows_host
from sandbox.local_model import LocalModel
from sandbox.models import Installation


def test_windows_adapter_sources_match_application():
    for name in windows_host.SOURCES:
        assert windows_host.source(name)


def test_windows_source_archive_requires_install_manifest(tmp_path, monkeypatch):
    folder = tmp_path / "app/backend/src/sandbox"
    folder.mkdir(parents=True)
    monkeypatch.setattr(windows_host, "SOURCE_DIR", folder)
    name, other = windows_host.SOURCES
    path = folder / name
    path.write_bytes(b"original")
    with pytest.raises(ValueError):
        windows_host.source(name)

    manifest = tmp_path / ".local/windows/sandbox-sources.json"
    manifest.parent.mkdir(parents=True)
    digest = hashlib.sha256(b"original").hexdigest()
    manifest.write_text(json.dumps({name: digest, other: digest}))
    path.write_bytes(b"modified")
    with pytest.raises(ValueError):
        windows_host.source(name)
    path.write_bytes(b"original")
    assert windows_host.source(name) == "original"
    path.write_bytes(b"modified")
    with pytest.raises(ValueError):
        windows_host.source(name)


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com",
        "file:///tmp",
        "http://127.0.0.1/?server=x",
        "http://user@localhost",
        "http://localhost.example.com",
        "http://[::1]#x",
    ],
)
def test_windows_local_endpoint_is_not_a_general_proxy(tmp_path, url):
    with pytest.raises(Fault) as denied:
        LocalModel(url, tmp_path)
    assert denied.value.code == "OPENCODE_ENDPOINT"


async def test_windows_framed_client_ignores_proxy_headers_and_redirects(
    tmp_path, monkeypatch
):
    client = LocalModel("http://127.0.0.1:54321/v1/", tmp_path)
    writes = AsyncMock()
    monkeypatch.setattr(client, "write", writes)
    requests = []

    def upstream(request):
        requests.append(request)
        return httpx.Response(
            307, headers={"Location": "http://other.invalid"}, content=b"ignored"
        )

    original = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: original(transport=httpx.MockTransport(upstream), **kw),
    )
    target = client.prefix + "/chat/completions"

    async def send(method, path, body=b"{}"):
        frames = asyncio.Queue()
        frames.put_nowait(
            (
                f"{method} {path} HTTP/1.1\r\nHost: other.invalid\r\n"
                "Proxy-Authorization: invalid\r\nX-Forwarded-Host: other.invalid\r\n"
                "Authorization: Bearer synthetic\r\n"
                f"Content-Length: {len(body)}\r\n\r\n"
            ).encode()
        )
        frames.put_nowait(body)
        await client.forward(1, frames)

    try:
        await send("GET", target)
        await send("POST", "/chat/completions")
        await send("POST", target + "?target=bad")
        await send("POST", target, b"[]")
        assert not requests
        await send("POST", target)
        assert len(requests) == 1
        sent = requests[0]
        assert str(sent.url) == "http://127.0.0.1:54321/v1/chat/completions"
        assert not any(
            "proxy" in header or "forwarded" in header for header in sent.headers
        )
        assert sent.headers["Authorization"] == "Bearer synthetic"
        assert b"307" in writes.await_args_list[0].args[1]
    finally:
        await client.close()


def bundle(path, names):
    path.mkdir()
    records = {}
    for name in names:
        content = name.encode()
        (path / name).write_bytes(content)
        records[name] = {
            "sha256": hashlib.sha256(content).hexdigest(),
            "size": len(content),
        }
    (path / bundled.MANIFEST).write_text(json.dumps(records))
    return path


@pytest.mark.parametrize(
    "invalid", ["missing", "size", "contents", "publisher", "probe", "none"]
)
def test_signed_bundle_staged_before_publication(tmp_path, invalid):
    programs = ("Launcher", "Worker")
    source = bundle(tmp_path / "bundle", programs)
    destination = tmp_path / "data" / "sandbox-components" / "os"
    stages = []

    def check(folder):
        return bundled.matches(source, folder, programs) and invalid != "publisher"

    def exercise(folder):
        assert folder != source and folder != destination and not destination.exists()
        stages.append("checked")
        return invalid != "probe"

    if invalid == "missing":
        (source / "Worker").unlink()
    if invalid == "size":
        (source / "Worker").write_bytes(b"")
    if invalid == "contents":
        (source / "Worker").write_bytes(b"worker")

    def publish():
        bundled.install(source, destination, programs, check, exercise, Installation())

    if invalid == "none":
        publish()
        assert stages == ["checked"] and check(destination)
        (source / "Launcher").write_bytes(b"changed")
        with pytest.raises(Fault):
            publish()
        assert check(destination)
        return
    with pytest.raises(Fault) as result:
        publish()
    if invalid == "probe":
        assert result.value.code == "INSTALL_CHECK_FAILED" and stages
    else:
        assert result.value.code == "INSTALL_INTEGRITY" and not stages
    assert not destination.exists()


def test_macos_missing_or_incompatible_preserves_selected_binary(tmp_path, monkeypatch):
    from sandbox import policy

    selected = tmp_path / "user-cli"
    selected.write_bytes(b"existing")
    bundle_path = tmp_path / "bundle"
    monkeypatch.setattr(macos, "BUNDLE", bundle_path)
    assert macos.probe(tmp_path).reason == "PROGRAM_INCOMPATIBLE"
    bundle(bundle_path, macos.PROGRAMS)
    monkeypatch.setattr(
        macos,
        "verify",
        lambda folder: bundled.matches(bundle_path, folder, macos.PROGRAMS),
    )
    monkeypatch.setattr(
        macos, "exercise", lambda directory, root, binary=None: binary is None
    )
    service = policy.Sandbox(tmp_path)
    service.platform = "macos"
    target = service.register("opencode")
    asyncio.run(target.select(selected))
    assert target.incompatible == "PROGRAM_INCOMPATIBLE"
    assert not target.lan_allowed and target.plan.mode == "direct"
    assert target.binary == selected and selected.read_bytes() == b"existing"
    assert not macos.helper(tmp_path).exists()


def test_windows_release_one_click_and_bad_signature_do_not_replace(
    tmp_path, monkeypatch
):
    source = bundle(tmp_path / "bundle", windows_host.PROGRAMS)
    monkeypatch.setattr(windows, "BUNDLE", source)
    monkeypatch.setattr(windows_host, "verify_host", lambda folder: True)
    monkeypatch.setattr(windows_host, "exercise", AsyncMock(return_value=True))
    progress = Installation()
    windows.configure(tmp_path, progress)
    assert windows.components(tmp_path) == windows.helper(tmp_path)
    assert progress.stage == "installing"
    monkeypatch.setattr(windows_host, "verify_host", lambda folder: False)
    with pytest.raises(Fault) as failure:
        windows.configure(tmp_path, progress)
    assert failure.value.code == "INSTALL_INTEGRITY"
    assert (
        windows.helper(tmp_path) / "LocalModel.exe"
    ).read_bytes() == b"LocalModel.exe"


@pytest.mark.parametrize("output", [b"", b"CT-SANDBOX\n", b"CT-SANDBOX\ninvalid\n"])
def test_unconfirmed_mac_startup_does_not_permit_direct_execution(
    tmp_path, monkeypatch, output
):
    from types import SimpleNamespace

    monkeypatch.setattr(
        macos.subprocess,
        "run",
        lambda *a, **kw: SimpleNamespace(returncode=1, stdout=output),
    )
    with pytest.raises(Fault) as rejected:
        macos.exercise(tmp_path, tmp_path, tmp_path / "user-cli")
    assert rejected.value.code == "OPENCODE_ISOLATION"
