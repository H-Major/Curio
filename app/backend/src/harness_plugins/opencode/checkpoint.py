"""Optional, bounded ACP checkpoints for a single-use personal OpenCode profile."""

from __future__ import annotations

import asyncio
from pathlib import Path

from acp_proxy.history import Attempt, CannotResume, signature
from isolation.opencode import history
from isolation.platforms.native.session import read_outputs


def settings_signature(env, approval):
    config = Path(env.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "opencode"
    paths = [
        config / name
        for name in (
            "opencode.json",
            "opencode.jsonc",
            "AGENTS.md",
            "plugins",
            "skills",
            "agents",
        )
    ]
    for key in ("OPENCODE_CONFIG", "OPENCODE_CONFIG_DIR"):
        if env.get(key):
            paths.append(Path(env[key]))
    markers = []
    for path in paths:
        try:
            st = path.stat()
            markers.append(
                (str(path), st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)
            )
        except OSError:
            markers.append((str(path), None))
    return signature([markers, env.get("OPENCODE_CONFIG_CONTENT"), approval])


class Checkpoint:
    def __init__(self, launch):
        self.identity = None
        self.root = launch.root / "opencode"
        self.settings = settings_signature(launch.env, launch.approval_mode)

    async def prepare(self, ctx, turn, cwd):
        self.identity = history.identity(ctx, turn.model)
        native = turn.native
        if not native or not native.source:
            return
        state, ref = native.state, native.source
        if (
            not isinstance(state, history.Storage)
            or ref.identity != self.identity
            or state.profile != self.settings
        ):
            raise CannotResume
        try:
            files = (
                state.unseal(ref)
                if state.cwd == cwd
                else await history.relocate(ctx, ref, state, cwd=cwd)
            )
            ctx.authorize()
            self.root.mkdir(mode=0o700, exist_ok=True)
            for key in history.paths():
                if key in files:
                    with (self.root / Path(key).name).open("xb") as out:
                        out.write(files[key])
        except Exception:  # noqa: BLE001 - never sent a prompt; rebuild from Curio's transcript
            ctx.authorize()
            raise CannotResume from None

    def _snapshot(self, keys, secret, reader_token):
        # Share the native runtime's size budget, regular-file and link checks.
        slots = {str(self.root / Path(key).name): key for key in keys}
        files = read_outputs(self.root.parent, slots, volatile=True)
        sensitive = [reader_token]
        if isinstance(secret, dict):
            sensitive.extend(secret.get(key) for key in ("access", "refresh", "key"))
        if any(
            value.encode() in data
            for value in sensitive
            if isinstance(value, str) and value
            for data in files.values()
        ):
            return None
        return {slots[path]: data for path, data in files.items()}

    async def save(self, client, turn):
        native = turn.native
        if (
            not native
            or (
                turn.token
                and not (turn.broker and turn.broker.empty_grant(turn.token))
            )
            or turn.images
            or not client.finished
            or not self.identity
            or not client.sid
            or len(client.sid) > 4096
            or client.peer.capabilities.get("loadSession") is not True
            or client.proc.returncode != 0
        ):
            return
        stage = Attempt(auth=native.auth)
        client.record.save(client.sid, self.identity, stage)
        if not stage.completed:
            return
        try:
            files = await asyncio.to_thread(
                self._snapshot, history.paths(), client.launch.secret, turn.token
            )
            if not files:
                return
            state = history.Storage.seal(
                files,
                stage.completed,
                cwd=client.directory["path"],
                profile=self.settings,
            )
        except Exception:  # noqa: BLE001 - failed local checkpoint cannot fail or repeat an answer
            return
        client.check()
        if state:
            native.completed = stage.completed
            native.state = state
