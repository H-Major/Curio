"""OpenCode's private volatile store. Each answer gets an immutable checkpoint.

Only the plugin can hydrate this native format, always inside a fresh profile.
Only the immutable database and WAL slots cross worker boundaries.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, replace

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from acp_proxy.history import Attempt, CannotResume, Transcript, signature
from harness_plugins import agent
from opencode.client import options
from personal_credentials.safe import encode

from ..process import target
from ..turn import Turn


def identity(ctx, model):
    # The same connection may expose distinct billing services (Zen/Go).
    return signature(
        [ctx.program.fingerprint, ctx.profile.provider, model.source, model.billing]
    )


def paths():
    name = str(target().paths.data / "opencode/opencode.db")
    return (name, name + "-wal")


@dataclass(frozen=True, repr=False)
class Storage:
    key: bytes
    pages: tuple
    cwd: str
    profile: str | None = None

    @classmethod
    def seal(cls, files, ref, *, cwd=None, profile=None):
        if not files.get(paths()[0]) or not set(files) <= set(paths()):
            return None
        cwd = cwd or target().paths.work
        key = AESGCM.generate_key(bit_length=256)
        cipher = AESGCM(key)
        return cls(
            key,
            tuple(
                cipher.encrypt(
                    bytes([i]) * 12,
                    files.get(path, b""),
                    encode([ref.session, ref.digest, ref.identity, cwd, profile, i]),
                )
                for i, path in enumerate(paths())
            ),
            cwd,
            profile,
        )

    def mount(self, image, ref):
        image.files.update(self.unseal(ref))

    def unseal(self, ref):
        # Authenticate against the original ACP directory and the DB/WAL slot.
        # Select both destinations solely from the fresh guest layout.
        cipher = AESGCM(self.key)
        files = {}
        for i, (path, value) in enumerate(zip(paths(), self.pages, strict=True)):
            restored = cipher.decrypt(
                bytes([i]) * 12,
                value,
                encode([ref.session, ref.digest, ref.identity, self.cwd, self.profile, i]),
            )
            if restored:
                files[path] = restored
        return files


async def relocate(ctx, ref, state, *, cwd=None):
    """Move only a disposable copy. The actual ACP worker gets a clean profile."""
    from .runtime import Manager, plan

    if not re.fullmatch(r"ses_[a-zA-Z0-9_-]+", ref.session):
        raise CannotResume
    cwd = cwd or target().paths.work
    path = "session/" + ref.session
    api = Manager(ctx)  # Offline. No inference, workspace or tool grants.
    cfg = plan(ctx)
    state.mount(cfg, ref)
    cfg.volatile = paths()

    async def check(directory):
        row = await api.call(path)
        if (
            not isinstance(row, dict)
            or row.get("id") != ref.session
            or row["location"]["directory"] != directory
        ):
            raise CannotResume

    try:
        await api.start(cfg)
        await check(state.cwd)
        ctx.authorize()
        await api.call(path + "/move", {"directory": cwd})
        await check(cwd)
        child = api.run.process
        assert child and child.stdin
        child.stdin.close()
        async with asyncio.timeout(3):
            files = await api.run.collect()
        if not files.get(paths()[0]) or not set(files) <= set(paths()):
            raise CannotResume
        return files
    finally:
        await api.run.close()


async def prepare(image, turn, ctx):
    native = turn.native
    if not native:
        return
    if native.source:
        if not isinstance(native.state, Storage):
            raise CannotResume
        if native.source.identity != identity(ctx, turn.model):
            raise CannotResume
        try:
            if native.state.cwd == target().paths.work:
                native.state.mount(image, native.source)
            else:
                image.files.update(await relocate(ctx, native.source, native.state))
        except Exception:  # noqa: BLE001 - offline preparation never sends a prompt
            ctx.authorize()
            raise CannotResume from None
    if not (turn.reader or turn.token or turn.private or turn.images):
        image.volatile = paths()


async def checkpoint(client, ref, *, profile=None):
    # Stop the CLI before collecting its database and WAL together. Missing,
    # oversized and unclean checkpoints are optional misses, never turn failures.
    try:
        async with asyncio.timeout(2):
            client.proc.stdin.close()
            files = await client.runtime.run.collect()
            operations = client.runtime.turn.operations
            if operations and any(
                operations.token.encode() in raw for raw in files.values()
            ):
                return None
            return Storage.seal(files, ref, profile=profile)
    except Exception:  # noqa: BLE001 - a missing checkpoint cannot invalidate a completed answer
        return None


async def restore(client, ref, *, fork):
    caps = client.capabilities
    if (
        ref.identity != identity(client.runtime.ctx, client.runtime.turn.model)
        or not caps.load_session
    ):
        raise CannotResume
    sid = ref.session
    if fork:
        if not caps.session_capabilities or caps.session_capabilities.fork is None:
            raise CannotResume
        # This database is frozen at the selected answer. It can have no
        # later turns, even if the parent is currently generating another one.
        reply = await client.conn.fork_session(
            session_id=sid, cwd=client.runtime.cwd, mcp_servers=[]
        )
        sid = reply.session_id
        if not sid or sid == ref.session:
            raise CannotResume
    loaded = Transcript(ref)
    client.replay = (sid, loaded)
    try:
        reply = await client.conn.load_session(
            cwd=client.runtime.cwd, session_id=sid, mcp_servers=client.servers()
        )
    finally:
        client.replay = None
    if not loaded.exact():
        raise CannotResume
    mode = options(reply).get("mode")
    client.mode = mode.current_value if mode else None
    client.agent = agent.confirm(
        client.runtime.expected_agent, agent.identity(client.program, reply)
    )
    client.sessions.add(sid)
    return sid


async def fork_at(ctx, model, effort, ref, state, attempt):
    """Only a local database can change here. No model service is connected."""
    from .runtime import client, native_id

    if not isinstance(state, Storage) or ref.identity != identity(ctx, model):
        return None
    turn = Turn(
        model,
        effort,
        False,
        "",
        None,
        None,
        None,
        native=Attempt(source=ref, state=state),
    )
    try:
        async with asyncio.timeout(35), client(ctx, None, turn, fork=True) as (c, sid):
            await c.select(sid, native_id(ctx.profile, model), effort)
            child = replace(ref, session=sid)
            saved = await checkpoint(c, child, profile=state.profile)
            ctx.authorize()
            if saved:
                attempt.state = saved
                return child
    except Exception:  # noqa: BLE001 - fresh offline profile discarded without submission
        ctx.authorize()
    return None


async def remember(client, sid, turn, route):
    if (
        not turn.native
        or turn.private
        or turn.reader
        or turn.images
        or route.transcript.rounds != 1
        or not (route.transcript.path or "").endswith("/chat/completions")
        or client.record.unsafe
        or not client.capabilities.load_session
    ):
        return
    staged = Attempt(auth=turn.native.auth)
    client.record.save(sid, identity(route.ctx, turn.model), staged)
    if staged.completed:
        state = await checkpoint(client, staged.completed)
        if state:
            turn.native.completed = staged.completed
            turn.native.state = state
