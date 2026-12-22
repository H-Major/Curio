"""Issue only instance decisions and persist their two-phase commit journal."""

import time
from uuid import UUID

from account_programs.execution import checked
from account_programs.receipts import SUITE, proposal
from harness_versions import metadata as md
from isolation.process import machine

from .common import atomic, ensure, envelope


class Signer:
    def __init__(self, trust, key, folder):
        self.trust = trust
        self.key = key
        self.file = folder / "state.json"

    async def dispatch(self, msg, writer):
        state = md.strict_json(self.file.read_bytes())
        head = (
            checked(state["head"], self.trust.signer, self.trust.instance, time.time())
            if state["head"]
            else None
        )
        pending = state["pending"]
        action = msg["action"]
        digest = md.digest(head.model_dump()) if head else None
        if action == "status":
            return {
                "ready": True,
                "machine": machine(),
                "suite": SUITE,
                "digest": digest,
                "pending": pending and pending["id"],
            }
        op = msg["operation"]
        ensure(str(UUID(op)) == op)
        if action == "prepare":
            if pending:
                ensure(pending["id"] == op and pending["request"] == md.digest(msg))
                return pending["envelope"]
            ensure(
                msg["base"] == (head.revision if head else 0)
                and 0 <= time.time() - msg["issued"] < 60
            )
            snap = proposal(
                head,
                self.trust.instance,
                self.trust.signer,
                msg["decision"],
                msg["changes"],
                self.trust.runner,
                machine(),
                msg["issued"],
            )
            result = envelope(self.key, snap.model_dump())
            state["pending"] = {"id": op, "request": md.digest(msg), "envelope": result}
            atomic(self.file, state)
            return result
        ensure(action in ("commit", "abort"))
        if not pending:
            ensure(
                action == "abort"
                or (state.get("operation") == op and msg["digest"] == digest)
            )
            return {}
        ensure(pending["id"] == op)
        if action == "commit":
            ensure(msg["digest"] == md.digest(pending["envelope"]["signed"]))
            state.update(head=pending["envelope"], operation=op)
        state["pending"] = None
        atomic(self.file, state)
        return {}
