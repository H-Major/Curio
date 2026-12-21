"""OpenCode private profile, management and ACP protocol."""

from __future__ import annotations

import asyncio
import base64
import re
import secrets
from contextlib import asynccontextmanager
from typing import Any, cast

from db import Fault, require
from opencode.client import Client, classify
from opencode.efforts import DEFAULT_LEVELS
from opencode.models import catalog
from opencode.runtime import ISOLATION, READER, SEARCH, configuration
from personal_credentials import Model
from personal_credentials.safe import decode, encode

from ..egress import Local, Network, Service
from ..process import HOME, MCP, WORK, Process, image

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
        "lan_enabled": False,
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
        profile.update(base_url=INTERNAL + "/v1", model_id=names[0], model_ids=names)
    return profile


def plan(ctx, *, tools=frozenset(), model=None):
    profile = descriptor(ctx.profile)
    payload = image(ctx.program)
    payload.env.update(
        OPENCODE_CONFIG=HOME + "/opencode.json",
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
    payload.files[HOME + "/opencode.json"] = encode(
        configuration(profile, tools, models=models)
    )
    if profile["method"] == "key" or (model and ctx.profile.kind == "free"):
        # The disposable native credential can only select the built-in
        # integration. The actual key never enters Bun, SQLite or the environment.
        demo = {"type": "api", "key": secrets.token_urlsafe(36)}
        records = {ctx.profile.provider: demo}
        if ctx.profile.provider == "opencode":
            records["opencode-go"] = demo
        payload.files[HOME + "/.local/share/opencode/auth.json"] = encode(records)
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
        value = await self.run.request(
            op="manager",
            port=self.port,
            method="GET" if body is None else "POST",
            path="/api/" + endpoint,
            headers=headers,
            body=encode(body).decode() if body is not None else None,
        )
        if not authenticated:
            require(value["status"] == 401, ISOLATION, 503)
            return
        require(200 <= value["status"] < 300, "OPENCODE_CONNECT", 503)
        raw = base64.b64decode(value["body"], validate=True)
        if raw:
            data = decode(raw)
            return data.get("data", data) if isinstance(data, dict) else data

    async def ready(self, *, login=False):
        cfg = plan(self.ctx)
        if login:
            cfg.files.pop(HOME + "/.local/share/opencode/auth.json", None)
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
        for _ in range(60):
            providers = await self.call("integration") or []
            target = next(
                (v for v in providers if v["id"] == self.ctx.profile.provider), None
            )
            if target and any(
                m.get("id") == "device"
                for v in providers
                if v["id"] == "opencode"
                for m in v["methods"]
            ):
                agents = await self.call("agent")
                if (
                    agents
                    and agents[0]["id"] == "curiotree"
                    and all(a["id"] != "title" for a in agents)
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
        with ctx.bootstrap():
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
    result = []
    for row in data.values():
        name = row["native_id"]
        if any(v.id == name and v.source == row["source"] for v in result):
            continue
        tools = row["supports_tools"]
        result.append(
            Model(
                id=name,
                label=row["label"][:128],
                context_window=row["context_window"],
                efforts=[v["value"] for v in row["efforts"]],
                default_effort="default",
                effort_source=row["effort_source"],
                source=row["source"],
                billing=row["billing"],
                verified=True,
                program_fingerprint=ctx.program.fingerprint,
                read_available=tools,
                search_available=tools,
                read_search_available=tools,
            )
        )
    return result


class Runtime:
    cwd = WORK
    reader = MCP

    def __init__(self, ctx, network, turn):
        self.ctx = ctx
        self.turn = turn
        self.tools = frozenset(
            ([SEARCH] if turn.search else []) + ([READER] if turn.reader else [])
        )
        self.run = Process(ctx.authorize, network)

    async def start(self, *args):
        cfg = plan(self.ctx, tools=self.tools, model=self.turn.model)
        cfg.reader = self.turn.reader
        cfg.command.extend(args)
        return await self.run.start(cfg)

    async def cleanup(self, *, acp=None):
        await self.run.close(acp=acp)


class ActiveClient(Client):
    inference: Any

    async def session_update(self, session_id, update, **kwargs):
        await super().session_update(session_id, update, **kwargs)
        if session_id not in self.callbacks or session_id in self.interrupted:
            return
        data = update.model_dump(mode="json", by_alias=True)
        if data["sessionUpdate"] in ("tool_call", "tool_call_update"):
            key = data.get("toolCallId")
            calls = self.calls.get(session_id)
            if calls and calls.name_for(key) == SEARCH:
                raw = data.get("rawInput")
                if isinstance(raw, dict) and isinstance(raw.get("query"), str):
                    self.inference.permits[key] = raw["query"]
                    self.inference.ready.set()
            else:
                self.inference.permits.pop(key, None)


@asynccontextmanager
async def client(ctx, inference, turn):
    runtime = Runtime(ctx, inference.network, turn)
    c = ActiveClient(cast(Any, runtime))
    c.inference = inference
    try:
        async with asyncio.timeout(35):
            await c.start()
            sid = await c.open()
        ctx.authorize()
        yield c, sid
    except Fault:
        raise
    except Exception as exc:  # noqa: BLE001 - translate private ACP/CLI exceptions to public codes
        raise Fault(classify(exc), 503) from None
    finally:
        await runtime.cleanup(acp=c.conn)
