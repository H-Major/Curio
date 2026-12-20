"""Exercise an approved two-version upgrade using only a temporary test root.

Prepare the seven one-file archives once on the test host. Use a fresh HOME,
a read-only archive directory and the reviewed Node on PATH for each run.
No supported installer can trust the transient test signer.
"""

import argparse
import asyncio
import base64
import hashlib
import os
import secrets
import stat
import tarfile
import time
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal
from unittest.mock import patch

import httpx
import pytest
from account_client import application, browser, call, initialize, login
from check_managed_offline import read
from check_managed_programs import check, install, verify
from version_samples import Samples

from account_programs import approved
from account_programs.qualification import LINUX_X64, SIGNED_X64
from codex_programs.paths import CLI, TRIPLE
from db import Fault
from harness_versions import metadata as md
from harness_versions.download import SEGMENT
from harness_versions.files import Artifact
from isolation.process import machine
from personal_credentials import Profile, Vault

NAMES = {
    "cli": f"package/vendor/{TRIPLE}/bin/{CLI}",
    "adapter": "package/dist/index.js",
    "opencode": "package/bin/opencode",
    "antigravity": "antigravity",
}
CAPABILITIES: dict[
    str, Literal["codex-acp-v1", "opencode-tools-v1", "antigravity-acp-v1"]
] = {
    "codex": "codex-acp-v1",
    "opencode": "opencode-tools-v1",
    "antigravity": "antigravity-acp-v1",
}


@dataclass(frozen=True)
class Entry:
    target: md.Component
    version: str
    digest: str

    @property
    def archive(self):
        return f"{self.target}-{self.version}.tgz"


def entries(h):
    first, second = sorted(
        (LINUX_X64[h], SIGNED_X64[h]), key=lambda spec: md.semver(spec[0])
    )
    assert first[2:] == second[2:] and first[0] != second[0]
    target = "cli" if h == "codex" else h
    yield Entry(target, first[0], first[1])
    yield Entry(target, second[0], second[1])
    if h == "codex":
        assert first[3] and first[4]
        yield Entry("adapter", first[3], first[4])


def pack(folder, sources):
    expected = {row.digest: row for h in CAPABILITIES for row in entries(h)}
    assert len(expected) == len(sources) == 7
    folder.mkdir(mode=0o700)
    for source in sources:
        fd = os.open(
            source.resolve(strict=True), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        )
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(fd)
            assert stat.S_ISREG(info.st_mode) and 0 < info.st_size <= 512 * 1024**2
            entry = expected.pop(hashlib.file_digest(stream, "sha256").hexdigest())
            stream.seek(0)
            member = tarfile.TarInfo(NAMES[entry.target])
            member.size = info.st_size
            member.mode = 0o500
            path = folder / entry.archive
            with tarfile.open(path, "x:gz", compresslevel=1) as tar:
                tar.addfile(member, stream)
            path.chmod(0o400)
            print(entry.archive, path.stat().st_size, flush=True)
    assert not expected


def package(archives, entry):
    """Check the exact contents before signing; never trust an archive name."""
    path = archives / entry.archive
    info = path.lstat()
    assert stat.S_ISREG(info.st_mode) and 0 < info.st_size <= 512 * 1024**2
    with path.open("rb") as stream:
        sha = hashlib.file_digest(stream, "sha512")
        stream.seek(0)
        with tarfile.open(fileobj=stream, mode="r:gz") as tar:
            member = tar.next()
            assert member and member.isfile() and not member.sparse
            assert member.name == NAMES[entry.target]
            assert 0 < member.size <= 512 * 1024**2
            payload = tar.extractfile(member)
            assert payload
            with payload:
                digest = hashlib.sha256()
                while chunk := payload.read(1024**2):
                    digest.update(chunk)
                assert digest.hexdigest() == entry.digest
            assert tar.next() is None
    google = entry.target == "antigravity"
    return md.Package(
        origin="google" if google else "npm",
        build="1234567890123456" if google else None,
        entry=entry.digest,
        checksum=sha.hexdigest() if google else base64.b64encode(sha.digest()).decode(),
        version=entry.version,
        size=info.st_size,
        mirror=False,
    )


def releases(archives, h):
    old, new, *acp = entries(h)
    adapter = package(archives, acp[0]) if acp else None
    result = []
    urls = {}
    for program in (old, new):
        release = md.Release(
            platform=md.system(),
            harness=h,
            app_from=md.application(),
            app_until="1.0.0",
            capability=CAPABILITIES[h],
            data_format=1,
            program=package(archives, program),
            adapter=adapter,
        )
        result.append(release)
        for part in (program, *acp):
            target = part.target
            item = Artifact(target, release.components()[target], release.platform)
            urls[httpx.URL(item.url("official"))] = archives / part.archive, item.size
    return result, urls


def transport(h, urls, update):
    catalog = httpx.URL(md.ANTIGRAVITY_URL if h == "antigravity" else md.CATALOG_URL)
    pending: dict[tuple[httpx.URL, str | None], bytes | tuple[Path, int, int, int]] = {
        (catalog, None): update
    }
    for url, (path, size) in urls.items():
        for first in range(0, size, SEGMENT):
            last = min(size, first + SEGMENT) - 1
            interval = f"bytes={first}-{last}" if size > SEGMENT else None
            pending[url, interval] = path, size, first, last

    async def serve(_transport, request):
        assert (
            request.method == "GET" and request.headers["accept-encoding"] == "identity"
        )
        assert not {"cookie", "authorization", "proxy-authorization"} & set(
            request.headers
        )
        interval = request.headers.get("range")
        content = pending.pop((request.url, interval))
        if request.url == catalog:
            assert isinstance(content, bytes)
            return httpx.Response(200, content=content)
        assert isinstance(content, tuple)
        path, size, first, last = content
        payload = await asyncio.to_thread(read, path, size, first, last)
        if interval is None:
            return httpx.Response(200, content=payload)
        return httpx.Response(
            206,
            headers={"content-range": f"bytes {first}-{last}/{size}"},
            content=payload,
        )

    return serve, pending


def seed(root, owner, h):
    vault = Vault(root / "state", owner)
    manifest = vault.list(h)
    if not manifest.enabled:
        manifest = vault.set_enabled(h, True, expected_revision=manifest.revision)
    secret = secrets.token_urlsafe(32)
    item = vault.create(
        h,
        Profile(alias="Fixture", kind="api_key", provider=h, purpose="api_key"),
        secret,
        expected_revision=manifest.revision,
    )
    expected = vault.list(h)

    def intact(view):
        assert view["user"]["id"] == owner
        reopened = Vault(root / "state", owner)
        assert reopened.list(h) == expected
        actual = reopened.reveal(
            h,
            item.connection_id,
            expected_revision=item.revision,
            identity_version=item.identity_version,
            remote=False,
            authorize=lambda record: record == item and owner == view["user"]["id"],
        )
        assert isinstance(actual, str) and secrets.compare_digest(actual, secret)

    return intact


def switch(client, view, h, status, action, password):
    if action == "update":
        status = check(
            client, view, h, "POST", "/versions/check", {"trigger": "manual"}
        )
        assert not status["check_error"]
    target = status[action]
    assert target and target["reversible"]
    if action == "rollback":
        assert target["download_size"] == 0
    result = check(
        client,
        view,
        h,
        "POST",
        "/versions/" + action,
        {"action_id": target["action_id"]},
    )
    start = confirmed = time.monotonic()
    while result["busy"]:
        now = time.monotonic()
        assert now - start < 800
        if now - confirmed > 220:
            refresh = call(client, view, "POST", "/auth/reauth", {"password": password})
            assert refresh.status_code == 200
            view = refresh.json()
            confirmed = now
        time.sleep(2)
        result = check(client, view, h, "GET", "/versions")
    job = result["installation"]
    assert job["operation"] == action
    assert job["stage"] == "completed" and not job["error"], job["error"]
    return result


def exercise(root, h, pair):
    codes = []
    password = secrets.token_urlsafe(32)
    with browser(application(root, display_setup=codes.append)) as client:
        owner = initialize(client, codes.pop(), password)["user"]["id"]
    intact = seed(root, owner, h)
    original = previous = updated = None
    for step in ("install", "update", "rollback", "uninstall", "restart"):
        app = application(root)
        with browser(app) as client:
            programs = app.state.gateway.programs
            view = login(client, "admin@example.org", password)
            intact(view)
            status = check(client, view, h, "GET", "/versions")
            if previous:
                assert verify(programs, h) == previous
                assert status["readiness"] == "ready" and approved(previous, machine())
            else:
                assert not programs.get(h) and not status["current"]
            if step == "install":
                result = install(client, view, h, password)
            elif step in ("update", "rollback"):
                result = switch(client, view, h, status, step, password)
            else:
                if step == "uninstall":
                    assert original and updated
                    check(
                        client,
                        view,
                        h,
                        "POST",
                        "/uninstall",
                        {"action_id": status["uninstall"]["action_id"]},
                    )
                    assert not programs.get(h)
                    for p in (original, updated):
                        assert not p.executable.exists() and not (
                            p.acp and p.acp.exists()
                        )
                    previous = None
                intact(view)
                print(h, step, "inactive, credentials intact", flush=True)
                continue
            actual = verify(programs, h)
            assert result["readiness"] == "ready" and approved(actual, machine())
            assert actual.version == pair[int(step == "update")].program.version
            if step == "install":
                original = actual
            elif step == "update":
                updated = actual
                assert (
                    original
                    and original.fingerprint != updated.fingerprint
                    and original.executable.is_file()
                )
            else:
                assert original == actual and updated and updated.executable.is_file()
            intact(view)
            previous = actual
            print(h, step, actual.version, "qualified, credentials intact", flush=True)


def run(folder, archives, h):
    pair, urls = releases(archives, h)
    production = bytes.fromhex(md.PUBLIC.read_text().strip())
    agy = h == "antigravity"
    with pytest.MonkeyPatch.context() as change:
        change.setenv("CURIOTREE_VAULT_KEY_FILE", str(folder / "master.json"))
        signer = Samples(change, folder)
        assert signer.public != production
        embedded = signer.signed([pair[0]], antigravity=agy)
        update = signer.signed([pair[1]], revision=2, antigravity=agy)
        for blob in (embedded, update):
            with pytest.raises(Fault):
                md.verify(blob, production, antigravity=agy)
            md.verify(blob, signer.public, antigravity=agy)
        (md.ANTIGRAVITY if agy else md.EMBEDDED).write_bytes(embedded)
        serve, pending = transport(h, urls, update)
        with patch.object(httpx.AsyncHTTPTransport, "handle_async_request", serve):
            exercise(folder, h, pair)
        assert not pending


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archives", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--pack", type=Path, nargs=7)
    mode.add_argument("--harness", choices=list(CAPABILITIES))
    options = parser.parse_args()
    if not __debug__ or md.system() != "linux-x64":
        raise RuntimeError("Run with assertions enabled on Linux x86_64")
    if options.pack:
        pack(options.archives, options.pack)
    else:
        with TemporaryDirectory() as directory:
            run(Path(directory), options.archives.resolve(strict=True), options.harness)
