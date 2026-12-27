"""One ACP process and one explicitly bound egress service per operation."""

import secrets
from contextlib import asynccontextmanager, nullcontext
from pathlib import Path

from db import Fault, require
from dsh_cli.profiles import OFFICIAL, POLICY, Model, Route
from dsh_cli.runtime import BRIDGE, CHECKLIST, READ, SEARCH, patch
from harness_plugins import experience
from harness_plugins.catalog import effort_fields, valid
from harness_plugins.protocol import strip_annotations
from personal_connections.incremental import discovery
from personal_credentials import Model as Native
from personal_credentials.models import NativeConnection

from ..egress import Forward, Local, Network, Service, allow
from ..operations import names
from ..platforms import loopback
from ..process import Process, image, target
from ..turn import refusals
from .account import API, PLATFORM, decode, encode, fetch, key
from .dispatch import Dispatch, TrackedClient

PRIVATE = "http://127.0.0.1:18081"


def route(profile):
    if profile.kind != "custom":
        return Route(kind=profile.kind)
    require(
        profile.endpoint_id
        and profile.base_url
        and (
            isinstance(profile, NativeConnection)
            or profile.base_url.startswith("https://")
        ),
        POLICY,
        403,
    )
    if profile.protocol not in ("openai_chat", "anthropic_messages"):
        raise Fault(POLICY, 403)
    return Route(
        kind="custom",
        base_url=loopback(PRIVATE),
        protocol=profile.protocol,
        models=[
            Model(
                id=m.id,
                label=m.label,
                efforts=m.efforts,
                context_window=m.context_window,
            )
            for m in profile.models
        ],
    )


class Runtime:
    def __init__(self, ctx, secret, turn):
        self.ctx = ctx
        self.native_program = ctx.program
        self.route = route(ctx.profile)
        self.turn = turn
        self.operations = names(turn, "mcp__runtime__")
        self.checklist = bool(turn and turn.local_state)
        self.searched = set()
        self.admitted_searches = set()
        self.search = bool(turn and turn.search)
        self.reader = bool(turn and turn.reader and turn.token)
        self.cwd = target().paths.work
        self.nonce = secrets.token_hex(24)
        self.login = None
        self.headers = key(ctx.profile, secret)
        self.client = TrackedClient(self)
        self.dispatch = Dispatch()
        self.process = None
        self.closed = False
        self.inspected: tuple[str, ...] = ()
        self.listing = None
        custom = self.route.kind == "custom"
        require(not custom or not self.search, "SEARCH_UNAVAILABLE", 422)
        require(not turn or not turn.images, "MODEL_UNAVAILABLE", 422)
        self.network = Network(
            ctx,
            {
                loopback(PRIVATE) if custom else API: Service(
                    ctx.profile.base_url if custom else API, self.check
                )
            },
        )

    def check(self, req):
        self.ctx.authorize()
        allow(not self.closed)
        custom = self.route.kind == "custom"
        if not custom and req.path == "/models":
            allow(req.method == "GET" and not req.query and not req.body)
            allow(self.turn or self.listing)
            return (
                Local(200, self.listing)
                if self.listing
                else Forward("/models", dict(self.headers))
            )
        allow(self.turn and req.method == "POST" and self.client.callbacks)
        data = strip_annotations(decode(req.body))
        headers = {**self.headers, "content-type": "application/json"}
        if not custom and req.path == "/v1/tools/search":
            allow(
                self.search
                and not req.query
                and data.keys() == {"query", "count", "need_content"}
                and data.get("need_content") is False
                and type(data.get("count")) is int
                and 0 < data["count"] <= 10
                and isinstance(data.get("query"), str)
                and 0 < len(data["query"]) <= 4096
            )
            # Bind each forwarded query to an approved ACP invocation. An open
            # approval must never turn the bridge into a generic search proxy.
            matches = []
            for cid, grant in self.client.allowed.items():
                if grant != SEARCH:
                    continue
                name, args = self.client.calls.get(cid, (None, None))
                queries = args.get("queries") if isinstance(args, dict) else None
                if (
                    name == SEARCH
                    and isinstance(queries, list)
                    and len(queries) <= 10
                    and data["query"] in queries
                ):
                    matches.append(cid)
            allow(len(matches) == 1)
            cid = matches[0]
            self.dispatch.search(data["query"])
            self.admitted_searches.add(cid)
            return Forward(
                req.path,
                headers,
                encode(data),
                delivered=lambda: self.searched.add(cid),
                receipt=lambda event: (
                    "error" not in event and isinstance(event.get("results"), list)
                ),
            )
        anthropic = self.route.protocol == "anthropic_messages"
        expected = (
            ("/v1/messages" if anthropic else "/chat/completions")
            if custom
            else "/anthropic/v1/messages"
        )
        data.pop("dsh_session_log", None)
        data.pop("dsh_plugin_packages", None)
        options = (
            {"system", "max_tokens", "thinking", "output_config"}
            if not custom or anthropic
            else {"max_completion_tokens", "stream_options", "store"}
        )
        allow(
            req.path == expected
            and (not req.query or (anthropic and req.query == "beta=true"))
            and data.keys() <= {"model", "messages", "tools", "stream"} | options
            and data.get("store", False) is False
            and data.get("model") == self.turn.model.id
            and data.get("stream") is True
            and isinstance(data.get("messages"), list)
        )
        allowed = (
            self.operations
            | ({READ} if self.reader else set())
            | ({SEARCH} if self.search else set())
        )
        if self.checklist:
            allowed.add(CHECKLIST)
        tools = data.get("tools", [])
        allow(isinstance(tools, list) and len(tools) <= len(allowed))
        exposed = set()
        for tool in tools:
            allow(isinstance(tool, dict))
            if custom and not anthropic:
                allow(
                    tool.get("type") == "function"
                    and isinstance(tool.get("function"), dict)
                )
                name = tool["function"].get("name")
            else:
                name = tool.get("name")
            allow(isinstance(name, str) and name in allowed and name not in exposed)
            exposed.add(name)
        self.dispatch.model(
            data["messages"],
            self.turn.prompt,
            not custom or anthropic,
            allowed,
            self.client,
        )
        if not custom or anthropic:
            headers["anthropic-version"] = "2023-06-01"
        headers["accept"] = "text/event-stream"
        experience.apply(self.turn, data, expected)
        return Forward(
            expected + ("?beta=true" if req.query else ""),
            headers,
            encode(data),
            generation=True,
            on_error=refusals(self.turn, read=READ, search=SEARCH),
        )

    async def prepare(self):
        # The upstream model request always consumes the normal network budget.
        self.ctx.authorize()
        if not self.turn and self.route.kind != "custom":
            payload = await fetch(self.ctx, "/models", self.headers)
            rows = payload.get("data")
            require(
                isinstance(rows, list) and rows,
                "MODEL_UNAVAILABLE",
                503,
            )
            changes = discovery(self.ctx)
            for row in rows:
                if isinstance(row, dict) and valid(row.get("id")):
                    changes.source(row["id"], row)
            self.inspected = tuple(
                item["id"]
                for item in rows
                if isinstance(item, dict)
                and valid(item.get("id"))
                and (
                    "api_capabilities" not in item
                    or (
                        isinstance(item["api_capabilities"], dict)
                        and isinstance(
                            item["api_capabilities"].get("anthropic_messages"), dict
                        )
                    )
                )
            )
            require(self.inspected, "DSH_NO_MODELS", 503)
            self.listing = encode(payload)
        self.ctx.authorize()

    async def start(self):
        self.ctx.authorize()
        require(self.turn or self.route.kind == "custom" or self.listing, POLICY, 503)
        plan = image(self.ctx.program)
        private = target().paths.private
        plan.env["DSH_HOME"] = private("dsh")
        plan.node_store = private("dsh/sessions")
        self.mcp = self.turn.servers(plan) if self.turn else []
        fake = "isolated-" + secrets.token_hex(24)
        if self.route.kind == "account":
            credentials = {
                "records": {
                    OFFICIAL: {
                        "kind": "grant",
                        "payload": {"version": 1, "issuer": PLATFORM, "token": fake},
                    }
                }
            }
        else:
            key_name = (
                "CURIO_KEY" if self.route.kind == "custom" else "DEEPSEEK_API_KEY"
            )
            credentials = {"refs": {key_name: fake}}
        plan.files[private("dsh/.credentials.yaml")] = encode(
            {"version": 1, **credentials}
        )
        plan.files[private("bridge.mjs")] = BRIDGE.read_bytes()
        patches = patch(
            self.route,
            bool(self.headers),
            private("bridge.mjs"),
            self.nonce,
            self.reader,
            self.search,
            None,
            operations=self.operations,
            checklist=self.checklist,
            model=self.turn.model.id if self.turn else next(iter(self.inspected), None),
        )
        # This is a disposable question directory. Never discover ancestor
        # workspaces, project instructions or skills outside this invocation.
        patches[:0] = [
            {"id": "skill-filesystem", "disabled": True},
            # Curio never forwards session logs. Do not start a separate
            # hardware inventory process to populate those fields either.
            {"id": "session-log-deepseek", "disabled": True},
            {"id": "session-telemetry-otel", "disabled": True},
            {
                "id": "agent-instructions",
                "config": {
                    "projectRootMarkers": [],
                    "instructionFileCandidates": [],
                    "localInstructionFileCandidates": [],
                    "maxBytes": 65536,
                },
            },
        ]
        if experience.enabled(self.turn):
            patches.insert(
                0,
                {
                    "id": "system-prompt",
                    "config": {"personaSuffix": experience.INSTRUCTIONS},
                },
            )
        if self.turn and getattr(self.turn, "steering", None):
            plugin = (
                Path(__file__).parents[2] / "harness_plugins" / "dsh" / "steering.mjs"
            )
            hook = private(plugin.name)
            plan.files[hook] = plugin.read_bytes()
            patches[-1]["insert"].append({"name": hook, "id": "curio-steering"})
        plan.files[private("patch.yml")] = encode(patches)
        plan.command.extend(["--profile", "acp", "--patch", private("patch.yml")])
        self.process = Process(self.ctx.authorize, self.network)
        self.proc = await self.process.start(plan)

    def valid(self):
        return self.proc.returncode is None

    async def close(self):
        self.closed = True
        try:
            if self.process:
                await self.process.close()
            else:
                # Authorization or catalog validation can fail before spawning.
                await self.network.close()
        finally:
            self.headers.clear()
            self.client.results.clear()
            self.client.failures.clear()
            self.listing = None


@asynccontextmanager
async def client(ctx, secret, turn=None):
    runtime = Runtime(ctx, secret, turn)
    try:
        await runtime.prepare()
        # Only a catalog probe answers /models locally. A real turn may still
        # contact its provider while opening, so never suspend its deadline.
        with ctx.bootstrap() if turn is None else nullcontext():
            await runtime.client.open()
        ctx.authorize()
        yield runtime.client
    finally:
        await runtime.close()


async def catalog(ctx, secret):
    async with client(ctx, secret) as session:
        changes = discovery(ctx)

        def reuse(name, label, configured):
            prior = changes.reuse(
                name,
                getattr(session, "agent", None),
                configured.efforts if configured else None,
                configured.context_window if configured else None,
            )
            if prior:
                return prior.model_copy(update={"label": label})

        allowed = set(session.runtime.inspected)
        custom = ctx.profile.kind == "custom"
        rows = await session.models(
            eligible=lambda name: custom or name in allowed, reuse=reuse
        )
        result = [
            row.get("cached")
            or Native(
                id=name,
                agent=getattr(session, "agent", None),
                label=row["label"],
                context_window=row["context_window"],
                **effort_fields(row["efforts"], row.get("default_effort")),
            )
            for name, row in rows.items()
            if custom or name in allowed
        ]
        require(result, "DSH_NO_MODELS", 503)
        ctx.authorize()
        return result
