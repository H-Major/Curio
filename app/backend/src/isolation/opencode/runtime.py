"""OpenCode private profile, management and ACP protocol."""

from __future__ import annotations

import asyncio
import base64
import re
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any, cast

from acp_proxy.history import CannotResume, Transcript
from db import Fault, require
from harness_plugins import activity as clock
from harness_plugins import experience
from harness_plugins.catalog import effort_fields
from opencode.client import Client, classify
from opencode.efforts import DEFAULT_LEVELS
from opencode.models import catalog
from opencode.runtime import ISOLATION, READER, SEARCH, configuration
from personal_connections.incremental import discovery
from personal_credentials import Model
from personal_credentials.safe import decode, encode

from ..egress import Local, Network, Service
from ..operations import names
from ..platforms import loopback, separate_layout
from ..process import Process, image, target
from ..turn import Turn
from . import history

INTERNAL = "http://127.0.0.1:18631"
OFFICIAL = "https://opencode.ai"


def native_id(profile, model):
    prefix = "opencode-go" if model.source == "go" else profile.provider
    return (
        model.id
        if model.source and model.id.startswith(prefix + "/")
        else prefix + "/" + model.id
    )


def descriptor(p):
    profile = {
        "kind": p.kind,
        "provider": p.provider,
        "alias": p.alias,
        "id": "session",
        "method": "anonymous" if p.purpose == "anonymous" else "key",
        "imported_efforts": p.imported_efforts,
        "effort_overrides": {
            native_id(p, m): p.effort_overrides.get(
                m.id, p.effort_overrides.get(native_id(p, m))
            )
            for m in p.models
        },
    }
    if p.kind == "custom":
        names = [native_id(p, m).split("/", 1)[1] for m in p.models]
        require(names, "MODEL_UNAVAILABLE", 503)
        profile.update(
            base_url=loopback(INTERNAL) + "/v1", model_id=names[0], model_ids=names
        )
    return profile


def credentials():
    return str(target().paths.data / "opencode/auth.json")


def plan(ctx, *, tools=frozenset(), model=None):
    profile = descriptor(ctx.profile)
    payload = image(ctx.program)
    payload.env.update(
        OPENCODE_CONFIG=target().paths.private("opencode.json"),
        OPENCODE_DISABLE_AUTOUPDATE="1",
        OPENCODE_DISABLE_PROJECT_CONFIG="1",
        OPENCODE_CONFIG_PROJECT_DISABLE="1",
        OPENCODE_DISABLE_CLAUDE_CODE="1",
        OPENCODE_DISABLE_FILEWATCHER="1",
        OPENCODE_DISABLE_LSP="1",
    )
    models = None
    if model:
        native = native_id(ctx.profile, model)
        models = {
            native: {
                "native_id": native,
                "efforts": [{"value": v, "label": v} for v in model.efforts],
                "effort_source": model.effort_source
                or (
                    # Only pre-upgrade directories lack source metadata.
                    "imported"
                    if native in ctx.profile.imported_efforts
                    else "fallback"
                    if tuple(model.efforts) == DEFAULT_LEVELS
                    else "native"
                ),
            }
        }
    payload.files[target().paths.private("opencode.json")] = encode(
        configuration(profile, tools, models=models, native=True)
    )
    if profile["method"] == "key" or (model and ctx.profile.kind == "free"):
        # The disposable native credential can only select the built-in
        # integration. The actual key never enters Bun, SQLite or the environment.
        demo = {"type": "api", "key": secrets.token_urlsafe(36)}
        records = {ctx.profile.provider: demo}
        if ctx.profile.provider == "opencode":
            records["opencode-go"] = demo
        payload.files[credentials()] = encode(records)
    return payload


class Manager:
    def __init__(self, ctx, network=None):
        self.ctx = ctx
        self.run = Process(ctx.authorize, network)
        self.password = secrets.token_urlsafe(32)
        self.port = 0

    async def call(self, endpoint, body=None, *, authenticated=True):
        headers = {"Content-Type": "application/json"}
        if authenticated:
            headers["Authorization"] = (
                "Basic "
                + base64.b64encode(("opencode:" + self.password).encode()).decode()
            )
        status, raw = await self.run.manager(
            port=self.port,
            method="GET" if body is None else "POST",
            path="/api/" + endpoint,
            headers=headers,
            body=encode(body).decode() if body is not None else None,
        )
        if not authenticated:
            require(status == 401, ISOLATION, 503)
            return
        require(200 <= status < 300, "OPENCODE_CONNECT", 503)
        if raw:
            data = decode(raw)
            return data.get("data", data) if isinstance(data, dict) else data

    async def start(self, cfg, *, login=False):
        cfg.command.extend(
            [
                "serve",
                "--stdio",
                "--hostname",
                "127.0.0.1",
                "--port",
                "0",
                "--log-level",
                "none",
            ]
        )
        cfg.env["OPENCODE_PASSWORD"] = self.password
        proc = await self.run.start(cfg, timeout=300 if login else 40)
        assert proc.stdout
        line = await asyncio.wait_for(proc.stdout.readline(), 12)
        require(len(line) <= 512, ISOLATION, 503)
        address = decode(line)["url"]
        match = re.fullmatch(r"http://127\.0\.0\.1:([1-9][0-9]{3,4})", address)
        if not match:
            raise Fault(ISOLATION, 503)
        self.port = int(match[1])
        require(1024 <= self.port <= 65535, ISOLATION, 503)
        await self.call("model", authenticated=False)

    async def ready(self, *, login=False):
        cfg = plan(self.ctx)
        if login:
            cfg.files.pop(credentials(), None)
        await self.start(cfg, login=login)
        for _ in range(60):
            providers = await self.call("integration") or []
            target = next(
                (v for v in providers if v["id"] == self.ctx.profile.provider), None
            )
            if target and (
                not login
                or any(
                    m.get("id") == "device"
                    for v in providers
                    if v["id"] == "opencode"
                    for m in v.get("methods", [])
                )
            ):
                connections = target.get("connections", [])
                if login or self.ctx.profile.purpose == "anonymous":
                    require(not connections, "OPENCODE_AUTH", 503)
                else:
                    require(
                        len(connections) == 1
                        and connections[0]["type"] == "credential",
                        "OPENCODE_AUTH",
                        503,
                    )
                return
            await asyncio.sleep(0.1)
        raise Fault(ISOLATION, 503)


@asynccontextmanager
async def manager(ctx, network=None):
    runner = network
    if ctx.profile.kind == "console" and not runner:
        runner = Network(
            ctx, {OFFICIAL: Service(OFFICIAL, lambda req: Local(403, b"{}"))}
        )
    api = Manager(ctx, runner)
    try:
        with separate_layout(), ctx.bootstrap():
            await api.ready(login=bool(network))
        yield api
    finally:
        await api.run.close()


async def models(api, ctx):
    profile = descriptor(ctx.profile)
    data = {}
    for _ in range(32):
        data = catalog(profile, await api.call("model") or [])
        if data and (
            profile["kind"] != "console"
            or any(row["source"] == "zen" for row in data.values())
        ):
            break
        await asyncio.sleep(0.15)
    require(data, "OPENCODE_EMPTY", 503)

    def build(row, agent):
        tools = row["supports_tools"] is True
        return Model(
            id=row["native_id"],
            agent=agent,
            label=row["label"][:128],
            function_tools=row["supports_tools"],
            catalog_status=row.get("catalog_status", "listed"),
            context_window=row["context_window"],
            **effort_fields(row["efforts"], "default"),
            unavailable_tools=("read", "search")
            if row["supports_tools"] is False
            else (),
            effort_source=row["effort_source"],
            source=row["source"],
            billing=row["billing"],
            verified=True,
            program_fingerprint=ctx.program.fingerprint,
            read_available=tools,
            search_available=tools,
            read_search_available=tools,
        )

    agent = None
    if isinstance(api, Manager):
        # The manager lists the options in bulk. Only the default Agent needs ACP.
        probe = Turn(
            build(next(iter(data.values())), None), None, False, "", None, None, None
        )
        with ctx.bootstrap():
            async with client(ctx, None, probe) as (c, _):
                agent = c.agent
    result = []
    seen = set()
    changes = discovery(ctx)
    for row in data.values():
        name = row["native_id"]
        require(name not in seen, "MODEL_UNAVAILABLE", 503)
        seen.add(name)
        prior = changes.reuse(
            name,
            agent,
            row["source"],
            row["billing"],
            row["context_window"],
            row["efforts"],
            row["effort_source"],
            row["supports_tools"],
            row.get("catalog_status", "listed"),
        )
        result.append(
            prior.model_copy(update={"label": row["label"][:128]})
            if prior
            else build(row, agent)
        )
    return result


def workspace_tools(turn):
    from opencode.runtime import WORK_TOOLS

    workspace = getattr(getattr(turn, "operations", None), "workspace", None)
    if workspace and workspace.base and workspace.private:
        return WORK_TOOLS
    return frozenset()


class Runtime:
    def __init__(self, ctx, network, turn):
        paths = target().paths
        self.cwd = paths.work
        self.reader = paths.reader
        self.ctx = ctx
        self.turn = turn
        self.native_program = ctx.program
        self.expected_agent = turn.model.agent
        self.operation_servers = []
        self.tools = frozenset(
            ([SEARCH] if turn.search else []) + ([READER] if turn.reader else [])
        )
        self.tools |= names(turn, "runtime_") | workspace_tools(turn)
        self.run = Process(ctx.authorize, network)

    async def start(self, *args):
        cfg = plan(self.ctx, tools=self.tools, model=self.turn.model)
        if experience.enabled(self.turn):
            cfg.files[target().paths.private(".config/opencode/AGENTS.md")] = (
                experience.INSTRUCTIONS.encode()
            )
        cfg.reader = self.turn.reader
        if workspace_tools(self.turn):
            cfg.work = self.turn.operations.workspace.work
        if self.turn.operations:
            self.operation_servers = [self.turn.operations.server(cfg)]
        if self.turn:
            await history.prepare(cfg, self.turn, self.ctx)
        cfg.command.extend(args)
        return await self.run.start(cfg)

    async def cleanup(self, *, acp=None):
        await self.run.close(acp=acp)


class ActiveClient(Client):
    inference: Any
    replay: Any = None
    record: Transcript

    async def session_update(self, session_id, update, **kwargs):
        item = update.model_dump(mode="json", by_alias=True)
        if self.replay:
            if session_id == self.replay[0]:
                self.replay[1].observe(item)
            return
        if session_id in self.callbacks:
            self.record.observe(item)
        prior = self.calls.get(session_id)
        key = item.get("toolCallId")
        registered = prior.name_for(key) if prior and isinstance(key, str) else None
        await super().session_update(session_id, update, **kwargs)
        if session_id not in self.callbacks or session_id in self.interrupted:
            return
        data = item
        if data.get("status") == "completed":
            tool = registered or data.get("name")
            if tool == SEARCH and key in self.inference.returned:
                self.inference.turn.delivered("search")
            elif tool == READER:
                self.inference.turn.read_receipt()
        if data["sessionUpdate"] in ("tool_call", "tool_call_update"):
            key = data.get("toolCallId")
            calls = self.calls.get(session_id)
            if data.get("status") in ("completed", "failed"):
                self.inference.permits.pop(key, None)
                self.inference.counts.pop(key, None)
            elif calls and calls.name_for(key) == SEARCH:
                raw = data.get("rawInput")
                if isinstance(raw, dict) and isinstance(raw.get("query"), str):
                    self.inference.permit(key, raw)
            else:
                self.inference.permits.pop(key, None)


@asynccontextmanager
async def client(
    ctx, inference, turn, *, fork=False
) -> AsyncIterator[tuple[ActiveClient, str]]:
    runtime = Runtime(ctx, inference.network if inference else None, turn)
    c = ActiveClient(cast(Any, runtime))
    c.inference = inference
    c.record = Transcript()
    try:
        async with clock.initialization(35):
            await c.start()
            if getattr(turn, "native", None) and turn.native.source:
                try:
                    sid = await history.restore(c, turn.native.source, fork=fork)
                except Exception as exc:
                    ctx.authorize()
                    if isinstance(exc, Fault) and exc.code in (
                        "AGENT_CHANGED",
                        "PERMISSION_DENIED",
                    ):
                        raise
                    raise CannotResume from None
            else:
                sid = await c.open()
            clock.progress()
        ctx.authorize()
        try:
            yield c, sid
        except Exception:
            native = getattr(turn, "native", None)
            if native and native.prefix_rejected and not native.delivered:
                ctx.authorize()
                raise CannotResume from None
            raise
    except (Fault, CannotResume):
        raise
    except Exception as exc:  # noqa: BLE001 - translate private ACP/CLI exceptions to public codes
        raise Fault(classify(exc), 503) from None
    finally:
        await runtime.cleanup(acp=c.conn)
