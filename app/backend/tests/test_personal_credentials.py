"""MU-06, MU-07 and MU-10. Only isolated homes, synthetic accounts and offline copies."""

import json
import os
import secrets
import shutil
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from typing import cast
from uuid import uuid4

import pytest
from legacy_workspace import SECRET_MARKER, legacy_id, make_legacy, profile_id

from harness_plugins.registry import Registry
from identity.storage import SystemStore
from personal_credentials import (
    Harness,
    Profile,
    Vault,
    VaultError,
    initialize_connections,
    keys,
    legacy,
    migrate_connections,
    models,
    setup,
    verify_connections,
)
from personal_credentials import vault as storage
from personal_credentials.maintenance import maintain
from private_files import write_private


@pytest.fixture
def site(tmp_path, monkeypatch):
    instance = tmp_path / "instance"
    instance.mkdir(mode=0o700)
    external = tmp_path / "independent"
    external.mkdir(mode=0o700)
    monkeypatch.setenv("HOME", str(tmp_path / "not-a-real-home"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "host-config"))
    monkeypatch.setenv(keys.ENV, str(external / "master.json"))
    return instance


def user(instance, *, legacy=False):
    identifier = str(uuid4())
    folder = instance / "users" / identifier
    folder.mkdir(mode=0o700, parents=True)
    if not legacy:
        assert (
            initialize_connections(folder, identifier, instance, enabled={"opencode"})[
                "connections"
            ]
            == 0
        )
    return Vault(instance, identifier)


def account(vault):
    data = secrets.token_urlsafe()
    spec = Profile(
        alias="Work",
        kind="provider",
        provider="test",
        purpose="oauth",
        identity=sha256(uuid4().bytes).hexdigest(),
    )
    item = vault.create(
        "opencode", spec, data, expected_revision=vault.list("opencode").revision
    )
    return item, data


def reveal(vault, item, *, remote=False, authorized=True):
    return vault.reveal(
        "opencode",
        item.connection_id,
        expected_revision=item.revision,
        identity_version=item.identity_version,
        remote=remote,
        authorize=lambda _: authorized,
    )


def refresh(vault, item, data, *, identity=None, endpoint_id=None):
    return vault.refresh(
        "opencode",
        item.connection_id,
        data,
        expected_revision=item.revision,
        identity_version=item.identity_version,
        identity=identity or item.identity,
        endpoint_id=endpoint_id,
        remote=False,
        authorize=lambda _: True,
    )


def tree(root):
    return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_empty_user_and_explicit_activation_do_not_access_master_key(site, monkeypatch):
    monkeypatch.setenv(keys.ENV, "not-absolute")
    vault = user(site)
    assert vault.list("opencode").enabled
    for h in ("codex", "dsh", "antigravity"):
        assert not vault.list(h).enabled
    profile = Profile(
        alias="Free", kind="free", provider="opencode", purpose="anonymous"
    )
    item = vault.create("opencode", profile, None, expected_revision=1)
    assert reveal(vault, item) is None
    assert (site / "credential-system").exists() is False
    with pytest.raises(VaultError):
        account(vault)
    with pytest.raises(VaultError):
        Vault(site, "../users")
    with pytest.raises(VaultError):
        vault.list(cast(Harness, "../../users"))
    with pytest.raises(VaultError):
        vault.list(cast(Harness, "opencode/."))


@pytest.mark.parametrize("old_inventory", [False, True])
def test_add_registered_only_creates_never_provisioned_manifests(
    site, monkeypatch, old_inventory
):
    vault = user(site)
    item, secret = account(vault)
    if old_inventory:
        # Pre-upgrade users have only the service's original install inventory.
        (vault.home / ".connection-manifests.json").unlink()
        write_private(
            vault.home / ".provision.json",
            {
                "owner": vault.owner_id,
                "installed": {
                    f"connections/{h}/connections.json": "digest"
                    for h in setup.HARNESSES
                },
            },
        )
    monkeypatch.setattr(setup, "HARNESSES", (*setup.HARNESSES, "sample"))
    setup.add_registered(vault.home, vault.owner_id, site)
    stored = setup.StoredVault(site, vault.owner_id)
    extra = stored.list("sample")
    assert not extra.enabled and not extra.connections
    assert reveal(vault, item) == secret
    before = tree(vault.home)
    setup.add_registered(vault.home, vault.owner_id, site)
    assert tree(vault.home) == before
    # Missing files never get blank replacement manifests on restart.
    for h in ("sample", "opencode"):
        path = stored._manifest(h)
        path.unlink()
        setup.add_registered(vault.home, vault.owner_id, site)
        assert not path.exists()
        with pytest.raises(VaultError):
            verify_connections(vault.home, vault.owner_id, site)


def test_legacy_only_new_plugin_keeps_retired_credentials_offline(site, monkeypatch):
    source = site.parent / "source"
    make_legacy(source, reuse=False, all_backups=False)
    vault = user(site, legacy=True)
    monkeypatch.setattr(legacy, "HARNESSES", ("sample",))
    monkeypatch.setattr(storage, "HARNESSES", ("sample",))
    for module in (storage, models):
        monkeypatch.setattr(module, "BUILTINS", Registry(()))
    report = migrate_connections(source, vault.home, vault.owner_id, site)
    assert report["encrypted"] == 4
    assert verify_connections(vault.home, vault.owner_id, site) == report
    assert not vault.list("sample").enabled
    assert not vault.list("sample").connections
    with pytest.raises(VaultError):
        vault.list("opencode")


def test_first_use_private_key_outside_workspace_and_repo(site, monkeypatch):
    monkeypatch.delenv(keys.ENV)
    vault = user(site)
    item, data = account(vault)
    external = keys.key_path(site)
    assert external.is_relative_to(site.parent / "host-config")
    assert reveal(vault, item) == data
    assert len(keys.read_ring(external)) == 1
    if os.name == "posix":
        assert external.stat().st_mode & 0o077 == 0
    blob = json.loads(vault._path(item).read_bytes())
    assert set(blob) == {"ciphertext", "nonce", "key_id", "format_version"}
    assert len(keys.unb64(blob["nonce"])) == 12
    assert all(data.encode() not in content for content in tree(site).values())
    key = next(iter(keys.read_ring(external).values()))
    assert all(keys.b64(key).encode() not in content for content in tree(site).values())


def test_first_key_creation_resumes_same_key_after_marker_failure(site, monkeypatch):
    vault = user(site)
    with monkeypatch.context() as patch:

        def fail(*args, **kwargs):
            raise OSError("synthetic failure")

        patch.setattr(keys.Keyring, "_mark", fail)
        with pytest.raises(VaultError):
            account(vault)
    original = keys.key_path(site).read_bytes()
    item, data = account(vault)
    assert reveal(vault, item) == data
    assert original == keys.key_path(site).read_bytes()


@pytest.mark.parametrize(
    "damage",
    ["missing", "wrong", "insecure", "instance", "link", "hardlink", "marker", "both"],
)
def test_missing_or_unsafe_key_never_replaced_for_other_users(
    site, monkeypatch, damage
):
    mine, other = user(site), user(site)
    item, _ = account(mine)
    key = keys.key_path(site)
    marker = site / "credential-system/key.json"
    if damage in ("missing", "both"):
        key.unlink()
    if damage in ("marker", "both"):
        marker.unlink()
    if damage == "wrong":
        raw = secrets.token_bytes(32)
        keys.save_ring(key, {keys.key_id(raw): raw})
    if damage == "insecure":
        if os.name == "posix":
            key.chmod(0o644)
        else:
            key.write_bytes(b"{}")
    if damage == "instance":
        monkeypatch.setenv(keys.ENV, str(site / "master.json"))
    if damage == "link":
        moved = key.rename(key.with_name("original"))
        key.symlink_to(moved)
    if damage == "hardlink":
        os.link(key, key.with_name("other"))
    before = tree(site.parent)
    with pytest.raises(VaultError):
        reveal(mine, item)
    with pytest.raises(VaultError):
        account(other)
    assert tree(site.parent) == before


def test_server_selected_owner_and_each_aad_field_bind_ciphertext(site):
    left, right = user(site), user(site)
    item, data = account(left)
    path = left._path(item)
    ring = keys.Keyring(site, left.home)
    binding = left._binding("opencode", item)
    for i in range(len(binding)):
        modified = binding.copy()
        modified[i] = str(uuid4())
        from cryptography.exceptions import InvalidTag

        with pytest.raises(InvalidTag):
            ring.open(path, modified)
    assert reveal(left, item) == data
    with pytest.raises(VaultError, match="NOT_FOUND"):
        reveal(right, item)
    source = left._manifest("opencode")
    dest = right._manifest("opencode")
    dest.write_bytes(source.read_bytes())
    with pytest.raises(VaultError):
        right.list("opencode")
    manifest = json.loads(source.read_bytes())
    manifest["owner_id"] = right.owner_id
    write_private(dest, manifest)
    right._path(item, create=True).write_bytes(path.read_bytes())
    right._path(item).chmod(0o600)
    with pytest.raises(VaultError):
        reveal(right, item)
    assert reveal(left, item) == data


def test_visibility_route_policy_and_replacement_are_not_aliases(site):
    vault = user(site)
    item, secret = account(vault)
    with pytest.raises(VaultError, match="PERMISSION_DENIED"):
        reveal(vault, item, authorized=False)
    for kwargs in (
        {"identity": sha256(b"other").hexdigest()},
        {"endpoint_id": str(uuid4())},
    ):
        with pytest.raises(VaultError, match="PERMISSION_DENIED"):
            refresh(vault, item, secrets.token_urlsafe(), **kwargs)
    renamed = vault.edit(
        "opencode",
        item.connection_id,
        expected_revision=1,
        alias="Personal",
        remote_allowed=False,
    )
    assert reveal(vault, renamed) == secret
    with pytest.raises(VaultError, match="REVISION_CONFLICT"):
        reveal(vault, item)
    with pytest.raises(VaultError, match="PERMISSION_DENIED"):
        reveal(vault, renamed, remote=True)
    with pytest.raises(VaultError, match="REVISION_CONFLICT"):
        vault.set_enabled("opencode", False, expected_revision=1)
    vault.set_enabled("opencode", False, expected_revision=3)
    with pytest.raises(VaultError):
        reveal(vault, renamed)
    vault.disconnect("opencode", item.connection_id, expected_revision=renamed.revision)
    assert not vault._path(item).exists()
    replacement, _ = account(vault)
    assert replacement.connection_id != item.connection_id
    assert not vault.list("opencode").enabled


def test_competing_refresh_one_cas_and_no_nonce_reuse(site, monkeypatch):
    vault = user(site)
    item, original = account(vault)
    old_path = vault._path(item)
    old_nonce = json.loads(old_path.read_bytes())["nonce"]
    old = keys.unb64(old_nonce)
    random = secrets.token_bytes
    sequence = [old, old, random(12)]
    monkeypatch.setattr(
        keys.secrets, "token_bytes", lambda n: sequence.pop(0) if n == 12 else random(n)
    )
    secrets_to_write = [uuid4().hex for _ in range(8)]

    def update(raw):
        try:
            return refresh(vault, item, raw), raw
        except VaultError as exc:
            assert exc.code == "REVISION_CONFLICT"
            return None

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(update, secrets_to_write))
    (winner,) = [r for r in results if r]
    new, raw = winner
    assert reveal(vault, new) == raw != original
    assert not old_path.exists()
    assert json.loads(vault._path(new).read_bytes())["nonce"] != old_nonce
    assert sequence == []
    assert (
        new.identity_version == item.identity_version
        and new.revision == item.revision + 1
    )


@pytest.mark.parametrize("failure", ["ciphertext", "cas", "nonce"])
def test_failed_refresh_preserves_previous_ref(site, monkeypatch, failure):
    vault = user(site)
    item, raw = account(vault)
    old = vault._path(item)
    original = old.read_bytes()
    replacement = secrets.token_urlsafe()
    if failure == "nonce":
        nonce = keys.unb64(json.loads(original)["nonce"])
        monkeypatch.setattr(keys.secrets, "token_bytes", lambda n: nonce)
    else:
        write = storage.write

        def interrupted(path, payload, **kwargs):
            if path.name == "connections.json":
                raise OSError("injected")
            write(path, payload, **kwargs)
            if failure == "ciphertext":
                path.write_bytes(b"{}")

        monkeypatch.setattr(storage, "write", interrupted)
    with pytest.raises(VaultError) as failure_result:
        refresh(vault, item, replacement)
    assert replacement not in str(failure_result.value)
    assert old.read_bytes() == original and reveal(vault, item) == raw


@pytest.mark.parametrize("damage", ["tag", "link", "hardlink", "parent"])
def test_unsafe_ciphertext_has_no_fallback(site, damage):
    vault = user(site)
    item, raw = account(vault)
    file = vault._path(item)
    if damage == "tag":
        data = json.loads(file.read_bytes())
        before = keys.unb64(data["ciphertext"])
        data["ciphertext"] = keys.b64(before[:-1] + bytes([before[-1] ^ 1]))
        write_private(file, data)
    if damage == "link":
        actual = file.rename(file.with_name("original"))
        file.symlink_to(actual)
    if damage == "hardlink":
        os.link(file, file.with_name("shared"))
    if damage == "parent":
        actual = file.parent.rename(file.parent.with_name("other"))
        file.parent.symlink_to(actual, target_is_directory=True)
    with pytest.raises(VaultError) as error:
        reveal(vault, item)
    assert raw not in str(error.value)
    with pytest.raises(VaultError):
        verify_connections(vault.home, vault.owner_id, site)


@pytest.mark.parametrize("reuse", [False, True])
def test_migrate_frozen_layout_keeps_ids_and_no_plaintext(site, reuse):
    source = site.parent / "source"
    make_legacy(source, reuse=reuse, all_backups=False)
    vault = user(site, legacy=True)
    before = tree(source)
    expected = {
        "connections": 6,
        "encrypted": 3 if reuse else 4,
        "host_paused": 3 if reuse else 2,
        "endpoint_pending": 1,
        "remote_pending": 1,
    }
    assert migrate_connections(source, vault.home, vault.owner_id, site) == expected
    imported = tree(site)
    assert all(SECRET_MARKER.encode() not in value for value in imported.values())
    assert all(b"/legacy/cli" not in value for value in tree(vault.home).values())
    staged = site / "credential-system/legacy-programs.json"
    assert json.loads(staged.read_bytes())["review_required"]
    assert b"/legacy/cli" in staged.read_bytes()
    assert verify_connections(vault.home, vault.owner_id, site) == expected
    assert migrate_connections(source, vault.home, vault.owner_id, site) == expected
    assert tree(source) == before and tree(site) == imported
    (codex,) = vault.list("codex").connections
    assert codex.needs_reauth == reuse
    if not reuse:
        assert (
            vault._read("codex", codex)[1]["OPENAI_API_KEY"] == SECRET_MARKER + "codex"
        )
    (oc,) = vault.list("opencode").connections
    assert oc.connection_id == legacy_id("opencode")
    with pytest.raises(VaultError, match="PERMISSION_DENIED"):
        reveal(vault, oc, remote=True)
    permitted = vault.edit(
        "opencode", oc.connection_id, expected_revision=1, remote_allowed=True
    )
    actual = reveal(vault, permitted, remote=True)
    assert isinstance(actual, dict) and actual["key"] == SECRET_MARKER + "oc"
    host, gemini = vault.list("antigravity").connections
    assert gemini.connection_id == profile_id("agy-key")
    assert vault._read("antigravity", gemini)[1] == SECRET_MARKER + "gemini"
    reference, provider = vault.list("dsh").connections
    for h, disabled in (("antigravity", host), ("dsh", reference)):
        assert disabled.purpose == "host" and not disabled.credential_ref
        with pytest.raises(VaultError):
            vault.edit(
                cast(Harness, h),
                disabled.connection_id,
                expected_revision=1,
                enabled=True,
            )
    assert provider.base_url == "https://model.invalid/v1" and provider.pending_approval
    assert vault._read("dsh", provider)[1] == SECRET_MARKER + "dsh"
    assert provider.models[0].id == "example"
    with pytest.raises(VaultError):
        vault.edit("dsh", provider.connection_id, expected_revision=1, enabled=True)


def test_app_private_logins_and_reasoning_settings_survive(site):
    from antigravity_cli.profiles import Profile as GoogleProfile
    from antigravity_cli.profiles import Settings as Google
    from dsh_cli.profiles import Profile as DshProfile
    from dsh_cli.profiles import Settings as DeepSeek

    source = site.parent / "source"
    make_legacy(source, all_backups=False)
    vault = user(site, legacy=True)
    google = next((source / "antigravity-home").iterdir())
    config = Google.read(google)
    login_id = uuid4().hex
    config.connections.append(
        GoogleProfile(
            alias="Personal",
            method="private",
            login_id=login_id,
            identity=sha256(b"one").hexdigest(),
        )
    )
    config.save(google)
    directory = google / "logins" / login_id / ".gemini" / "antigravity-cli"
    directory.mkdir(parents=True)
    name = "antigravity-oauth-token-unified"
    content = secrets.token_bytes()
    (directory / name).write_bytes(content)
    ds = next((source / "dsh-home").iterdir())
    settings = DeepSeek.read(ds)
    grant = {
        "kind": "grant",
        "payload": {
            "issuer": "https://platform.deepseek.com",
            "version": 1,
            "token": secrets.token_urlsafe(),
        },
    }
    identifier = uuid4().hex
    write_private(ds / "secrets" / (identifier + ".json"), grant)
    settings.connections.append(
        DshProfile(
            alias="Account",
            kind="account",
            secret=identifier,
            identity=settings.stamp("private"),
            stamp=settings.stamp(grant),
        )
    )
    settings.save(ds)
    manifest = source / "opencode-home" / "connections.json"
    old = json.loads(manifest.read_bytes())
    prior = old["connections"][0]
    prior["imported_efforts"] = {
        "model": {"variants": {"special": {"body": {"reasoning_effort": "medium"}}}}
    }
    prior["effort_overrides"] = {"model": ["default", "special"]}
    write_private(manifest, old)
    auth = source / "codex-login" / "auth.json"
    oauth = {
        "tokens": {"refresh_token": secrets.token_urlsafe(), "account_id": str(uuid4())}
    }
    write_private(auth, oauth)
    assert (
        migrate_connections(source, vault.home, vault.owner_id, site)["encrypted"] == 6
    )
    google_login = vault.list("antigravity").connections[-1]
    assert keys.unb64(vault._read("antigravity", google_login)[1][name]) == content
    dsh_login = vault.list("dsh").connections[-1]
    assert vault._read("dsh", dsh_login)[1] == grant
    assert dsh_login.connection_id == settings.connections[-1].id
    assert (
        dsh_login.needs_reauth
        and not dsh_login.enabled
        and not dsh_login.remote_allowed
    )
    assert dsh_login.identity is None and dsh_login.alias == "Account"
    # Even an explicit personal reactivation cannot restore this grant.
    state = vault.list("dsh")
    vault.set_enabled("dsh", True, expected_revision=state.revision)
    with pytest.raises(VaultError):
        vault.edit(
            "dsh",
            dsh_login.connection_id,
            expected_revision=dsh_login.revision,
            enabled=True,
        )
    with pytest.raises(VaultError):
        vault.inspect_disabled(
            "dsh",
            dsh_login.connection_id,
            expected_revision=dsh_login.revision,
            remote=False,
            authorize=lambda _: True,
        )
    for remote in (False, True):
        with pytest.raises(VaultError):
            vault.reveal(
                "dsh",
                dsh_login.connection_id,
                expected_revision=dsh_login.revision,
                identity_version=dsh_login.identity_version,
                remote=remote,
                authorize=lambda _: True,
            )
        with pytest.raises(VaultError):
            execution_material(vault, dsh_login, remote)
    assert vault._read("dsh", dsh_login)[1] == grant
    (oc,) = vault.list("opencode").connections
    assert oc.imported_efforts == prior["imported_efforts"]
    assert oc.effort_overrides == prior["effort_overrides"]
    (codex,) = vault.list("codex").connections
    assert codex.identity == sha256(oauth["tokens"]["account_id"].encode()).hexdigest()
    assert vault._read("codex", codex)[1] == oauth


def test_revoked_opencode_auth_does_not_read_legacy_json(site):
    source = site.parent / "source"
    make_legacy(source, all_backups=False)
    target = source / "opencode-home" / "profiles" / legacy_id("opencode") / "data"
    with closing(sqlite3.connect(target / "opencode.db")) as db, db:
        db.execute("UPDATE credential SET active=0")
    write_private(
        target / "auth.json",
        {"deepseek": {"type": "key", "key": secrets.token_urlsafe()}},
    )
    vault = user(site, legacy=True)
    assert (
        migrate_connections(source, vault.home, vault.owner_id, site)["encrypted"] == 3
    )
    (oc,) = vault.list("opencode").connections
    assert oc.needs_reauth and not oc.enabled and not oc.credential_ref
    with pytest.raises(VaultError):
        reveal(vault, oc)


@pytest.mark.parametrize("reason", ["host", "traversal", "secret", "wal"])
def test_legacy_untrusted_snapshot_stops_before_publication(site, reason):
    source = site.parent / "source"
    make_legacy(source, all_backups=False)
    vault = user(site, legacy=True)
    if reason == "host":
        target = source / "codex-login" / "auth.json"
        outside = target.rename(site.parent / "dont-open")
        target.symlink_to(outside)
    if reason == "traversal":
        file = source / "opencode-home" / "connections.json"
        old = json.loads(file.read_bytes())
        old["connections"][0]["id"] = "../bad"
        write_private(file, old)
    if reason == "secret":
        secret = next((source / "dsh-home").glob("*/secrets/*.json"))
        write_private(secret, secrets.token_urlsafe())
    if reason == "wal":
        (source / "learning.sqlite3-wal").write_bytes(b"not consolidated")
    original = tree(source)
    with pytest.raises(VaultError) as error:
        migrate_connections(source, vault.home, vault.owner_id, site)
    assert SECRET_MARKER not in str(error.value)
    assert tree(source) == original and not tree(vault.home)


def registered_users(site):
    store = SystemStore(site).open()
    try:
        vaults = [user(site), user(site)]
        with store.transaction() as db:
            for vault, role in zip(vaults, ("admin", "user"), strict=True):
                email = vault.owner_id + "@example.test"
                db.execute(
                    """INSERT INTO users(id,email,email_key,password_hash,role,state,created_at,password_changed_at)
                            VALUES(?,?,?,'opaque',?,'active',1,1)""",
                    (vault.owner_id, email, email, role),
                )
    finally:
        store.close()
    return vaults


def test_operator_lock_and_recovery_from_verified_external_copy(site):
    backup = site.parent / "independent" / "backup.json"
    with pytest.raises(VaultError):
        maintain(site, "init")
    assert not list(site.iterdir())
    left, right = registered_users(site)
    assert maintain(site, "init") == 0
    first, secret = account(left)
    second, other = account(right)
    store = SystemStore(site).open()
    try:
        with pytest.raises(VaultError):
            maintain(site, "backup", backup)
    finally:
        store.close()
    assert not backup.exists()
    assert maintain(site, "verify") == 2
    assert maintain(site, "backup", backup) == 2
    key = keys.key_path(site)
    with pytest.raises(VaultError):
        maintain(site, "recover", backup)
    key.unlink()
    bad = backup.with_name("incorrect.json")
    raw = secrets.token_bytes(32)
    keys.save_ring(bad, {keys.key_id(raw): raw})
    with pytest.raises(VaultError):
        maintain(site, "recover", bad)
    assert not key.exists()
    assert maintain(site, "recover", backup) == 2
    assert reveal(left, first) == secret and reveal(right, second) == other


def test_rotate_after_interruption_retire_and_restore_old_snapshot(site, monkeypatch):
    backup = site.parent / "independent" / "rotation.json"
    left, right = registered_users(site)
    live = [(vault, *account(vault)) for vault in (left, left, right)]
    old = site.parent / "old"
    shutil.copytree(site, old)
    initial = keys.read_ring(keys.key_path(site))
    replaced = []
    replace = Vault._replace

    def interrupt(vault, manifest, item, updated):
        replace(vault, manifest, item, updated)
        replaced.append(updated)
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr(Vault, "_replace", interrupt)
        with pytest.raises(VaultError):
            maintain(site, "rotate", backup)
    assert len(replaced) == 1
    assert len(keys.read_ring(backup)) == 2
    assert json.loads((site / "credential-system/key.json").read_bytes())["rotating_to"]
    with pytest.raises(VaultError, match="VAULT_ROTATION_INCOMPLETE"):
        maintain(site, "verify")
    with pytest.raises(VaultError):
        maintain(site, "retire", backup)
    assert maintain(site, "rotate", backup) == 3
    assert maintain(site, "retire", backup) == 3
    final = keys.read_ring(keys.key_path(site))
    assert len(final) == 1 and not initial.keys() & final.keys()
    for v, before, data in live:
        current = next(
            p
            for p in v.list("opencode").connections
            if p.connection_id == before.connection_id
        )
        assert current.revision == before.revision + 1
        assert current.credential_ref != before.credential_ref
        assert reveal(v, current) == data and not v._path(before).exists()
    store = SystemStore(site).open()
    try:
        events = list(
            store.db.execute(
                "SELECT event,result FROM audit_events ORDER BY created_at"
            )
        )
        assert ("vault.rotate", "failed") in map(tuple, events)
        assert ("vault.rotate", "ok") in map(tuple, events)
    finally:
        store.close()
    archived = site.parent / "independent" / "recovery.json"
    monkeypatch.setenv(keys.ENV, str(archived))
    assert maintain(old, "recover", backup) == 3
    for v, before, data in live:
        assert reveal(Vault(old, v.owner_id), before) == data


def test_key_rotation_covers_removed_plugins_with_empty_registry(site, monkeypatch):
    backup = site.parent / "independent" / "rotation.json"
    left, _ = registered_users(site)
    item, secret = account(left)
    with monkeypatch.context() as patch:
        patch.setattr(storage, "HARNESSES", ())
        patch.setattr(setup, "HARNESSES", ())
        for module in (storage, models):
            patch.setattr(module, "BUILTINS", Registry(()))
        with pytest.raises(VaultError):
            left.list("opencode")
        assert maintain(site, "rotate", backup) == 1
        assert maintain(site, "retire", backup) == 1
        assert maintain(site, "verify") == 1
    (restored,) = left.list("opencode").connections
    assert restored.credential_ref != item.credential_ref
    assert reveal(left, restored) == secret


def test_replacement_uses_new_identity_and_rechecks_credential_alias(site):
    vault = user(site)
    data = secrets.token_urlsafe()
    copied = Profile(
        alias="alias-" + data, kind="codex", provider="openai", purpose="api_key"
    )
    with pytest.raises(VaultError):
        vault.create("codex", copied, data, expected_revision=1)
    assert not vault.list("codex").connections
    assert all(data.encode() not in content for content in tree(site).values())
    spec = Profile(alias="Codex", kind="codex", provider="openai", purpose="api_key")
    initial = vault.create("codex", spec, data, expected_revision=1)
    with pytest.raises(VaultError):
        vault.create("codex", spec, data, expected_revision=2)
    replacement = secrets.token_urlsafe()
    next_item = vault.replace(
        "codex", initial.connection_id, spec, replacement, expected_revision=1
    )
    assert initial.connection_id != next_item.connection_id
    assert not vault._path(initial).exists()
    assert vault._read("codex", next_item)[1] == replacement
    with pytest.raises(VaultError, match="NOT_FOUND"):
        vault.disconnect("codex", initial.connection_id, expected_revision=1)


def test_refresh_rechecks_authority_before_publication(site):
    vault = user(site)
    item, original = account(vault)
    decisions = iter([True, False])
    with pytest.raises(VaultError, match="PERMISSION_DENIED"):
        vault.refresh(
            "opencode",
            item.connection_id,
            secrets.token_urlsafe(),
            expected_revision=1,
            identity_version=1,
            identity=str(item.identity),
            endpoint_id=None,
            remote=False,
            authorize=lambda _: next(decisions),
        )
    assert reveal(vault, item) == original


def test_offline_cli_refuses_live_site_and_does_not_print_data(site):
    left, _ = registered_users(site)
    _, data = account(left)
    source = Path(__file__).resolve().parents[1] / "src"

    def run(*args):
        return subprocess.run(
            [
                sys.executable,
                "-m",
                "personal_credentials",
                *args,
                "--instance",
                str(site),
            ],
            cwd=source,
            check=False,
            capture_output=True,
            text=True,
            timeout=20,
        )

    live = SystemStore(site).open()
    try:
        result = run("verify")
        assert result.returncode == 1 and "VAULT_UNAVAILABLE" in result.stderr
    finally:
        live.close()
    copy = site.parent / "independent" / "copy.json"
    result = run("backup", "--backup", str(copy))
    assert result.returncode == 0
    assert keys.read_ring(copy) == keys.read_ring(keys.key_path(site))
    for sensitive in (
        data,
        str(copy),
        str(site),
        left.owner_id,
        *[keys.b64(k) for k in keys.read_ring(copy).values()],
    ):
        assert sensitive not in result.stdout + result.stderr


def migrated_native(site, profile, secret):
    source = site.parent / "source"
    make_legacy(source, all_backups=False)
    root = source / "opencode-home"
    config = root / "connections.json"
    value = json.loads(config.read_bytes())
    value["connections"][0].update(profile)
    write_private(config, value)
    filename = root / "profiles" / legacy_id("opencode") / "data" / "opencode.db"
    with closing(sqlite3.connect(filename)) as db, db:
        db.execute(
            "UPDATE credential SET integration_id=?, value=?",
            (profile["provider"], json.dumps(secret)),
        )
    vault = user(site, legacy=True)
    for _ in range(2):
        assert (
            migrate_connections(source, vault.home, vault.owner_id, site)["encrypted"]
            == 4
        )
    (item,) = vault.list("opencode").connections
    assert vault._read("opencode", item)[1] == secret
    return vault, item


@pytest.mark.parametrize(
    "case", ["metadata", "flat", "missing", "inconsistent", "redirect", "account_only"]
)
def test_legacy_console_binds_both_user_and_organization(site, case):
    from personal_credentials.safe import encode

    account, org = uuid4().hex, uuid4().hex
    secret = {
        "type": "oauth",
        "methodID": "device",
        "expires": 1,
        "access": secrets.token_urlsafe(),
        "refresh": secrets.token_urlsafe(),
        "metadata": {"accountID": account, "orgID": org, "orgName": "private"},
    }
    if case == "flat":
        secret.update(accountId=account, orgID=org, metadata={})
    if case == "missing":
        secret["metadata"].pop("accountID")
    if case == "account_only":
        secret["metadata"].pop("orgID")
        secret["accountId"] = account
    if case == "inconsistent":
        secret["orgID"] = uuid4().hex
    if case == "redirect":
        secret["metadata"]["server"] = "https://other.invalid"
    vault, item = migrated_native(
        site, {"provider": "opencode", "kind": "console", "method": "oauth"}, secret
    )
    assert not item.remote_allowed
    assert account not in item.model_dump_json() and org not in item.model_dump_json()
    if case in ("metadata", "flat"):
        assert item.enabled and not item.needs_reauth
        assert item.identity == sha256(encode([account, org])).hexdigest()
        assert reveal(vault, item) == secret
        with pytest.raises(VaultError):
            reveal(vault, item, remote=True)
    else:
        assert not item.enabled and item.needs_reauth and not item.identity
        with pytest.raises(VaultError):
            reveal(vault, item)
        with pytest.raises(VaultError):
            vault.edit(
                "opencode", item.connection_id, expected_revision=1, enabled=True
            )


@pytest.mark.parametrize("kind", ["key", "api"])
def test_legacy_custom_key_retains_all_models_pending_endpoint_approval(site, kind):
    url = "https://service.invalid/v1"
    profile = {
        "kind": "custom",
        "provider": "ct-custom",
        "base_url": url,
        "model_id": "one",
        "model_ids": ["one", "two"],
    }
    vault, item = migrated_native(
        site, profile, {"type": kind, "key": secrets.token_urlsafe()}
    )
    assert item.purpose == "api_key" and not item.enabled and not item.remote_allowed
    assert (
        item.pending_approval
        and item.protocol == "openai_chat"
        and item.base_url == url
    )
    assert [model.id for model in item.models] == ["one", "two"]
    with pytest.raises(VaultError):
        reveal(vault, item)


def test_edit_provider_metadata_cannot_publish_existing_login_material(site):
    from personal_credentials import Model

    vault = user(site)
    item, raw = account(vault)
    edits: list[dict] = [
        {"alias": "accidental-" + raw},
        {"models": [Model(id="model", label=raw)]},
        {"effort_overrides": {"model": [raw]}},
    ]
    for edit in edits:
        with pytest.raises(VaultError):
            vault.edit("opencode", item.connection_id, expected_revision=1, **edit)
        assert vault.list("opencode").connections == [item]
        assert raw.encode() not in vault._manifest("opencode").read_bytes()
    assert reveal(vault, item) == raw


@pytest.mark.parametrize("replacement", ["api_key", "anonymous"])
@pytest.mark.parametrize("field", ["alias", "model"])
def test_replacement_cannot_publish_previous_key(site, replacement, field):
    from personal_credentials import Model

    vault = user(site)
    old = {"type": "api", "key": secrets.token_urlsafe()}
    item = vault.create(
        "opencode",
        Profile(alias="old", kind="console", provider="opencode", purpose="api_key"),
        old,
        expected_revision=1,
    )
    before = tree(site)
    profile = Profile(
        kind="custom",
        provider="ct-custom",
        alias=old["key"] if field == "alias" else "new",
        purpose=replacement,
        endpoint_id=str(uuid4()),
        base_url="https://model.example.invalid/v1",
        protocol="openai_chat",
        models=[Model(id="demo", label=old["key"] if field == "model" else None)],
    )
    secret = (
        {"type": "api", "key": secrets.token_urlsafe()}
        if replacement == "api_key"
        else None
    )
    with pytest.raises(VaultError):
        vault.replace(
            "opencode",
            item.connection_id,
            profile,
            secret,
            expected_revision=item.revision,
        )
    assert tree(site) == before
    assert reveal(vault, item) == old


def execution_material(vault, item, remote):
    from types import SimpleNamespace

    from personal_connections import Operation
    from personal_connections.rotation import bind

    ctx = Operation(vault.owner_id, "dsh", None, item, item, remote, lambda: None)
    return bind(SimpleNamespace(closed=False, auth=None), vault, ctx)


def test_old_dsh_official_key_retains_its_own_grant(site):
    from dsh_cli.profiles import Profile as DshProfile
    from dsh_cli.profiles import Settings as DeepSeek

    source = site.parent / "source"
    make_legacy(source, all_backups=False)
    folder = next((source / "dsh-home").iterdir())
    config = DeepSeek.read(folder)
    value = secrets.token_urlsafe()
    ref = uuid4().hex
    write_private(folder / "secrets" / (ref + ".json"), value)
    profile = DshProfile(
        alias="Private", kind="api_key", secret=ref, stamp=config.stamp(value)
    )
    config.connections.append(profile)
    config.save(folder)
    store = user(site, legacy=True)
    migrate_connections(source, store.home, store.owner_id, site)
    active = store.list("dsh").connections[-1]
    assert (
        active.connection_id == profile.id
        and active.enabled
        and not active.needs_reauth
    )
    for remote in (False, True):
        assert execution_material(store, active, remote)[1] == value


@pytest.mark.parametrize("length", [246, 247, 256])
def test_migrate_full_length_opencode_effort_keys(site, length):
    raw = "m" * length
    native = "ct-custom/" + raw
    profile = {
        "kind": "custom",
        "provider": "ct-custom",
        "base_url": "https://model.example.invalid/v1",
        "model_id": raw,
        "imported_efforts": {
            native: {"variants": {"low": {"body": {"reasoning_effort": "low"}}}}
        },
        "effort_overrides": {native: ["default", "high"]},
    }
    _, item = migrated_native(
        site, profile, {"type": "api", "key": secrets.token_urlsafe()}
    )
    assert item.pending_approval and not item.enabled
    assert [m.id for m in item.models] == [raw]
    assert item.imported_efforts == profile["imported_efforts"]
    assert item.effort_overrides == profile["effort_overrides"]
