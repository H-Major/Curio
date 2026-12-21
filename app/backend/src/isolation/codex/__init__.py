"""Pinned Codex CLI and Codex ACP. The workspace never hosts a reusable login."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any, cast

import acp
from acp.schema import (
    ClientCapabilities,
    ImageContentBlock,
    McpServerStdio,
    TextContentBlock,
)

import codex
from db import Fault, require
from personal_connections import Result
from personal_credentials import Model
from personal_credentials.safe import encode

from ..process import WORK, Process, machine
from ..proxy import ProxyError
from . import authorization as auth
from . import browser, quota
from .capabilities import Capability, bundled_capabilities
from .transport import Channel, directory

ERROR = "HARNESS_UNAVAILABLE"


def supports(program, profile=None):
    return bool(
        program
        and program.harness_id == "codex"
        and program.version in {"0.178.0", "0.179.0"}
        and program.acp
        and program.acp_version == "2.14.1"
        and machine() in {"linux", "wsl2"}
        and (
            profile is None
            or profile.kind == "codex"
            and profile.provider == "openai"
            and profile.purpose in ("api_key", "oauth")
            and not profile.base_url
        )
    )


def supports_login(program):
    return supports(program)


class Session(codex.Client):
    def __init__(self, ctx, secret, turn, *, reporting=False):
        super().__init__(bool(turn and turn.search), SimpleNamespace(windows={}))
        self.ctx = ctx
        self.channel = Channel(ctx, secret, turn, reporting=reporting)
        self.reading = None
        self.sandbox = Process(ctx.authorize, self.channel.network())
        self.quota_revision = 0
        self.sid = ""
        self.opts = []
        self.conn: Any = None

    async def start(self, prefs=None):
        with self.ctx.bootstrap():
            await self.initialize_local()
        await self.account_status()

    async def initialize_local(self):
        turn = self.channel.turn
        plan = auth.plan_for(self.ctx, acp=True, search=self.search)
        plan.files[auth.FILE] = encode(auth.snapshot(self.channel.auth))
        servers = (
            [McpServerStdio.model_validate(m) for m in turn.servers(plan)]
            if turn
            else []
        )
        child = await self.sandbox.start(plan)
        assert child.stdout and child.stdin
        conn: Any = acp.connect_to_agent(
            cast(Any, self), child.stdin, child.stdout, use_unstable_protocol=True
        )
        self.conn = conn
        original = conn._conn._handler

        async def route(method, params, notification):
            if method == "quota/status_update":
                if notification and self.sid:
                    self.publish_quota(params)
                return None
            return await original(method, params, notification)

        conn._conn._handler = route
        reply = await conn.initialize(
            protocol_version=acp.PROTOCOL_VERSION,
            client_capabilities=ClientCapabilities(),
        )
        require(
            reply.protocol_version == acp.PROTOCOL_VERSION
            and reply.agent_info
            and reply.agent_info.version == self.ctx.program.acp_version,
            ERROR,
            503,
        )
        self.supports_image = bool(
            getattr(reply.agent_capabilities.prompt_capabilities, "image", False)
        )
        if not self.channel.reporting:
            session = await conn.new_session(cwd=WORK, mcp_servers=servers)
            self.sid = session.session_id
            self.opts = codex.options(session)
            self.confirm()

    async def account_status(self):
        conn = self.conn
        # Workspace routing is asynchronous. Poll only an unknown status;
        # an explicit unauthenticated result always terminates the attempt.
        status = "unknown"
        for _ in range(20):
            self.ctx.authorize()
            status = (await conn.auth_status()).state
            if status != "unknown":
                break
            if self.auth != "unknown":
                status = self.auth
                break
            await asyncio.sleep(0.1)
        require(status == "authenticated", "LOGIN_REQUIRED", 403)

        if self.channel.reporting:
            self.ctx.authorize()
            data = await asyncio.wait_for(
                conn._conn.send_request("quota/status", {}), 6
            )
            self.publish_quota(data)
            require(self.reading, ERROR, 503)
        elif self.channel.quota_available:
            epoch = self.quota_revision
            try:
                data = await asyncio.wait_for(
                    conn._conn.send_request("quota/status", {}), 3
                )
            except Exception:  # noqa: BLE001 - transient quota errors preserve unexpired readings
                self.ctx.authorize()
            else:
                if epoch == self.quota_revision:
                    self.publish_quota(data)

    def publish_quota(self, data):
        if not self.channel.quota_available or not isinstance(data, dict):
            return
        data = quota.project(
            data,
            self.channel.usage_state,
            expected=self.channel.windows if self.channel.reporting else None,
        )
        if data:
            self.ctx.authorize()
            self.quota_revision += 1
            if self.channel.reporting:
                self.reading = data
            else:
                self.channel.turn.quota(data)

    def confirm(self):
        self.ctx.authorize()
        require(
            codex.option(self.opts, "mode").get("currentValue") == "read-only",
            "PERMISSION_DENIED",
            403,
        )

    async def select(self, name, effort=None):
        for option, value in [
            (codex.option(self.opts, "model"), name),
            (codex.efforts(self.opts), effort),
        ]:
            if value is None:
                continue
            # Effort choices change with the model.
            if option.get("id") != "model":
                option = codex.efforts(self.opts)
            require(value in codex.values(option), "MODEL_UNAVAILABLE", 503)
            if option["currentValue"] != value:
                self.opts = codex.options(
                    await self.conn.set_config_option(
                        session_id=self.sid, config_id=option["id"], value=value
                    )
                )
            self.confirm()
        require(
            codex.option(self.opts, "model").get("currentValue") == name,
            "MODEL_UNAVAILABLE",
            503,
        )
        if effort:
            require(
                codex.efforts(self.opts).get("currentValue") == effort,
                "UNSUPPORTED_EFFORT",
                422,
            )

    async def close(self):
        self.sid = ""
        await self.sandbox.close(acp=self.conn)


@asynccontextmanager
async def worker(ctx, secret, turn=None, *, reporting=False):
    client = Session(ctx, secret, turn, reporting=reporting)
    try:
        async with asyncio.timeout(20):
            await client.start()
        yield client
    except Fault:
        raise
    except Exception:  # noqa: BLE001 - suppress SDK payloads and raw provider diagnostics
        if client.channel.refusal:
            raise client.channel.refusal from None
        raise Fault(ERROR, 503) from None
    finally:
        await client.close()


async def report(ctx, secret, publish):
    """Ask the authorized ACP process for a complete status without opening a session."""
    ctx.authorize()
    require(
        ctx.harness_id == "codex"
        and supports(ctx.program, ctx.profile)
        and ctx.profile.purpose == "oauth"
        and ctx.connection == ctx.profile
        and ctx.profile.enabled
        and (not ctx.remote or ctx.profile.remote_allowed),
        "PERMISSION_DENIED",
        403,
    )
    auth.verify(ctx, secret)
    async with worker(ctx, secret, reporting=True) as client:
        data = client.reading
    ctx.authorize()
    publish(data)


async def catalog(ctx, secret):
    allowed = await directory(ctx, secret)
    bundled = await bundled_capabilities(ctx)
    async with worker(ctx, secret) as client:
        models = []
        for name in codex.values(codex.option(client.opts, "model")):
            if name not in allowed:
                continue
            await client.select(name)
            choices = codex.efforts(client.opts)
            available = allowed[name] & bundled.get(name, Capability.NONE)
            read = Capability.READ in available
            search = Capability.SEARCH in available
            models.append(
                Model(
                    id=name,
                    efforts=codex.values(choices),
                    default_effort=choices.get("currentValue"),
                    verified=True,
                    program_fingerprint=ctx.program.fingerprint,
                    vision=Capability.IMAGE in available and client.supports_image,
                    read_available=read,
                    search_available=search,
                    read_search_available=read and search,
                )
            )
        require(models, "MODEL_UNAVAILABLE", 503)
        return models


async def login(ctx, present, get_code):
    require(supports_login(ctx.program) and ctx.profile.purpose == "oauth", ERROR, 503)
    try:
        identity, secret = await browser.login(ctx, present)
        return Result(identity, secret, await catalog(ctx, secret))
    except ProxyError:
        raise Fault("PROXY_UNAVAILABLE", 503) from None


async def inspect(ctx, secret):
    require(supports(ctx.program, ctx.profile), ERROR, 503)
    auth.verify(ctx, secret)
    refreshed = (
        await auth.refresh(ctx, secret)
        if ctx.profile.purpose == "oauth" and not secret.get("local_access")
        else None
    )
    models = await catalog(ctx, refreshed or secret)
    return Result(ctx.profile.identity, refreshed, models)


async def generate(ctx, secret, turn):
    require(supports(ctx.program, ctx.profile), ERROR, 503)
    auth.verify(ctx, secret)
    model = turn.model
    require(
        model.verified
        and model.program_fingerprint == ctx.program.fingerprint
        and (not turn.reader or model.read_available)
        and bool(turn.reader) == bool(turn.token)
        and (not turn.search or model.search_available)
        and (not (turn.search and turn.reader) or model.read_search_available)
        and (not turn.images or model.vision),
        "PERMISSION_DENIED",
        403,
    )
    async with worker(ctx, secret, turn) as client:
        await client.select(model.id, turn.effort)
        require(
            not turn.images or client.supports_image, "FILE_READER_UNAVAILABLE", 422
        )
        require(
            codex.efforts(client.opts).get("currentValue") == turn.effort,
            "UNSUPPORTED_EFFORT",
            422,
        )
        blocks: list[Any] = [TextContentBlock(type="text", text=turn.prompt)]
        for img in turn.images or []:
            blocks.append(
                ImageContentBlock(
                    type="image", data=img["data"], mime_type=img["mime_type"]
                )
            )

        def answer(text):
            # ACP also emits startup diagnostics as agent text. Nothing before
            # the channel has accepted this turn's prompt is an answer.
            if client.channel.hashes:
                turn.delta(text)

        callbacks = codex._Turn(
            answer, turn.usage, turn.approve, model.id, turn.activity
        )
        client.callbacks[client.sid] = callbacks
        try:
            client.confirm()
            client.channel.ready = True
            result = await client.conn.prompt(session_id=client.sid, prompt=blocks)
            client.confirm()
            if client.channel.refusal:
                raise client.channel.refusal
            if callbacks.error:
                raise Fault(callbacks.error, 503)
            require(
                client.channel.hashes and result.stop_reason == "end_turn", ERROR, 503
            )
        finally:
            client.channel.ready = False
            client.callbacks.clear()
            if turn.activity and callbacks.tools.current:
                turn.activity(None)


async def rotate(ctx, secret):
    """Codex app-server owns OAuth refresh. Do not replay an acknowledged request."""
    from datetime import UTC, datetime, timedelta

    require(
        supports(ctx.program, ctx.profile) and ctx.profile.purpose == "oauth",
        ERROR,
        503,
    )
    auth.verify(ctx, secret)
    if secret.get("local_access"):
        return None
    stamp = secret.get("last_refresh")
    if isinstance(stamp, str):
        try:
            elapsed = datetime.now(UTC) - datetime.fromisoformat(stamp)
            if timedelta(0) <= elapsed < timedelta(days=1):
                return None
        except (TypeError, ValueError):
            pass
    updated = await auth.refresh(ctx, secret)
    return Result(identity=ctx.profile.identity, secret=updated)
