"""MU-06, MU-07 and MU-10. Only isolated homes, synthetic accounts and offline copies."""

import json
import os
import secrets
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from typing import cast
from uuid import uuid4

import pytest

from harness_plugins.registry import Registry
from identity.storage import SystemStore
from personal_credentials import (
    Harness,
    Profile,
    Vault,
    VaultError,
    initialize_connections,
    keys,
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
    if os.name == "nt":
        # Known Folder lookup ignores XDG_CONFIG_HOME on Windows.
        monkeypatch.setattr(
            keys, "user_config_path", lambda name, **kw: tmp_path / "host-config" / name
        )
    monkeypatch.setenv(keys.ENV, str(external / "master.json"))
    return instance


def user(instance):
    identifier = str(uuid4())
    folder = instance / "users" / identifier
    folder.mkdir(mode=0o700, parents=True)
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


def reveal(vault, item, *, authorized=True):
    return vault.reveal(
        "opencode",
        item.connection_id,
        expected_revision=item.revision,
        identity_version=item.identity_version,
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


def replace_with_link(path: Path, *, directory: bool = False):
    original = path.rename(path.with_name("original"))
    try:
        path.symlink_to(original, target_is_directory=directory)
    except OSError as exc:
        if os.name != "nt" or exc.winerror != 1314:
            raise
        if not directory:
            pytest.skip("Windows account cannot create a file symlink (WinError 1314)")
        # Preserve the valid ciphertext and exercise parent reparse-point checks.
        import_module("_winapi").CreateJunction(str(original), str(path))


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
        replace_with_link(key)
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
    )
    assert reveal(vault, renamed) == secret
    with pytest.raises(VaultError, match="REVISION_CONFLICT"):
        reveal(vault, item)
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
        replace_with_link(file)
    if damage == "hardlink":
        os.link(file, file.with_name("shared"))
    if damage == "parent":
        replace_with_link(file.parent, directory=True)
    with pytest.raises(VaultError) as error:
        reveal(vault, item)
    assert raw not in str(error.value)
    with pytest.raises(VaultError):
        verify_connections(vault.home, vault.owner_id, site)


def registered_users(site):
    store = SystemStore(site).open()
    try:
        # Offline maintenance covers every owned ciphertext, including old
        # files in the demo workspace. A visitor gets no connection API.
        vaults = [user(site), user(site)]
        with store.transaction() as db:
            for vault, role in zip(vaults, ("admin", "user"), strict=True):
                email = (
                    vault.owner_id + "@example.test"
                    if role == "admin"
                    else "demo:" + vault.owner_id
                )
                db.execute(
                    """INSERT INTO users(id,email,email_key,password_hash,role,state,created_at,password_changed_at,is_demo)
                            VALUES(?,?,?,'opaque',?,'active',1,1,?)""",
                    (vault.owner_id, email, email, role, role == "user"),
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
    other = vault.create("codex", spec, data, expected_revision=2)
    replacement = secrets.token_urlsafe()
    next_item = vault.replace(
        "codex", initial.connection_id, spec, replacement, expected_revision=1
    )
    assert other in vault.list("codex").connections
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
