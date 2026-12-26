"""ACP service for the existing isolated drivers. No network listener.

Only the task-bound endpoint holds credentials, IPC handles and permission
callbacks. RPC method names never resolve to arbitrary Python attributes.
"""

from __future__ import annotations

from dataclasses import asdict, replace

from db import Fault, require, uid
from harness_plugins.protocol import finish_reason
from harness_plugins.registry import BUILTINS
from isolation.platforms import isolated_call
from personal_connections.driver import Result, Verification
from personal_credentials import Model

from .client import FORK, NS, PROTOCOL, Client, Unsupported

ACTIONS = {
    "inspect": "_" + NS + "catalog",
    "report": "_" + NS + "usage",
    "verify": "_" + NS + "verifyTools",
    "rotate": "_" + NS + "renew",
    "login": "authenticate",
    "probe": "_" + NS + "probe",
}


def adapter(h):
    spec = BUILTINS.get(h)
    if not spec:
        raise Fault("HARNESS_UNAVAILABLE", 503)
    return spec.driver()


class Proxy:
    """One local capability, one request. Private results never go on the wire."""

    def __init__(self, method, handler, *, turn=None, fork=None):
        self.method = method
        self.handler = handler
        self.turn = turn
        self.source = turn.native.source if turn and turn.native else None
        self.fork = fork
        self.session = None
        self.consumed = False
        self.private = {}

    def result(self, value):
        if self.method == ACTIONS["probe"]:
            return {"version": value}
        if isinstance(value, Verification):
            return {"verified": asdict(value)}
        if value is None:
            return {}
        require(isinstance(value, Result), PROTOCOL, 503)
        ref = None
        if value.secret is not None:
            # One local receipt instead of sending credentials in a JSON frame.
            ref = uid()
            self.private[ref] = value.secret
        return {
            "_meta": {
                NS + "connection": {
                    "identity": value.identity,
                    "receipt": ref,
                    "masked_identity": value.masked_identity,
                    "balance": value.balance,
                    # Model fields excluded from durable manifests are live discovery facts.
                    "models": [dict(m) for m in value.models]
                    if value.models is not None
                    else None,
                }
            }
        }

    async def exchange(self, packet):
        method = packet["method"]
        params = packet["params"]
        reply = {"id": packet["id"], "jsonrpc": "2.0"}
        if method == "initialize":
            meta = (
                {self.method[1:]: {"version": 1}} if self.method.startswith("_") else {}
            )
            caps = {"_meta": meta, "loadSession": bool(self.source)}
            result = {"protocolVersion": 1, "agentCapabilities": caps}
            if self.method == "authenticate":
                result["authMethods"] = [
                    {"id": "configured", "name": "Configured connection"}
                ]
        elif method == "session/load" and self.source and self.session is None:
            require(params.get("sessionId") == self.source.session, PROTOCOL, 503)
            self.session = self.source.session
            result = {}
        elif (
            method == "session/new"
            and self.turn
            and not self.source
            and self.session is None
        ):
            self.session = uid()
            result = {"sessionId": self.session}
        elif method == self.method and not self.consumed:
            self.consumed = True
            if self.fork:
                require(params == self.fork, PROTOCOL, 503)
                child = await self.handler()
                if not child:
                    raise Unsupported
                result = {"sessionId": child.session}
            elif self.turn:
                require(
                    self.session and params.get("sessionId") == self.session,
                    PROTOCOL,
                    503,
                )
                blocks = params["prompt"]
                require(blocks and blocks[0]["type"] == "text", PROTOCOL, 503)
                await self.handler(replace(self.turn, prompt=blocks[0]["text"]))
                result = {"stopReason": "end_turn"}
            else:
                result = self.result(await self.handler())
        else:
            return dict(reply, error={"code": -32601, "message": "Method not found"})
        return dict(reply, result=result)


@isolated_call
async def manage(h, action, check, *args):
    if action == "probe":
        from isolation.probe import inspect_program

        handler = inspect_program
    else:
        handler = getattr(adapter(h), action, None) if action in ACTIONS else None
    if not handler:
        raise Fault("HARNESS_UNAVAILABLE", 503)
    method = ACTIONS[action]
    proxy = Proxy(method, lambda: handler(*args))
    client = Client(proxy.exchange, check)
    await client.initialize()
    params = {"methodId": "configured"} if action == "login" else {}
    result = await client.call(method, **params)
    if action == "probe":
        return result["version"]
    if "verified" in result:
        return Verification(**result["verified"])
    if info := result.get("_meta", {}).get(NS + "connection"):
        ref = info.pop("receipt")
        if info["models"] is not None:
            info["models"] = [Model.model_validate(m) for m in info["models"]]
        return Result(**info, secret=proxy.private.pop(ref) if ref else None)
    return None


@isolated_call
async def fork(ctx, model, effort, ref, state, ticket):
    handler = getattr(adapter(ctx.harness_id), "fork_at", None)
    if not handler:
        return None
    params = {
        "sessionId": ref.session,
        "after": ref.digest,
        "operationId": ticket.request_id,
    }
    proxy = Proxy(
        FORK,
        lambda: handler(ctx, model, effort, ref, state, ticket.native),
        fork=params,
    )
    client = Client(proxy.exchange, ctx.authorize)
    await client.initialize()
    try:
        result = await client.call(FORK, **params)
        sid = result["sessionId"]
        require(isinstance(sid, str) and sid and sid != ref.session, PROTOCOL, 503)
        return replace(ref, session=sid)
    except Unsupported:
        return None


@isolated_call
async def generate(ctx, secret, turn):
    """Propagate cancellation to the same in-flight driver, never retry a prompt."""
    from .steering import current

    module = adapter(ctx.harness_id)
    window = current.get()
    if window and turn.native is window.ticket.native and not turn.private:
        turn.steering = window
        window.managed = True
    else:
        current.set(None)

    def notify(method, **fields):
        client.notify(method, {"sessionId": proxy.session, **fields})

    def delta(text):
        notify(
            "session/update",
            update={
                "sessionUpdate": "agent_message_chunk",
                "content": {"type": "text", "text": text},
            },
        )

    def usage(used, size):
        notify(
            "session/update",
            update={"sessionUpdate": "usage_update", "used": used, "size": size},
        )

    def correct(text):
        notify("_" + NS + "replace", text=text)

    proxy = Proxy(
        "session/prompt",
        lambda value: module.generate(ctx, secret, value),
        turn=replace(
            turn,
            delta=delta,
            usage=usage,
            replace=correct if turn.replace else None,
            approve=lambda *args: client.permission(proxy.session, *args),
            activity=(lambda value: notify("_" + NS + "activity", activity=value))
            if turn.activity
            else None,
            quota=(lambda value: notify("_" + NS + "usage", reading=value))
            if turn.quota
            else None,
        ),
    )
    client = Client(proxy.exchange, ctx.authorize)
    client.sink = turn
    try:
        from isolation.process import target

        cwd = target().paths.work
        await client.initialize()
        source = turn.native.source if turn.native else None
        if source:
            require(client.capabilities.get("loadSession") is True, PROTOCOL, 503)
            await client.call(
                "session/load", sessionId=source.session, cwd=cwd, mcpServers=[]
            )
            client.session = source.session
        else:
            session = await client.call("session/new", cwd=cwd, mcpServers=[])
            client.session = session["sessionId"]
        blocks = [{"type": "text", "text": turn.prompt}]
        for image in turn.images or ():
            blocks.append(
                {"type": "image", "mimeType": image["mime_type"], "data": image["data"]}
            )
        response = await client.call(
            "session/prompt", sessionId=client.session, prompt=blocks
        )
        finish_reason(response.get("stopReason"))
    except Unsupported:
        raise Fault(PROTOCOL, 503) from None
    finally:
        client.session = client.sink = None
