"""One disposable agy process per call. Only the ACP protocol is shared with legacy."""

from __future__ import annotations

import asyncio
import hashlib
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import cast

from antigravity_cli.client import Client, classify
from antigravity_cli.runtime import Runtime as Legacy
from antigravity_cli.runtime import policy
from antigravity_cli.verification import question
from attachments import BlobStore, ToolEnv
from db import Fault, Settings, require, uid
from harness_plugins import activity as clock
from harness_plugins.catalog import effort_fields
from personal_connections import Result, Verification
from personal_connections.incremental import discovery
from personal_credentials import Model
from personal_credentials.safe import encode
from reader_broker import AuthorizedBlob, ReaderBroker

from ..decisions import check_turn
from ..process import HOME, MCP, WORK, Process, image, machine
from ..turn import Turn
from . import gemini, google


def supports(program, profile=None):
    """Executable combinations to qualify using the production process and sandbox."""
    return bool(
        machine() in {"wsl2", "linux"}
        and program.harness_id == "antigravity"
        and (program.version in {"1.5.30", "1.6.0"} or program.accepted())
        and (
            profile is None
            or (
                profile.kind == "gemini_key"
                and profile.provider == "google"
                and profile.purpose == "api_key"
                and not profile.base_url
            )
        )
    )


def supports_login(program):
    # Both qualified agy versions can sign in but do not acknowledge our restricted
    # agent under the Google subscription profile. Never offer an unqualified
    # flow or map an existing Google identity to a different paid provider.
    return False


async def login(ctx, present, get_code):
    raise Fault("LOGIN_REQUIRED", 503)


class Runtime:
    """ACP transport with no host profile, writable host directory or fallback launcher."""

    cwd = WORK

    def __init__(self, ctx, secret, turn):
        self.ctx = ctx
        self.turn = turn
        self.operations = turn.operation_names("") if turn else set()
        self.operation_servers = []
        self.checklist = bool(turn and turn.local_state)
        self.history = gemini.Transcript(self.operations, checklist=self.checklist)
        self.reader = MCP if turn and turn.reader else None
        self.search = bool(turn and turn.search)
        self.oauth = ctx.profile.purpose == "oauth"
        if self.oauth:
            require(turn is None, "PERMISSION_DENIED", 403)
            network = google.Routes(ctx).network()
            self.files = secret
        else:
            network = gemini.gateway(ctx, secret, turn, self.history) if turn else None
            self.native_program = ctx.program
            self.expected_agent = turn.model.agent if turn else None
        self.sandbox = Process(ctx.authorize, network)
        self.proc = None

    def valid(self):
        self.ctx.authorize()
        return not self.sandbox.done

    def confirm(self):
        require(self.valid(), "PERMISSION_DENIED", 403)

    async def start(self, *args):
        self.ctx.authorize()
        plan = image(self.ctx.program)
        plan.command.extend(args)
        settings = policy(not self.oauth, bool(self.reader or self.operations))
        settings.pop("agentMode", None)
        plan.files[HOME + "/.gemini/antigravity-cli/settings.json"] = encode(settings)
        if self.operations:
            self.operation_servers = [self.turn.operations.server(plan)]
        if self.reader:
            plan.reader = self.turn.reader
        if self.oauth:
            if self.files is None:
                raise Fault("LOGIN_REQUIRED", 403)
            google.mount(plan, self.files)
            self.files = None
        else:
            gemini.configure(plan)
        self.proc = await self.sandbox.start(plan)
        return self.proc

    async def close(self, *, acp=None):
        await self.sandbox.close(acp=acp)


async def qualify_google(ctx, secret):
    """Only the protocol probe. Never send a user prompt during qualification."""
    require(
        ctx.profile.kind == "google" and ctx.profile.purpose == "oauth",
        "PERMISSION_DENIED",
        403,
    )
    runtime = Runtime(ctx, secret, None)
    client = Client(cast(Legacy, runtime), ctx.program.version)
    try:
        async with asyncio.timeout(20):
            await client.open()
            client.confirm()
    finally:
        await runtime.close(acp=client.conn)


class BoundClient(Client):
    async def session_update(self, session_id, update, **kwargs):
        await super().session_update(session_id, update, **kwargs)
        if self.callbacks and not self.error and self.sid == session_id:
            item = update.model_dump(mode="json", by_alias=True)
            if item["sessionUpdate"] in ("tool_call", "tool_call_update"):
                runtime = cast(Runtime, self.runtime)
                runtime.history.observe(item, runtime.turn)


@asynccontextmanager
async def worker(ctx, secret, turn=None):
    ctx.authorize()
    require(supports(ctx.program, ctx.profile), "HARNESS_UNAVAILABLE", 503)
    runtime = Runtime(ctx, secret, turn)
    # Client's existing runtime annotation predates the isolated transport.
    client = BoundClient(cast(Legacy, runtime), ctx.program.version)
    try:
        async with clock.initialization(20):
            with ctx.bootstrap():
                await client.open(turn.token if turn else None)
        ctx.authorize()
        yield client
    except Fault:
        raise
    except Exception as exc:  # noqa: BLE001 - do not expose ACP payloads
        raise Fault(classify(exc), 503) from None
    finally:
        await runtime.close(acp=client.conn)


async def inspect(ctx, secret):
    require(supports(ctx.program, ctx.profile), "HARNESS_UNAVAILABLE", 503)
    allowed = await gemini.catalog(ctx, secret)
    async with worker(ctx, secret) as client:
        changes = discovery(ctx)

        def reuse(name, label, window):
            exact = gemini.inference_id(name)
            if exact is None:
                return None
            prior = changes.reuse(
                name,
                getattr(client, "agent", None),
                allowed[exact],
                ctx.profile.kind,
                "paid",
                window,
                source=exact,
            )
            if prior:
                return prior.model_copy(update={"label": label})

        models = []
        for row in await client.models(
            eligible=lambda name: gemini.inference_id(name) in allowed, reuse=reuse
        ):
            native = row["native_id"]
            exact = gemini.inference_id(native)
            if exact is None or exact not in allowed:
                continue
            if "cached" in row:
                models.append(row["cached"])
                continue
            models.append(
                Model(
                    id=native,
                    agent=getattr(client, "agent", None),
                    label=row["label"],
                    source=ctx.profile.kind,
                    billing="paid",
                    context_window=row["context_window"],
                    **effort_fields(row["efforts"], row.get("default_effort")),
                    catalog_status="listed" if allowed[exact] else "unconfirmed",
                )
            )
        require(models, "MODEL_UNAVAILABLE", 503)
        ctx.authorize()
        return Result(models=models)


async def run(ctx, secret, turn):
    require(
        not turn.images and bool(turn.reader) == bool(turn.token),
        "FILE_READER_UNAVAILABLE",
        422,
    )
    async with worker(ctx, secret, turn) as client:
        await client.generate(
            turn.model.id,
            turn.effort,
            turn.prompt,
            turn.delta,
            turn.usage,
            turn.approve,
            ctx.authorize,
            turn.activity,
        )
        ctx.authorize()
        return client.completed


async def generate(ctx, secret, turn):
    check_turn(ctx, turn)
    await run(ctx, secret, turn)


async def verify(ctx, secret, model: str, read: bool, search: bool):
    ctx.authorize()
    selected = next((m for m in ctx.profile.models if m.id == model), None)
    if not selected or not (read or search):
        raise Fault("MODEL_UNAVAILABLE", 503)
    marker = secrets.token_hex(6)
    aid = uid() if read else None
    run_id = uid()
    answer = []

    async def approve():
        ctx.authorize()
        return search

    with TemporaryDirectory(prefix="ct-google-test-") as tmp:
        broker = token = None
        try:
            if aid:
                cfg = Settings(data=Path(tmp), owner_id=None)
                store = BlobStore(cfg)
                data = f"资料编号 {marker}\nPython 3.12.0 正式发布日期 2023-10-02\n".encode()
                store.object_path(aid).write_bytes(data)
                tools = await asyncio.to_thread(ToolEnv.detect, cfg)
                broker = ReaderBroker(store, tools)
                await broker.start()
                require(broker.ready, "FILE_READER_UNAVAILABLE", 422)
                token = broker.register_run(
                    run_id,
                    run_id,
                    1,
                    [
                        AuthorizedBlob(
                            aid,
                            aid,
                            hashlib.sha256(data).hexdigest(),
                            "txt",
                            "available",
                        )
                    ],
                )
            turn = Turn(
                selected,
                selected.default_effort,
                search,
                question(aid, search),
                answer.append,
                lambda *_: None,
                approve,
                reader=broker.sock_path if broker else None,
                token=token,
                broker=broker,
            )
            await run(ctx, secret, turn)
            ctx.authorize()
            text = "".join(answer)
            return Verification(
                bool(text.strip()),
                *[
                    turn.results.get(k) == "supported"
                    for k in ("read", "search", "read_search")
                ],
            )
        finally:
            if broker:
                broker.revoke_run(run_id)
                await broker.close()


async def rotate(ctx, secret):
    # The account adapter currently qualifies only Gemini key mode. Do not
    # refresh a migrated Google login until its restricted agent is qualified.
    raise Fault("LOGIN_REQUIRED", 403)
