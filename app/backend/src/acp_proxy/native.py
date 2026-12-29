"""Negotiated ACP forwarding and precise forks over a private agent transport."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, replace

from db import Fault, require

from .client import FORK, PROTOCOL, Client, Unsupported
from .history import Reference, Transcript


@dataclass(frozen=True)
class InternalFork:
    """Optional plugin-supplied implementation, pinned to reviewed builds."""

    call: Callable
    builds: frozenset[tuple[str, str, str | None]]

    def applies_to(self, program):
        return bool(
            program
            and program.fingerprint
            and (program.version, program.fingerprint, program.adapter_digest)
            in self.builds
        )


class Native:
    """The lower peer is never allowed to choose an earlier answer by guessing."""

    def __init__(self, transport, check, cwd, *, supplement=None, prompt_error=None):
        self.transport = transport
        self.check = check
        self.cwd = cwd
        self.supplement = supplement
        self.lower = Client(transport.exchange, check, prompt_error=prompt_error)
        self.client = Client(self.exchange, check)
        self.source: Reference | None = None
        self.created = False
        self.operation = None
        self.child_options = {}
        self.active: set[str] = set()

    async def release(self, session):
        """Drop only this connection's handle. Never delete shared history."""
        if session in self.active and self.lower.supports("close"):
            with suppress(Exception):
                await self.lower.call("session/close", sessionId=session)
                self.active.remove(session)

    async def exchange(self, packet):
        method, params = packet["method"], packet["params"]
        if method == "initialize":
            result = await self.lower.initialize(cursors=True)
            caps = dict(self.lower.capabilities)
            meta = dict(caps.get("_meta") or {})
            meta.pop(FORK[1:], None)
            if caps.get("loadSession") is True and (
                self.lower.supports("fork")
                or self.supplement
                or self.lower.supports(FORK)
            ):
                meta[FORK[1:]] = {"version": 1}
            caps["_meta"] = meta
            result = dict(result, agentCapabilities=caps)
        elif method == "session/load":
            ref = self.source
            require(ref and params.get("sessionId") == ref.session, PROTOCOL, 503)
            assert ref
            result = await self._restore(ref, params["mcpServers"])
        elif method == FORK:
            ref = self.source
            require(
                ref
                and params
                == {
                    "sessionId": ref.session,
                    "after": ref.digest,
                    "operationId": self.operation,
                }
                and not self.created,
                PROTOCOL,
                503,
            )
            assert ref
            result = await self._fork(ref)
        else:
            result = await self.lower.call(method, **params)
            if method == "session/new" and isinstance(result.get("sessionId"), str):
                self.active.add(result["sessionId"])
        return {"id": packet["id"], "jsonrpc": "2.0", "result": result}

    async def replay(self, ref, servers):
        if self.lower.capabilities.get("loadSession") is not True:
            raise Unsupported
        transcript = Transcript(ref)
        self.transport.replaying = (ref.session, transcript)
        try:
            data = await self.lower.call(
                "session/load", sessionId=ref.session, cwd=self.cwd, mcpServers=servers
            )
            self.active.add(ref.session)
        finally:
            self.transport.replaying = None
        transcript.finish()
        return data, transcript

    async def restore(self, ref, servers):
        self.source = ref
        return await self.client.call(
            "session/load", sessionId=ref.session, cwd=self.cwd, mcpServers=servers
        )

    async def _restore(self, ref, servers):
        data, transcript = await self.replay(ref, servers)
        if data.get("sessionId", ref.session) != ref.session or not transcript.exact():
            raise Unsupported
        return data

    async def fork(self, ref, operation):
        self.source, self.operation = ref, operation
        result = await self.client.call(
            FORK, sessionId=ref.session, after=ref.digest, operationId=operation
        )
        self.child_options = result
        return replace(ref, session=result["sessionId"])

    async def _fork(self, ref):
        _, history = await self.replay(ref, [])
        if not history.matched:
            raise Unsupported
        self.check()
        # Never invent a position. The verified end needs no cursor.
        exact = history.exact()
        method = None
        params = {}
        sid = None
        if self.lower.supports("fork") and (history.cursor or exact):
            method = "session/fork"
            params = {"sessionId": ref.session, "cwd": self.cwd, "mcpServers": []}
            if not exact:
                params["cursorId"] = history.cursor
        elif self.lower.supports(FORK):
            method = FORK
            params = {
                "sessionId": ref.session,
                "after": ref.digest,
                "operationId": self.operation,
            }
        if method:
            self.created = True
            try:
                child = await self.lower.call(method, **params)
            except Unsupported:
                # Only a definite rejection can fall through to a second method.
                self.created = False
                method = None
            else:
                sid = child.get("sessionId")
        if not method:
            if not self.supplement or not history.before:
                raise Unsupported
            self.check()
            sid = await self.supplement(ref.session, history.before, self)
        if not isinstance(sid, str) or not 0 < len(sid) <= 4096 or sid == ref.session:
            raise Fault(PROTOCOL, 503)
        # The copied history must match; a peer may silently ignore the cursor.
        try:
            if method:
                # Some agents bind the child to the live connection at fork.
                self.active.add(sid)
                await self.release(sid)
            loaded = await self._restore(replace(ref, session=sid), [])
            return dict(loaded, sessionId=sid)
        except (Unsupported, Fault, TimeoutError, EOFError):
            # Known unadopted session. Never submit a prompt to it.
            self.created = False
            raise Unsupported from None
