"""HV-10. Rehearse discovery, rejection, approval, renewal, withdrawal and rotation."""

import hashlib
import json
import time
from dataclasses import replace
from unittest.mock import AsyncMock

import httpx
import pytest
from scripts.harness import approve, audit, registry, reports, targets
from version_samples import Samples

from harness_versions import catalog, files
from harness_versions import metadata as md


@pytest.fixture
def sample(tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    return Samples(monkeypatch, tmp_path)


def event(release):
    return reports.Result(
        harness=release.harness,
        release=release,
        versions={k: p.version for k, p in release.components().items()},
        state="passed",
        evidence={k: "fixture" for k in reports.REQUIRED},
    )


def evidence(*results):
    return reports.Report(
        commit=reports.revision(),
        platform=md.system(),
        baseline=md.digest(reports.baseline().model_dump()),
        app=md.application(),
        created=int(time.time()),
        results=list(results),
    )


def wheel_evidence(monkeypatch, release):
    """Ephemeral test pin. Never reuse a production tuple for a synthetic wheel."""
    from account_programs import qualification

    monkeypatch.setattr(qualification, "BUILTIN_ABI", qualification.requirements(release.harness))
    monkeypatch.setitem(
        qualification.QUALIFIED,
        "wsl2",
        ({release.harness: qualification.WheelPin.from_package(release.program)},),
    )
    return reports.WheelEvidence(
        machine="wsl2",
        release=md.digest(release.model_dump()),
        cases=sorted(reports.WHEEL_CASES),
    )


def before_wheel_publication(monkeypatch):
    # Rehearse the first issue even after this checkout ships a real catalog.
    lookup = targets.catalog

    def catalog(key):
        selected = lookup(key)
        return replace(selected, published=False) if selected.format == 3 else selected

    monkeypatch.setattr(targets, "catalog", catalog)


def keys(sample, tmp_path):
    # Ephemeral trust only. Exercise a leaf rotation before approving an update.
    folder = tmp_path / "keys"
    folder.mkdir(mode=0o700)
    path = folder / "root.ed25519"
    path.write_bytes(sample.root.private_bytes_raw())
    path.chmod(0o600)
    # The temporary trust root has its own complete set of already published catalogs.
    seed = not md.ANTIGRAVITY.exists()
    if seed:
        md.ANTIGRAVITY.write_bytes(sample.signed([], antigravity=True))
    with pytest.MonkeyPatch.context() as isolated:
        before_wheel_publication(isolated)
        approve.rotate(folder)
    if seed:
        md.ANTIGRAVITY.unlink()
    path.unlink()
    return folder


def checksum(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.mark.parametrize(
    ("harness", "expected"),
    [
        ("codex", {"cli": "0.178.1", "adapter": "2.14.1"}),
        ("codex", {"cli": "0.178.0", "adapter": "2.14.2"}),
        ("opencode", {"opencode": "2.5.2"}),
    ],
)
async def test_detect_stable_even_for_patch(harness, expected):
    def handler(request):
        assert request.url.scheme == "https" and request.url.path.endswith("/latest")
        if request.url.host == "api.github.com":
            return httpx.Response(
                200,
                json={
                    "tag_name": "v" + expected["opencode"],
                    "prerelease": False,
                    "draft": False,
                },
            )
        key = "cli" if "openai" in request.url.path else "adapter"
        return httpx.Response(200, json={"version": expected[key]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        assert await registry.latest(client, harness) == expected


@pytest.mark.parametrize("value", ["1.2.3-beta", "2.6.0/../../bad", "0.0.١", "v1.3.0"])
async def test_reject_unstable_or_unsafe_release_name(value):
    with pytest.raises(ValueError):
        registry.VERIFY_VERSION.validate_python(value)


async def test_inspect_npm_packages_and_exclude_lagging_mirror(sample, tmp_path):
    release = sample.codex("0.178.1", "2.14.2")

    def handler(request):
        host = request.url.host
        path = request.url.path
        component = "cli" if "openai" in path else "adapter"
        pkg = release.components()[component]
        name, file = files.registry_path(component, md.system(), pkg.version).split(
            "/-/"
        )
        if path.endswith(".tgz"):
            assert path == "/" + name + "/-/" + file
            if host == "registry.npmmirror.com" and component == "adapter":
                return httpx.Response(404)
            return httpx.Response(200, content=sample.data[pkg.key])
        return httpx.Response(
            200,
            json={
                "name": name,
                "version": path.split("/")[-1],
                "dist": {
                    "tarball": "https://malicious.invalid/example",
                    "integrity": "sha512-" + pkg.checksum,
                },
            },
        )

    warnings = []
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        candidate = await registry.inspect(
            client, sample.initial[0], event(release).versions, tmp_path, warnings
        )
    assert candidate.program == release.program
    assert candidate.adapter and release.adapter and not candidate.adapter.mirror
    assert candidate.adapter.entry == release.adapter.entry and len(warnings) == 1


async def test_mixed_results_notify_and_deduplicate(sample, monkeypatch, tmp_path):
    original = md.EMBEDDED.read_bytes()
    new = sample.oc("2.5.2")
    seen = []

    async def latest(client, h):
        if h == "codex":
            raise httpx.ConnectError("private url not exported")
        return {"opencode": "2.5.2"}

    def execute(folder, release, result):
        seen.append(release)
        result.state = "passed"
        result.evidence = event(release).evidence

    monkeypatch.setattr(
        registry, "sources", AsyncMock(return_value={"url": "HTTP 404"})
    )
    monkeypatch.setattr(registry, "latest", latest)
    monkeypatch.setattr(registry, "inspect", AsyncMock(return_value=new))
    monkeypatch.setattr(registry, "retrieve", AsyncMock())
    monkeypatch.setattr(audit, "execute", execute)
    path = tmp_path / "reports" / "one.json"
    cache = tmp_path / "cache.json"
    await audit.audit(path, True, cache=cache)
    path.unlink()
    data = await audit.audit(path, True, cache=cache)
    assert path.read_bytes() == cache.read_bytes()
    with pytest.raises(ValueError):
        await audit.audit(path, True, cache=path)
    assert seen == [new]
    assert [i.state for i in data.results] == ["failed", "passed"]
    assert "private" not in path.read_text()
    assert reports.summarize(path.parent, tmp_path / "message.md")
    body = (tmp_path / "message.md").read_text(encoding="utf-8")
    for label in ("待审核", "未通过", "未测试", "2.5.2"):
        assert label in body
    assert md.EMBEDDED.read_bytes() == original
    assert data.get("opencode", reports.baseline(), data.created) == new
    with pytest.raises(ValueError):
        data.get("codex", reports.baseline(), data.created)


@pytest.mark.parametrize(
    "cause",
    [
        "failed",
        "pending",
        "incomplete",
        "platform",
        "older",
        "unchanged",
        "expired",
        "format",
        "baseline",
    ],
)
def test_reports_needing_another_test_cannot_be_approved(sample, cause):
    new = sample.oc("2.5.2")
    record = event(new)
    report = evidence(record)
    if cause in {"failed", "pending"}:
        record.state = cause
    elif cause == "incomplete":
        record.evidence.pop("native")
    elif cause == "platform":
        report.platform = "darwin-x64" if md.system() != "darwin-x64" else "linux-x64"
    elif cause == "unchanged":
        record.release = sample.initial[1].model_copy(deep=True)
        assert record.release is not None
        record.release.program.mirror = not record.release.program.mirror
        record.versions = {"opencode": record.release.program.version}
    elif cause == "older":
        new.program.version = "2.5.0"
    elif cause == "expired":
        report.created -= reports.MAX_AGE + 1
    elif cause == "format":
        new.data_format = 2
    else:
        report.baseline = "0" * 64
    with pytest.raises(ValueError):
        report.get("opencode", reports.baseline(), int(time.time()))


async def test_review_exact_hash_recheck_and_install_only_on_click(
    sample, monkeypatch, tmp_path
):
    new = sample.oc("2.5.2")
    candidate = event(new)
    other = event(sample.codex("0.178.1"))
    other.state = "failed"
    path = tmp_path / "one.json"
    evidence(candidate, other).save(path)
    draft = tmp_path / "proposal.json"
    original = md.EMBEDDED.read_bytes()
    client = catalog.Catalog(tmp_path / "user")
    folder = keys(sample, tmp_path)
    with pytest.raises(ValueError):
        approve.draft(draft, [(str(path), "codex")], [], [], False)
    approve.draft(draft, [(str(path), "opencode")], [], [], False)
    assert md.EMBEDDED.read_bytes() == original
    ok = checksum(draft)
    with pytest.raises(ValueError):
        await approve.approve(draft, "0" * 64, folder)
    changed = json.loads(draft.read_bytes())
    changed["signed"]["releases"][0]["program"]["version"] = "4.0.0"
    raw = md.canonical(changed)
    with pytest.raises(ValueError):
        approve.review(raw, hashlib.sha256(raw).hexdigest(), reports.baseline())
    monkeypatch.setattr(
        registry, "npm", AsyncMock(return_value=sample.oc("2.5.3").program)
    )
    with pytest.raises(ValueError):
        await approve.approve(draft, ok, folder)
    assert md.EMBEDDED.read_bytes() == original
    check = AsyncMock()
    monkeypatch.setattr(registry, "confirm", check)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    with pytest.raises(ValueError):
        await approve.approve(draft, ok, folder)
    monkeypatch.delenv("GITHUB_ACTIONS")
    await approve.approve(draft, ok, folder)
    check.assert_awaited_once_with([new])
    assert client.match("opencode") == [sample.initial[1]]
    monkeypatch.setattr(
        catalog, "fetch", AsyncMock(return_value=md.EMBEDDED.read_bytes())
    )
    await client.check("open")
    assert client.record and client.record.envelope.signer.generation == 2
    assert client.match("opencode") == [new, sample.initial[1]]
    assert client.match("codex") == [sample.initial[0]]
    assert not list((tmp_path / "user").rglob("*.part"))
    with pytest.raises(ValueError):
        await approve.approve(draft, ok, folder)


async def test_withdraw_revoke_renew_preserve_denials(sample, tmp_path):
    folder = keys(sample, tmp_path)
    old = reports.baseline()
    file = tmp_path / "review.json"
    approve.draft(
        file,
        [],
        [md.digest(sample.initial[0].model_dump())],
        [["opencode", "2.5.1", "请停止使用"]],
        False,
    )
    await approve.approve(file, checksum(file), folder)
    changed = reports.baseline()
    assert not changed.signed.releases
    assert changed.signed.denied() == {("opencode", "2.5.1"): "请停止使用"}
    changed.successor(old)
    renewal = tmp_path / "renew.json"
    approve.draft(renewal, [], [], [], True)
    await approve.approve(renewal, checksum(renewal), folder)
    final = reports.baseline()
    assert (
        final.signed.revision == 3 and final.signed.denied() == changed.signed.denied()
    )
    with pytest.raises(ValueError):
        approve.draft(tmp_path / "again", [], [], [], False)


@pytest.mark.parametrize("problem", ["incomplete", "expired", "duplicate"])
def test_report_summary_must_not_advertise_invalid_success(sample, tmp_path, problem):
    report = evidence(event(sample.oc("2.5.2")))
    if problem == "expired":
        report.created -= reports.MAX_AGE + 1
    elif problem == "incomplete":
        report.results[0].evidence.pop("restore")
    else:
        report.save(tmp_path / "reports" / "two.json")
    report.save(tmp_path / "reports" / "one.json")
    output = tmp_path / "summary.md"
    assert reports.summarize(tmp_path / "reports", output)
    assert "待审核" not in output.read_text(encoding="utf-8")
    assert "重新测试" in output.read_text(encoding="utf-8")


async def test_restore_audit_survives_a_missing_original_source(
    sample, tmp_path, monkeypatch
):
    old = sample.initial[1]
    assert old.program.mirror
    old.alternate = md.Package(
        version=old.program.version,
        origin="github",
        size=12,
        entry=old.program.entry,
        checksum="0" * 64,
        mirror=False,
    )
    warnings = []
    fetch = AsyncMock(
        side_effect=[
            httpx.ConnectError("private"),
            httpx.ReadTimeout("private"),
            tmp_path / "archive",
        ]
    )
    monkeypatch.setattr(registry, "retrieve", fetch)
    await registry.retrieve_previous(None, tmp_path, old, warnings)
    assert fetch.await_count == 3 and len(warnings) == 2
    assert "private" not in str(warnings)
    assert fetch.await_args_list[1].kwargs == {"mirror": True}
    assert fetch.await_args_list[2].args[2].package == old.alternate
    fetch.reset_mock()
    fetch.side_effect = [ValueError("audit: archive digest mismatch")]
    with pytest.raises(ValueError):
        await registry.retrieve_previous(None, tmp_path, old, warnings)
    assert fetch.await_count == 1


@pytest.mark.parametrize(
    ("status", "attempts"), [(503, 3), (404, 1), (410, 1), (429, 1)]
)
async def test_metadata_retries_transient_errors_only(status, attempts, monkeypatch):
    calls = 0

    def handler(request):
        nonlocal calls
        calls += 1
        return httpx.Response(status)

    monkeypatch.setattr(registry.asyncio, "sleep", AsyncMock())
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(httpx.HTTPStatusError):
            await registry.metadata(client, registry.GH + "latest")
    assert calls == attempts


async def test_download_address_probe_recovers_from_a_temporary_error(
    sample, monkeypatch
):
    calls = {}

    def handler(request):
        key = str(request.url)
        calls[key] = calls.get(key, 0) + 1
        if calls[key] == 1:
            raise httpx.ConnectError("first connection failed")
        return httpx.Response(200, stream=httpx.ByteStream(b"x"))

    monkeypatch.setattr(registry.asyncio, "sleep", AsyncMock())
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        results = await registry.sources(client, reports.baseline(), md.system())
    assert set(calls.values()) == {2}
    assert set(results.values()) == {"ok"}
