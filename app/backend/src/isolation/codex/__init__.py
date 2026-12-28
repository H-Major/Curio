"""Pinned Codex CLI and Codex ACP. The workspace never hosts a reusable login."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any, Literal, cast

import acp
from acp.schema import (
    ClientCapabilities,
    ImageContentBlock,
    McpServerStdio,
    TextContentBlock,
)

import answer_files
import codex
from db import Fault, require
from harness_plugins import activity as clock
from harness_plugins import agent, experience, permissions
from harness_plugins.catalog import effort_fields
from harness_plugins.protocol import finish_reason, prompt_reason
from personal_connections import Result
from personal_connections.incremental import discovery
from personal_credentials import Model
from personal_credentials.models import NativeConnection
from personal_credentials.safe import VaultError, decode, encode

from .. import egress
from ..acp_tools import Tools
from ..decisions import check_turn
from ..egress import Forward
from ..process import Process, target
from ..proxy import ProxyError
from ..proxy_dns import ResolutionError
from . import authorization as auth
from . import browser, quota
from .capabilities import Capability, bundled_capabilities
from .transport import USAGE, Channel, SubscriptionUnauthorized, directory

ERROR = "HARNESS_UNAVAILABLE"


def supports(program, profile=None):
    return bool(
        program
        and program.harness_id == "codex"
        and (
            (
                program.version in {"0.178.0", "0.179.0"}
                and program.acp_version == "2.14.1"
            )
            or program.accepted()
        )
        and program.acp
        and (
            profile is None
            or profile.kind == "codex"
            and profile.provider == "openai"
            and profile.purpose in ("api_key", "oauth")
            and (
                not profile.base_url
                or isinstance(profile, NativeConnection)
                and profile.protocol == "responses"
                and profile.purpose == "api_key"
            )
        )
    )


def supports_login(program):
    return supports(program)


@dataclass(slots=True)
class RuntimeCall:
    name: str
    requested: bool = False


class Session(codex.Client):
    def __init__(self, ctx, secret, turn, *, reporting=False):
        super().__init__(bool(turn and turn.search), SimpleNamespace(windows={}))
        self.ctx = ctx
        self.channel = Channel(ctx, secret, turn, reporting=reporting)
        self.agent = turn.model.agent if turn else None
        self.reading = None
        self.sandbox = Process(ctx.authorize, self.channel.network())
        self.quota_revision = 0
        self.sid = ""
        self.opts = []
        self.conn: Any = None
        self.runtime_calls: dict[str, RuntimeCall | None] = {}

    async def start(self, prefs=None):
        with self.ctx.bootstrap():
            await self.initialize_local()
        await self.account_status()

    async def initialize_local(self):
        turn = self.channel.turn
        plan = auth.plan_for(self.ctx, acp=True, search=self.search)
        if experience.enabled(turn):
            cfg = decode(plan.env["CODEX_CONFIG"].encode())
            cfg["developer_instructions"] = experience.append(
                cfg.get("developer_instructions", "")
            )
            plan.env["CODEX_CONFIG"] = encode(cfg).decode()
        plan.files[auth.credential_path()] = encode(auth.snapshot(self.channel.auth))
        exchange = target().acp_exchange
        tools = Tools(turn, exchange, self.ctx.authorize) if turn and exchange else None
        if tools:
            servers = tools.servers
        else:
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
            if method == "mcp/message" and tools and not notification:
                return await tools.handle(params, self.sid, self.channel.ready)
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
        from acp_proxy.steering import supports

        conn.curio_steering = supports(reply)
        clock.progress()
        self.supports_image = bool(
            getattr(reply.agent_capabilities.prompt_capabilities, "image", False)
        )
        conn.curio_images = self.supports_image
        if not self.channel.reporting:
            if tools and servers:
                require(
                    getattr(reply.agent_capabilities.mcp_capabilities, "acp", False),
                    "TOOL_EXECUTION_UNAVAILABLE",
                    503,
                )
            session = await conn.new_session(
                cwd=target().paths.work, mcp_servers=servers
            )
            self.sid = session.session_id
            clock.progress()
            self.opts = codex.options(session)
            self.confirm()

    async def account_status(self):
        conn = self.conn
        # Workspace routing is asynchronous. Poll only an unknown status;
        # an explicit unauthenticated result always terminates the attempt.
        status = "unknown"
        while True:  # worker() owns the initialization deadline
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
        if mode := auth.managed_mode(self.ctx.program):
            # Organization policy may filter out the requested preset. Never
            # silently use another review channel or grant broader file access.
            require(
                codex.option(self.opts, "mode").get("currentValue") == mode,
                "AGENT_CHANGED",
                409,
            )
        self.agent = agent.confirm(
            self.agent, agent.identity(self.ctx.program, self.opts)
        )

    def observe_runtime(self, item, turn):
        # ACP sends the exact MCP pair on tool_call. A correlated permission
        # request may carry only its ID. Never infer a tool from display text.
        key = item.get("toolCallId")
        if not isinstance(key, str) or not 0 < len(key) <= 512:
            return
        start = item.get("sessionUpdate") == "tool_call"
        if key in self.runtime_calls:
            if (
                start
                or item.get("status") in ("completed", "failed")
                or item.get("rawInput") is not None
                or item.get("locations")
            ):
                self.runtime_calls[key] = None
            return
        raw = item.get("rawInput")
        if (
            start
            and item.get("kind") == "execute"
            and item.get("status") == "in_progress"
            and not item.get("locations")
            and isinstance(raw, dict)
            and raw.get("server") == "runtime"
            and isinstance(raw.get("tool"), str)
            and raw["tool"] in turn.operation_names("")
        ):
            clock.reserve(192 + len(key.encode()))
            self.runtime_calls[key] = RuntimeCall(raw["tool"])

    async def request_permission(self, options, session_id, tool_call, **kwargs):
        if (
            session_id == self.sid
            and self.channel.ready
            and kwargs.get("is_mcp_tool_approval") is True
            and tool_call.kind == "execute"
            and tool_call.status == "pending"
            and tool_call.raw_input is None
            and not tool_call.locations
        ):
            key = tool_call.tool_call_id
            call = self.runtime_calls.get(key)
            if not call or call.requested:
                return permissions.response()
            self.ctx.authorize()
            call.requested = True
            tool_call = tool_call.model_copy(
                update={"raw_input": {"server": "runtime", "tool": call.name}}
            )
            result = await super().request_permission(
                options, session_id, tool_call, **kwargs
            )
            self.ctx.authorize()
            if not self.channel.ready or self.runtime_calls.get(key) is not call:
                return permissions.response()
            return result
        return await super().request_permission(
            options, session_id, tool_call, **kwargs
        )

    async def session_update(self, session_id, update, **kwargs):
        callback = self.callbacks.get(session_id)
        if callback:
            item = update.model_dump(mode="json", by_alias=True)
            kind = item.get("sessionUpdate")
            if (
                self.channel.ready
                and auth.managed_mode(self.ctx.program)
                and callback.invocation
                and kind in ("tool_call", "tool_call_update")
            ):
                self.observe_runtime(item, callback.invocation)
            if kind in ("current_mode_update", "config_option_update"):
                try:
                    if kind == "current_mode_update":
                        require(
                            item.get("currentModeId")
                            == codex.option(self.opts, "mode").get("currentValue"),
                            "AGENT_CHANGED",
                            409,
                        )
                    elif "mode" in agent.options(item):
                        agent.confirm(
                            self.agent, agent.identity(self.ctx.program, item)
                        )
                except Fault as exc:
                    self.channel.refusal = exc
                    self.channel.ready = False
                    callback.error = exc.code
                return
            if self.channel.refusal:
                return
        await super().session_update(session_id, update, **kwargs)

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
            if option.get("id") == "model":
                require(value in codex.values(option), "MODEL_UNAVAILABLE", 503)
            else:
                require(value in codex.values(option), "UNSUPPORTED_EFFORT", 422)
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
async def worker(ctx, secret, turn=None, *, reporting=False, catalog_route=None):
    client = Session(ctx, secret, turn, reporting=reporting)
    if client.channel.oauth and turn is None and not reporting:
        require(catalog_route, ERROR, 503)
    if catalog_route is not None:
        client.channel.catalog_route = catalog_route
    try:
        async with clock.initialization(20):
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
    """Read the subscription's current quota directly over the controlled egress."""
    ctx.authorize()
    require(
        ctx.harness_id == "codex"
        and supports(ctx.program, ctx.profile)
        and ctx.profile.purpose == "oauth"
        and ctx.connection == ctx.profile
        and ctx.profile.enabled,
        "PERMISSION_DENIED",
        403,
    )
    auth.verify(ctx, secret)
    msg = Forward(USAGE, auth.headers(secret))
    try:
        async with egress.exchange(ctx, auth.METADATA, "GET", msg) as response:
            if response.status_code in (401, 403):
                raise Fault("LOGIN_REQUIRED", 403)
            require(response.status_code == 200, ERROR, 503)
            raw = await egress.bounded(response)
    except ResolutionError:
        raise Fault("CODEX_DNS_FAILED", 503) from None
    except ProxyError:
        raise Fault("PROXY_UNAVAILABLE", 503) from None
    except TimeoutError:
        raise Fault("NETWORK_TIMEOUT", 503) from None
    except OSError:
        raise Fault("CODEX_UNREACHABLE", 503) from None
    ctx.authorize()
    try:
        data = quota.snapshot(200, raw, secret["tokens"]["account_id"])
    except (VaultError, ValueError, RecursionError):
        raise Fault(ERROR, 503) from None
    ctx.authorize()
    publish(data)


async def catalog_sources(ctx, secret):
    """Finish both reads within one online budget, before any local work."""
    if ctx.profile.purpose != "oauth":
        return await directory(ctx, secret), None
    if not ctx.timing:
        # Interactive login has its own authorization sequence and deadline.
        return await directory(ctx, secret), await auth.verified_route(ctx, secret)

    ctx.authorize()
    route = asyncio.create_task(auth.verified_route(ctx, secret))
    try:
        # Only the directory can signal early renewal. Even if the account
        # response arrives first, require both results for the same credential.
        allowed = await directory(ctx, secret)
        verified = await route
    finally:
        # Drain the old grant before renewal, cancellation or process startup.
        route.cancel()
        await asyncio.gather(route, return_exceptions=True)
    ctx.authorize()
    return allowed, verified


async def catalog(ctx, secret):
    if ctx.timing:
        ctx.timing.check_stage = "catalog"
    allowed, route = await catalog_sources(ctx, secret)
    if ctx.timing:
        ctx.timing.check_stage = "program"
    changes = discovery(ctx)
    # This reference is bundled in the verified program. The authenticated
    # directory and actual ACP default still come from this inspection.
    reference = changes.previous.get("bundled")
    bundled = (
        {name: Capability(value) for name, value in reference.items()}
        if reference
        else await bundled_capabilities(ctx)
    )
    # A failed probe must not publish an empty replacement or downgrade an
    # entire existing catalog to unconfirmed. A missing individual row is OK.
    require(bundled, "MODEL_UNAVAILABLE", 503)
    changes.details["bundled"] = {name: flags.value for name, flags in bundled.items()}
    async with worker(ctx, secret, catalog_route=route) as client:
        models = []
        for name in codex.values(codex.option(client.opts, "model")):
            if name not in allowed:
                continue
            known = name in bundled
            reference = bundled.get(name, Capability.NONE)
            prior = changes.reuse(
                name,
                getattr(client, "agent", None),
                allowed[name].value,
                known,
                reference.value,
                client.supports_image,
            )
            if prior:
                models.append(prior)
                continue
            try:
                await client.select(name)
            except Fault as exc:
                if exc.code not in {"MODEL_UNAVAILABLE", "UNSUPPORTED_EFFORT"}:
                    raise
                continue
            choices = codex.efforts(client.opts)
            available = allowed[name] & reference
            # The authenticated directory is mandatory. A missing optional
            # reference only makes this an explicit, unconfirmed choice.
            denied: list[Literal["read", "search", "read_search"]] = []
            if (
                Capability.READ not in allowed[name]
                or known
                and not reference & (Capability.READ | Capability.READ_UNSPECIFIED)
            ):
                denied.append("read")
            if (
                Capability.SEARCH not in allowed[name]
                or known
                and not reference & (Capability.SEARCH | Capability.SEARCH_UNSPECIFIED)
            ):
                denied.append("search")
            read = Capability.READ in available
            search = Capability.SEARCH in available
            models.append(
                Model(
                    id=name,
                    agent=getattr(client, "agent", None),
                    **effort_fields(
                        choices.get("options"), choices.get("currentValue")
                    ),
                    catalog_status="listed" if known else "unconfirmed",
                    unavailable_tools=tuple(denied),
                    function_tools=False if "read" in denied else None,
                    verified=True,
                    program_fingerprint=ctx.program.fingerprint,
                    vision=Capability.IMAGE in available and client.supports_image,
                    read_available=read,
                    search_available=search,
                    read_search_available=read and search,
                )
            )
        require(models, "MODEL_UNAVAILABLE", 503)
    if ctx.timing:
        ctx.timing.check_stage = None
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
    renewable = ctx.profile.purpose == "oauth" and not secret.get("local_access")
    refreshed = None
    try:
        if renewable and refresh_due(secret, before_catalog=True):
            refreshed = await auth.refresh(ctx, secret)
        try:
            models = await catalog(ctx, refreshed or secret)
        except SubscriptionUnauthorized:
            # A still-recent grant can expire early. Only re-read the directory
            # with a new credential, never replay a token exchange or a turn.
            if not renewable or refreshed is not None:
                raise
            refreshed = await auth.refresh(ctx, secret)
            models = await catalog(ctx, refreshed)
    except ResolutionError:
        raise Fault("CODEX_DNS_FAILED", 503) from None
    except ProxyError:
        raise Fault("PROXY_UNAVAILABLE", 503) from None
    except TimeoutError:
        code = ctx.timing.timeout_code if ctx.timing else "CONNECTION_CHECK_TIMEOUT"
        raise Fault(code, 503) from None
    except OSError:
        raise Fault("CODEX_UNREACHABLE", 503) from None
    return Result(ctx.profile.identity, refreshed, models)


async def generate(ctx, secret, turn):
    require(supports(ctx.program, ctx.profile), ERROR, 503)
    auth.verify(ctx, secret)
    model = turn.model
    require(
        model.verified and model.program_fingerprint == ctx.program.fingerprint,
        "PERMISSION_DENIED",
        403,
    )
    check_turn(ctx, turn)
    route = None
    if auth.requires_managed_native_chat(ctx.profile):
        # Resolve and verify this account before ACP starts its shorter
        # account-routing deadline, just as catalog discovery does.
        route = await auth.verified_route(ctx, secret)
    async with worker(ctx, secret, turn, catalog_route=route) as client:
        await client.select(model.id, turn.effort)
        require(
            not turn.images or client.supports_image, "FILE_READER_UNAVAILABLE", 422
        )
        current = codex.efforts(client.opts).get("currentValue")
        if turn.effort is None:
            # Bind the actual session default before the first outbound body.
            turn.effort = current
        require(current == turn.effort, "UNSUPPORTED_EFFORT", 422)
        blocks: list[Any] = [TextContentBlock(type="text", text=turn.prompt)]
        for img in turn.images or []:
            blocks.append(
                ImageContentBlock(
                    type="image", data=img["data"], mime_type=img["mime_type"]
                )
            )

        def answer(text):
            # ACP can render its own retry or proxy diagnostics as assistant
            # text. Only start rendering after the upstream assistant speaks.
            if client.channel.assistant and not client.channel.refusal:
                turn.delta(text)

        callbacks = codex._Turn(
            answer, turn.usage, turn.approve, model.id, turn.activity, invocation=turn
        )
        client.callbacks[client.sid] = callbacks
        try:
            client.confirm()
            client.channel.ready = True
            reason = await prompt_reason(
                client.conn, session_id=client.sid, prompt=blocks
            )
            client.confirm()
            if client.channel.refusal:
                raise client.channel.refusal
            if callbacks.error:
                raise Fault(callbacks.error, 503)
            finish_reason(reason)
            require(
                client.channel.hashes
                and (client.channel.assistant or answer_files.awaiting_files()),
                "EMPTY_RESPONSE",
                503,
            )
        finally:
            client.channel.ready = False
            client.callbacks.clear()
            client.runtime_calls.clear()
            if turn.activity and callbacks.tools.current:
                turn.activity(None)


def refresh_due(secret, *, before_catalog=False):
    from datetime import UTC, datetime, timedelta

    try:
        elapsed = datetime.now(UTC) - datetime.fromisoformat(secret.get("last_refresh"))
    except (TypeError, ValueError):
        return True
    # WSL can step its wall clock back just after login. A metadata check
    # still requires both live provider responses and can renew on a 401.
    # Never apply this scheduling allowance to a turn or a session lifetime.
    earliest = timedelta(seconds=-10 if before_catalog else 0)
    return not earliest <= elapsed < timedelta(days=1)


async def rotate(ctx, secret):
    """Codex app-server owns OAuth refresh. Do not replay an acknowledged request."""
    require(
        supports(ctx.program, ctx.profile) and ctx.profile.purpose == "oauth",
        ERROR,
        503,
    )
    auth.verify(ctx, secret)
    if secret.get("local_access"):
        return None
    if not refresh_due(secret):
        return None
    updated = await auth.refresh(ctx, secret)
    return Result(identity=ctx.profile.identity, secret=updated)
