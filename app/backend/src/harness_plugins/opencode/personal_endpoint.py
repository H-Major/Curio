"""Keep the actual custom provider key out of OpenCode's per-version database."""

import asyncio
import hashlib
import json
import secrets
from contextlib import asynccontextmanager

from harness_plugins import activity
from isolation import platforms
from isolation.egress import Forward, Network, Service, allow
from isolation.opencode.network import authentication
from isolation.opencode.transcript import after_history, rows
from isolation.platforms.contract import Image
from personal_credentials.safe import decode, encode


@asynccontextmanager
async def connect(launch, ctx):
    """Only the selected custom Chat Completions model for this native answer."""
    ticket = secrets.token_urlsafe(32)
    provider, _, model = launch.model.partition("/")
    auth = authentication(ctx.profile, launch.secret)
    seen = set()

    def rejected(status, raw):
        if status != 404:
            return
        try:
            payload = json.loads(raw)
        except (ValueError, RecursionError):
            return
        if isinstance(payload, dict):
            error = payload.get("error", payload)
            if isinstance(error, dict) and error.get("message") == "No available route":
                launch.chat.feedback.error = "PROVIDER_NO_ROUTE"

    def dispatch(req):
        ctx.authorize()
        allow(
            req.method == "POST"
            and req.path == "/v1/chat/completions"
            and not req.query
            and secrets.compare_digest(
                req.headers.get("authorization", "").encode(),
                ("Bearer " + ticket).encode(),
            )
        )
        body = decode(req.body)
        allow(body.get("model") == model and body.get("stream") is True)
        items = rows(body["messages"])
        if (native := launch.chat.native) and native.source:
            start = next(
                (
                    i
                    for i, row in enumerate(items)
                    if row.get("role") not in ("system", "developer")
                ),
                len(items),
            )
            after_history(items, start, req.path, native.source)
        digest = hashlib.sha256(encode(items)).digest()
        allow(digest not in seen)
        activity.reserve(128)
        seen.add(digest)
        return Forward(
            "/chat/completions",
            auth | {"accept": "text/event-stream", "content-type": "application/json"},
            encode(body),
            generation=True,
            on_error=rejected,
        )

    async with await asyncio.start_server(
        lambda r, w: binding.receive(r, w), "127.0.0.1", 0, start_serving=False
    ) as listener:
        origin = "http://127.0.0.1:" + str(listener.sockets[0].getsockname()[1])
        network = Network(ctx, {origin: Service(ctx.profile.base_url, dispatch)})
        try:
            (binding,) = network.bindings(Image([]), platforms.required())
            settings = json.loads(launch.env["OPENCODE_CONFIG_CONTENT"])
            settings["providers"][provider]["settings"].update(
                baseURL=origin + "/v1", apiKey=ticket
            )
            launch.env["OPENCODE_CONFIG_CONTENT"] = json.dumps(settings)
            await listener.start_serving()
            yield
        finally:
            listener.close()
            await network.close()
