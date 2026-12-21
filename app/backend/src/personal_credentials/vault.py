"""Personal connection operations. Caller owns the user lease and site authorization."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from harness_plugins.registry import BUILTINS

from .keys import Keyring
from .models import HARNESSES, Connection, Harness, Manifest, Model, Profile
from .safe import (
    VaultError,
    check,
    decode,
    directory,
    encode,
    gate,
    owner,
    protected,
    read,
    regular,
    sync,
    write,
)

Authorize = Callable[[Connection], bool]


def check_metadata(item: Profile, secret):
    """Catch credential material accidentally used as an alias, URL or model ID."""
    public = encode(item.model_dump())

    def values(obj):
        if isinstance(obj, str):
            yield obj
        elif isinstance(obj, dict):
            for name, value in obj.items():
                if isinstance(value, dict) or name.lower() in (
                    "key",
                    "token",
                    "openai_api_key",
                    "api_key",
                    "refresh",
                    "access",
                    "id_token",
                    "refresh_token",
                    "access_token",
                    "antigravity-oauth-token-unified",
                    "antigravity-oauth-token-unified-session",
                ):
                    yield from values(value)

    for text in values(secret):
        if text:
            needle = encode(text)
            check((needle[1:-1] if len(text) >= 8 else needle) not in public)


def changed(entry: Connection, **fields) -> Connection:
    return Connection.model_validate(
        {
            **entry.model_dump(),
            "rotation_base_revision": None,
            **fields,
            "revision": entry.revision + 1,
        }
    )


class Vault:
    @protected
    def __init__(self, instance: Path, owner_id: str):
        self._bind(instance, owner_id, instance.absolute() / "users" / owner(owner_id))
        directory(self.instance / "users", private=False)

    @classmethod
    def _stage(cls, instance: Path, owner_id: str, home: Path):
        result = cls.__new__(cls)
        result._bind(instance, owner_id, home.absolute())
        return result

    def _bind(self, instance: Path, owner_id: str, home: Path):
        self.instance = directory(instance.absolute(), private=False)
        self.owner_id = owner(owner_id)
        self.home = directory(home)
        self._staged: list[Connection] | None = None
        self._retired: list[Connection] | None = None

    def _manifest(self, harness_id: Harness, *, create=False):
        check(harness_id in HARNESSES or harness_id == "fake")
        directory(self.home)
        root = directory(self.home / "connections", create=create)
        return directory(root / harness_id, create=create) / "connections.json"

    @protected
    def list(self, harness_id: Harness) -> Manifest:
        return self._decode(harness_id, read(self._manifest(harness_id)))

    def _decode(self, harness_id, raw):
        manifest = Manifest.model_validate(decode(raw))
        check(manifest.owner_id == self.owner_id and manifest.harness_id == harness_id)
        if (
            spec := BUILTINS.get(harness_id)
        ) is not None and spec.features.connections == "single":
            check(manifest.activation_revision <= manifest.revision)
            check(all(c.revision <= manifest.revision for c in manifest.connections))
        return manifest

    def _commit(self, prior: Manifest, *, items=None, enabled=None):
        result = Manifest(
            owner_id=self.owner_id,
            harness_id=prior.harness_id,
            revision=prior.revision + 1,
            activation_revision=prior.activation_revision
            + int(enabled is not None and prior.enabled != enabled),
            enabled=prior.enabled if enabled is None else enabled,
            connections=prior.connections if items is None else items,
        )
        check(prior == self.list(prior.harness_id), "REVISION_CONFLICT")
        write(self._manifest(prior.harness_id), result.model_dump())
        return result

    @protected
    def set_enabled(
        self, harness_id: Harness, enabled: bool, *, expected_revision: int
    ) -> Manifest:
        previous = self.list(harness_id)
        check(previous.revision == expected_revision, "REVISION_CONFLICT")
        return self._commit(previous, enabled=enabled)

    @protected
    def rollback_activation(self, changed: Manifest, previous: Manifest):
        """Undo exactly the unacknowledged toggle if the audit commit failed."""
        check(
            changed == self.list(previous.harness_id)
            and previous.model_copy(
                update={
                    "revision": previous.revision + 1,
                    "activation_revision": previous.activation_revision
                    + int(previous.enabled != changed.enabled),
                    "enabled": changed.enabled,
                }
            )
            == changed,
            "REVISION_CONFLICT",
        )
        write(self._manifest(previous.harness_id), previous.model_dump())

    def _binding(self, h: Harness, item: Connection):
        # Include immutable target details and ref, so a metadata-only swap of
        # destinations or a replay into a replacement file cannot authenticate.
        return [
            self.owner_id,
            h,
            item.connection_id,
            item.purpose,
            1,
            item.identity_version,
            item.provider,
            item.kind,
            item.identity,
            item.endpoint_id,
            item.base_url,
            item.protocol,
            item.credential_ref,
            *([item.intranet_pin] if item.intranet_pin else []),
        ]

    def _path(self, item: Connection, *, create=False):
        check(item.credential_ref)
        directory(self.home)
        vault = directory(self.home / "vault", create=create)
        return directory(vault / item.connection_id, create=create) / str(
            item.credential_ref
        )

    def _seal(
        self, h: Harness, item: Connection, secret, *, ring: Keyring | None = None
    ):
        check(isinstance(secret, (dict, str)) and secret)
        check(len(encode(secret)) <= 2 * 1024**2)
        check_metadata(item, secret)
        ring = ring or Keyring(self.instance, self.home, initialize=True)
        binding = self._binding(h, item)
        blob = ring.seal(secret, binding)
        path = self._path(item, create=True)
        write(path, blob, new=True)
        if self._staged is not None:
            self._staged.append(item)
        kid, recovered = ring.open(path, binding)
        check(kid == blob["key_id"] and recovered == secret)

    def _read(self, h: Harness, item: Connection, ring: Keyring | None = None):
        ring = ring or Keyring(self.instance, self.home)
        return ring.open(self._path(item), self._binding(h, item))

    def _remove(self, item: Connection):
        if item.credential_ref:
            try:
                path = self._path(item)
                regular(path)
                path.unlink()
            except FileNotFoundError:
                # A confirmed disconnect can retire a reference whose blob is lost.
                return
            sync(path.parent)

    @contextmanager
    def publication(self, h: Harness, after_commit: Callable[[], None]):
        """Undo one manifest switch if the enclosing system audit commit fails.

        Caller holds the instance authorization gate. No awaits, driver calls
        or unrelated writes may occur in this short synchronous region.
        """
        with gate:
            check(self._staged is None)
            previous = self.list(h)
            staged, retired = [], []
            self._staged, self._retired = staged, retired
            try:
                yield
            except BaseException:
                current = self.list(h)
                if current != previous:
                    check(
                        current.revision == previous.revision + 1, "REVISION_CONFLICT"
                    )
                    write(self._manifest(h), previous.model_dump())
                for item in staged:
                    self._remove(item)
                raise
            else:
                after_commit()
                for item in retired:
                    self._remove(item)
            finally:
                self._staged = self._retired = None

    def _replace(self, manifest: Manifest, old: Connection, new: Connection | None):
        items = [
            new if c == old else c for c in manifest.connections if c != old or new
        ]
        self._commit(manifest, items=items)
        if new is None or old.credential_ref != new.credential_ref:
            if self._retired is not None:
                self._retired.append(old)
            else:
                self._remove(old)

    def _find(self, h: Harness, connection_id: str, expected_revision: int):
        manifest = self.list(h)
        item = next(
            (p for p in manifest.connections if p.connection_id == connection_id), None
        )
        if item is None:
            raise VaultError("NOT_FOUND")
        check(item.revision == expected_revision, "REVISION_CONFLICT")
        return manifest, item

    def _new(self, manifest: Manifest, profile: Profile, secret):
        harness_id = manifest.harness_id
        check(
            type(profile) is Profile
            and profile.purpose != "host"
            and not profile.pending_approval
        )
        check((secret is None) == (profile.purpose == "anonymous"))
        # Codex logout has no connection ID. Never reuse an If-Match value
        # from the old occupant, including after disconnect and recreation.
        # A fresh manifest has only activation changes before its first login.
        revision = 1
        if (
            harness_id != "fake"
            and BUILTINS.require(harness_id).features.connections == "single"
            and (
                manifest.connections
                or manifest.revision != manifest.activation_revision
            )
        ):
            revision = manifest.revision + 1
        return Connection(
            **profile.model_dump(),
            revision=revision,
            connection_id=uuid4().hex
            if harness_id != "fake" and BUILTINS.require(harness_id).features.compact_id
            else str(uuid4()),
            credential_ref=uuid4().hex if secret is not None else None,
        )

    @protected
    def create(
        self, harness_id: Harness, profile: Profile, secret, *, expected_revision: int
    ) -> Connection:
        manifest = self.list(harness_id)
        check(manifest.revision == expected_revision, "REVISION_CONFLICT")
        check(
            harness_id == "fake"
            or BUILTINS.require(harness_id).features.connections == "multiple"
            or not manifest.connections,
            "REVISION_CONFLICT",
        )
        item = self._new(manifest, profile, secret)
        if secret is not None:
            self._seal(harness_id, item, secret)
        self._commit(manifest, items=[*manifest.connections, item])
        return item

    @protected
    def check_replacement(self, harness_id: Harness, old: Connection, profile: Profile):
        """Guard user input before inspection and the final catalog before publication."""
        if old.credential_ref:
            check_metadata(profile, self._read(harness_id, old)[1])

    @protected
    def replace(
        self,
        harness_id: Harness,
        connection_id: str,
        profile: Profile,
        secret,
        *,
        expected_revision: int,
    ) -> Connection:
        """A fresh authorization always gets its own identity, even under the same alias."""
        manifest, old = self._find(harness_id, connection_id, expected_revision)
        item = self._new(manifest, profile, secret)
        self.check_replacement(harness_id, old, item)
        if secret is not None:
            self._seal(harness_id, item, secret)
        self._replace(manifest, old, item)
        return item

    @protected
    def edit(
        self,
        harness_id: Harness,
        connection_id: str,
        *,
        expected_revision: int,
        alias: str | None = None,
        enabled: bool | None = None,
        remote_allowed: bool | None = None,
        effort_overrides: dict | None = None,
        models: list[Model] | None = None,
    ) -> Connection:
        manifest, item = self._find(harness_id, connection_id, expected_revision)
        fields = {
            "alias": alias,
            "enabled": enabled,
            "remote_allowed": remote_allowed,
            "effort_overrides": effort_overrides,
            "models": models,
        }
        updated = changed(item, **{k: v for k, v in fields.items() if v is not None})
        if item.credential_ref and any(
            value is not None for value in (alias, models, effort_overrides)
        ):
            check_metadata(updated, self._read(harness_id, item)[1])
        self._replace(manifest, item, updated)
        return updated

    def _allowed(
        self,
        h: Harness,
        cid: str,
        revision: int,
        identity_version: int,
        remote: bool,
        authorize: Authorize,
    ):
        manifest, item = self._find(h, cid, revision)
        check(
            manifest.enabled
            and item.enabled
            and not item.needs_reauth
            and not item.pending_approval
            and (not remote or item.remote_allowed)
            and item.identity_version == identity_version
            and authorize(item) is True,
            "PERMISSION_DENIED",
        )
        return manifest, item

    @protected
    def reveal(
        self,
        harness_id: Harness,
        connection_id: str,
        *,
        expected_revision: int,
        identity_version: int,
        remote: bool,
        authorize: Authorize,
    ):
        _, item = self._allowed(
            harness_id,
            connection_id,
            expected_revision,
            identity_version,
            remote,
            authorize,
        )
        if item.purpose == "anonymous":
            return None
        return self._read(harness_id, item)[1]

    @protected
    def inspect_disabled(
        self,
        harness_id: Harness,
        connection_id: str,
        *,
        expected_revision: int,
        remote: bool,
        authorize: Authorize,
    ):
        """Only for the explicit enable command. Never authorizes a task."""
        manifest, item = self._find(harness_id, connection_id, expected_revision)
        check(
            manifest.enabled
            and not item.enabled
            and not item.needs_reauth
            and not item.pending_approval
            and (not remote or item.remote_allowed)
            and authorize(item) is True,
            "PERMISSION_DENIED",
        )
        return None if item.purpose == "anonymous" else self._read(harness_id, item)[1]

    @protected
    def verified_edit(
        self,
        harness_id: Harness,
        item: Connection,
        *,
        models: list[Model],
        alias: str | None,
        secret,
        identity: str | None,
        remote: bool,
        authorize: Authorize,
    ) -> Connection:
        """Re-enable only the checked connection. A refreshed grant must have the same identity."""
        manifest, current = self._find(harness_id, item.connection_id, item.revision)
        check(
            current == item
            and manifest.enabled
            and not item.needs_reauth
            and not item.pending_approval
            and (not remote or item.remote_allowed)
            and authorize(current) is True,
            "PERMISSION_DENIED",
        )
        check(
            item.purpose != "oauth" or item.identity and identity == item.identity,
            "PERMISSION_DENIED",
        )
        update = changed(
            item,
            enabled=True,
            models=models,
            alias=alias or item.alias,
            credential_ref=uuid4().hex if secret is not None else item.credential_ref,
        )
        if item.credential_ref:
            check_metadata(update, self._read(harness_id, item)[1])
        if secret is not None:
            check(item.purpose == "oauth", "PERMISSION_DENIED")
            self._seal(harness_id, update, secret)
        check(authorize(current) is True, "PERMISSION_DENIED")
        self._replace(manifest, current, update)
        return update

    @protected
    def refresh(
        self,
        harness_id: Harness,
        connection_id: str,
        secret,
        *,
        expected_revision: int,
        identity_version: int,
        identity: str,
        endpoint_id: str | None,
        remote: bool,
        authorize: Authorize,
        models: list[Model] | None = None,
    ) -> Connection:
        manifest, item = self._allowed(
            harness_id,
            connection_id,
            expected_revision,
            identity_version,
            remote,
            authorize,
        )
        check(
            item.purpose == "oauth"
            and item.identity
            and item.identity == identity
            and item.endpoint_id == endpoint_id,
            "PERMISSION_DENIED",
        )
        self._read(harness_id, item)
        updated = changed(
            item,
            credential_ref=uuid4().hex,
            models=models if models is not None else item.models,
            rotation_base_revision=item.execution_revision if models is None else None,
        )
        self._seal(harness_id, updated, secret)
        check(authorize(item) is True, "PERMISSION_DENIED")
        self._replace(manifest, item, updated)
        return updated

    @protected
    def disconnect(
        self, harness_id: Harness, connection_id: str, *, expected_revision: int
    ):
        manifest, item = self._find(harness_id, connection_id, expected_revision)
        self._replace(manifest, item, None)
