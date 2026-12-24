"""Optional version references. No transcript, tokens, or task grants in storage."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
from collections import OrderedDict
from dataclasses import asdict, dataclass

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from personal_credentials import safe
from personal_credentials.keys import b64, unb64

FORMAT = "curio/acp-position/v1"


def signature(value):
    return hashlib.sha256(safe.encode(value)).hexdigest()


def scope(grant, target):
    """A different model alone need not invalidate a compatible native history."""
    item = asdict(target)
    item.pop("model")
    if target.development:
        directory = json.loads(target.development)
        directory.pop("native_model", None)
        item["development"] = directory
    return signature([asdict(grant), item])


@dataclass(frozen=True, repr=False)
class Reference:
    session: str
    digest: str
    size: int
    identity: str
    materials: tuple = ()

    def allows(self, auth):
        return set(self.materials).issubset(auth)


@dataclass(repr=False)
class Attempt:
    """In-memory only. Never attached to a public snapshot or durable request."""

    source: Reference | None = None
    completed: Reference | None = None
    resume: bool = False
    state: object | None = None
    delivered: bool = False
    prefix_rejected: bool = False
    auth: tuple = ()


class CannotResume(Exception):
    """A prepared session was lost BEFORE submitting the prompt."""


class History:
    def __init__(self, store, owner, library):
        self.root = store.root / "acp-positions"
        self.owner = safe.owner(owner)
        # Disposable sandbox storage is private to the plugin and workspace.
        # Never persist the native database or include it in backups.
        self.volatile = OrderedDict()
        self.key = hmac.digest(
            store.secret, safe.encode([FORMAT, owner, library]), "sha256"
        )

    def folder(self, branch, create=False):
        path = self.root
        for part in (None, self.owner, safe.owner(branch)):
            if part:
                path /= part
            try:
                safe.directory(path, create=create)
            except FileExistsError:
                safe.directory(path)
        return path

    @staticmethod
    def aad(binding, branch, version):
        return safe.encode([FORMAT, binding, branch, version])

    def get(self, binding, branch, version):
        if not branch or not version:
            return None
        try:
            path = self.folder(branch) / safe.owner(version)
            data = unb64(safe.decode(safe.read(path, limit=128 * 1024)))
            raw = AESGCM(self.key).decrypt(
                data[:12], data[12:], self.aad(binding, branch, version)
            )
            item = safe.decode(raw)
            item["materials"] = tuple(tuple(row) for row in item["materials"])
            return Reference(**item)
        except Exception:  # noqa: BLE001 - unreadable or out-of-scope references are misses
            return None

    def retain(self, binding, branch, version, ref: Reference, state):
        if state is None:
            self.put(binding, branch, version, ref)
            return
        self.volatile[binding, branch, version] = (ref, state)
        while len(self.volatile) > 8:
            self.volatile.popitem(last=False)

    def lookup(self, binding, branch, version, *, persistent):
        entry = self.volatile.get((binding, branch, version))
        if entry:
            return entry
        return (self.get(binding, branch, version) if persistent else None), None

    def put(self, binding, branch, version, ref: Reference):
        try:
            raw = safe.encode(asdict(ref))
            if len(raw) > 80 * 1024:
                return
            iv = os.urandom(12)
            sealed = AESGCM(self.key).encrypt(
                iv, raw, self.aad(binding, branch, version)
            )
            safe.write(
                self.folder(branch, True) / safe.owner(version), b64(iv + sealed)
            )
        except (OSError, ValueError, safe.VaultError):
            return  # A committed answer must remain successful.

    def forget(self, branch, version=None):
        """Unlink our references only. No native session/delete, even for an orphan."""
        for key in list(self.volatile):
            if key[1] == branch and (version is None or key[2] == version):
                del self.volatile[key]
        try:
            folder = self.folder(branch)
            for f in [folder / safe.owner(version)] if version else folder.iterdir():
                safe.regular(f)
                f.unlink()
            if not version:
                folder.rmdir()
        except (OSError, ValueError, safe.VaultError):
            return


class Transcript:
    """Match live and load-session events without retaining original tool bodies.

    ACP may re-chunk text and assign new message IDs after a fork. Only the
    boundary between complete messages is relevant, never byte offsets.
    """

    def __init__(self, wanted: Reference | None = None):
        self.wanted = wanted
        self.digest = ""
        self.size = 0
        self.role = None
        self.text = hashlib.sha256()
        self.message = None
        self.cursor = None
        self.before = None
        self.matched = False
        self.extra = False
        self.unsafe = False
        self.tools = {}

    def finish(self):
        if self.role:
            self.digest = signature([self.digest, self.role, self.text.hexdigest()])
            self.text = hashlib.sha256()
            self.role = None
        if self.wanted and self.digest == self.wanted.digest and not self.unsafe:
            self.matched = True

    def chunk(self, role, text, identifier=None):
        if not isinstance(text, str):
            self.unsafe = True
            return
        if self.role != role or (
            identifier and self.message and self.message != identifier
        ):
            self.finish()
            if self.matched and not self.extra:
                self.extra = True
                self.before = identifier if role == "user" else None
            self.role = role
        self.message = identifier
        data = text.encode()
        self.text.update(data)
        self.size += len(data)

    def observe(self, update):
        kind = update.get("sessionUpdate")
        if kind in ("user_message_chunk", "agent_message_chunk"):
            block = update.get("content") or {}
            if block.get("type") != "text":
                self.unsafe = True
                return
            self.chunk(
                "user" if kind.startswith("user") else "assistant",
                block.get("text"),
                update.get("messageId"),
            )
        elif kind == "cursor_update":
            anchor = update.get("anchor") or {}
            # A replay can describe the same boundary after the answer
            # or before the very first excluded user message.
            before_next = (
                self.before
                and anchor.get("position") == "before"
                and anchor.get("messageId") == self.before
                and anchor.get("type") == "user_message"
            )
            after_answer = (
                self.message
                and anchor.get("position") == "after"
                and anchor.get("type", "agent_message") == "agent_message"
                and anchor.get("messageId") == self.message
                and not self.extra
                and self.role == "assistant"
                and self.wanted
                and self.wanted.digest
                == signature([self.digest, self.role, self.text.hexdigest()])
            )
            if before_next or after_answer:
                cursor = update.get("cursorId")
                self.cursor = (
                    cursor
                    if isinstance(cursor, str)
                    and 0 < len(cursor) <= 4096
                    and isinstance((update.get("capabilities") or {}).get("fork"), dict)
                    else None
                )
        elif kind in ("tool_call", "tool_call_update"):
            self.finish()
            if self.matched:
                self.extra = True
            key = update.get("toolCallId")
            if not key:
                self.unsafe = True
                return
            fields = self.tools.setdefault(key, {})
            for name in ("kind", "rawInput", "rawOutput", "content"):
                if name in update and update[name] is not None:
                    raw = safe.encode(update[name])
                    self.size += len(raw)
                    fields[name] = hashlib.sha256(raw).hexdigest()
            if update.get("status") in ("completed", "failed", "cancelled"):
                self.digest = signature(
                    [self.digest, "tool", update["status"], self.tools.pop(key)]
                )
        elif kind not in (
            "session_info_update",
            "available_commands_update",
            "usage_update",
            "config_option_update",
            "current_mode_update",
            "plan",
        ):
            self.unsafe = True

    def exact(self):
        self.finish()
        return self.matched and not self.extra and not self.unsafe and not self.tools

    def live(self, source):
        self.finish()
        if source:
            self.digest, self.size = source.digest, source.size
        self.wanted = None
        self.matched = self.extra = False
        self.message = None

    def save(self, sid, identity, attempt):
        if self.role != "assistant" or self.tools or self.unsafe:
            return
        self.finish()
        attempt.completed = Reference(
            sid, self.digest, self.size, identity, attempt.auth
        )
