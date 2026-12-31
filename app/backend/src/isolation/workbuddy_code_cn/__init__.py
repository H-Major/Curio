"""One SDK child per managed ACP operation. The IDE owns the login throughout."""

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

from db import Fault, file_io, require
from harness_plugins import activity, agent
from harness_plugins.catalog import choices, effort_fields
from harness_plugins.protocol import finish_reason
from harness_plugins.workbuddy_code_cn import account
from harness_plugins.workbuddy_code_cn.spec import ID
from personal_connections.driver import Result
from personal_credentials import Model
from personal_credentials.models import NativeConnection
from personal_credentials.safe import encode

from ..decisions import check_turn
from ..process import Process, image

PROTOCOL = "HARNESS_PROTOCOL"
ERRORS = {
    "LOGIN_REQUIRED",
    "CATALOG_UNAVAILABLE",
    "HARNESS_UNAVAILABLE",
    "MODEL_UNAVAILABLE",
    "UNSUPPORTED_EFFORT",
    "UNCONFIRMED_COMPLETION",
}


def supports(program, profile=None):
    return bool(
        program
        and program.harness_id == ID
        and program.source == "host"
        and program.node
        and program.script
        and program.accepted()
        and (
            profile is None
            or (
                isinstance(profile, NativeConnection)
                and profile.host_login
                and profile.provider == profile.kind == ID
                and profile.purpose == "oauth"
                and not profile.base_url
            )
        )
    )


def supports_login(program):
    return False


def check(ctx, secret):
    ctx.authorize()
    require(
        secret is None and ctx.harness_id == ID and supports(ctx.program, ctx.profile),
        "PERMISSION_DENIED",
        403,
    )


async def rotate(ctx, secret):
    # Account proof is checked inside the same process that receives the prompt.
    check(ctx, secret)
    require(
        ctx.profile.identity and ctx.profile == ctx.connection, "LOGIN_REQUIRED", 403
    )


def thought_levels(row, selector):
    reasoning = row.get("reasoning") or {}
    declared = (
        reasoning.get("supportedEfforts") if isinstance(reasoning, dict) else None
    )
    if isinstance(declared, list):
        labels = choices(selector.get("options"))
        allowed = [
            {"value": key, "label": labels.get(key, key)}
            for key in declared
            if isinstance(key, str)
        ]
        if reasoning.get("canDisableThinking") is True:
            allowed.append({"value": "disabled", "label": "关闭思考"})
        return effort_fields(allowed, reasoning.get("defaultEffort"))
    if row.get("supportsReasoning") is False:
        return {}
    return effort_fields(selector.get("options"), selector.get("currentValue"))


def models(program, options, product):
    selectors = agent.options(options)
    stamp = agent.identity(program, selectors)
    effort = selectors.get("thought_level", {})
    metadata = {
        m["id"]: m
        for m in product.get("models", [])
        if isinstance(m, dict) and isinstance(m.get("id"), str)
    }
    result = []
    for key, label in choices(selectors.get("model", {}).get("options")).items():
        row = metadata.get(key, {})
        window = row.get("maxInputTokens")
        result.append(
            Model(
                id=key,
                agent=stamp,
                label=label if len(label) <= 128 else None,
                context_window=window if type(window) is int and window > 0 else None,
                vision=row.get("supportsImages") is True,
                read_available=True,
                verified=True,
                program_fingerprint=program.fingerprint,
                **thought_levels(row, effort),
            )
        )
    require(result, "MODEL_UNAVAILABLE", 503)
    return result


async def send(proc, **message):
    proc.stdin.write(encode(message) + b"\n")
    await proc.stdin.drain()


async def receive(proc, ctx):
    # Node and the bundled runtime may also print diagnostic lines to stdout.
    for _ in range(64):
        raw = await proc.stdout.readline()
        ctx.authorize()
        require(raw, "UNCONFIRMED_COMPLETION", 503)
        if raw.startswith(b"curio-wbcn: "):
            break
    else:
        raise Fault(PROTOCOL, 503)
    packet = json.loads(raw.removeprefix(b"curio-wbcn: "))
    require(isinstance(packet, dict), PROTOCOL, 503)
    if packet.get("type") == "error":
        code = packet.get("code")
        raise Fault(code if code in ERRORS else PROTOCOL, 503)
    return packet


@asynccontextmanager
async def session(
    ctx, turn=None
) -> AsyncIterator[tuple[asyncio.subprocess.Process, str, list, dict]]:
    marker, product = await file_io(account.authorized_product, ctx.program)
    plan = image(ctx.program)
    plan.env.update(
        CODEBUDDY_AUTH_FILE_PATH=str(marker), CODEBUDDY_DISABLE_PLUGIN_INSTALLS="1"
    )
    servers = (
        [dict(server, type="stdio") for server in turn.servers(plan)]
        if turn and turn.reader
        else []
    )
    sandbox = Process(ctx.authorize)
    proc = None
    try:
        with ctx.bootstrap():
            proc = await sandbox.start(plan)
        from development.worker import identity as directory_identity
        from timeline.runtime import current

        e = current.get() if turn and turn.owner_native else None
        cwd = None
        if e and turn:
            require(
                e.ticket.grant.role == "admin"
                and ctx.owner == e.ticket.grant.user_id
                and turn.target in e.ticket.targets
                and not getattr(turn.target, "demo_versions", None)
                and e.harness == ctx.harness_id
                and e.directory,
                "PERMISSION_DENIED",
                403,
            )
            e.ticket.check()
            assert e.directory
            cwd = e.directory["path"]
            require(
                directory_identity(cwd) == e.directory["identity"], "DIRECTORY_CHANGED"
            )
        await send(
            proc,
            product=product,
            servers=servers,
            inspect=turn is None,
            native=bool(e),
            cwd=cwd,
        )
        ready = await receive(proc, ctx)
        require(ready.get("type") == "ready" and ready.get("identity"), PROTOCOL, 503)
        identity = ready["identity"]
        require(
            not ctx.profile.identity or identity == ctx.profile.identity,
            "LOCAL_CONNECTION_CHANGED",
            403,
        )
        yield proc, identity, ready["options"], product
        # Give the SDK a short chance to release its managed account/session
        # before the normal process-tree cleanup. Never await another turn.
        assert proc.stdin is not None
        proc.stdin.close()
        with suppress(TimeoutError):
            async with asyncio.timeout(1):
                await proc.wait()
    except asyncio.CancelledError:
        if proc and proc.stdin and turn and not proc.stdin.is_closing():
            with suppress(OSError, TimeoutError):
                async with asyncio.timeout(1):
                    await send(proc, type="cancel")
                    await proc.wait()
        raise
    except (OSError, ValueError, TypeError, KeyError, EOFError):
        raise Fault(PROTOCOL, 503) from None
    finally:
        await sandbox.close()


async def inspect(ctx, secret):
    check(ctx, secret)
    async with session(ctx) as (_, identity, options, product):
        if ctx.discovery.identify:
            await ctx.discovery.identify(identity)
        return Result(identity=identity, models=models(ctx.program, options, product))


class Messages:
    """A terminal full message may repeat, complete or correct previous chunks."""

    def __init__(self, turn):
        self.turn = turn
        self.parts = {}

    def apply(self, event):
        key, text = event.get("id") or "", event["text"]
        require(isinstance(text, str) and isinstance(key, str), PROTOCOL, 503)
        old = self.parts.get(key, "")
        new = text if event.get("full") else old + text
        self.parts[key] = new
        if old == new:
            return
        if new.startswith(old) and next(reversed(self.parts)) == key:
            self.turn.delta(new[len(old) :])
        else:
            require(self.turn.replace, PROTOCOL, 503)
            self.turn.replace("".join(self.parts.values()))


async def generate(ctx, secret, turn):
    await rotate(ctx, secret)
    check_turn(ctx, turn)
    require(not turn.search and not turn.operations, "PERMISSION_DENIED", 403)
    async with session(ctx, turn) as (proc, _, options, _):
        model = turn.model
        require(model in ctx.profile.models and model.agent, "MODEL_UNAVAILABLE", 403)
        agent.confirm(model.agent, agent.identity(ctx.program, options))
        await send(proc, type="select", model=model.id, effort=turn.effort)
        receipt = await receive(proc, ctx)
        require(receipt.get("type") == "selected", PROTOCOL, 503)
        selected = agent.options(receipt["options"])
        agent.confirm(model.agent, agent.identity(ctx.program, selected))
        require(selected["model"]["currentValue"] == model.id, "MODEL_UNAVAILABLE", 503)
        if turn.effort is not None:
            require(
                selected.get("thought_level", {}).get("currentValue") == turn.effort,
                "UNSUPPORTED_EFFORT",
                503,
            )
        blocks = [{"type": "text", "text": turn.prompt}]
        for img in turn.images or ():
            blocks.append(
                {"type": "image", "mimeType": img["mime_type"], "data": img["data"]}
            )
        import answer_files
        from timeline.runtime import before_prompt, current, trace_for

        e = current.get() if turn.owner_native else None
        trace = trace_for(e) if e else None
        if e:
            workspace = answer_files.current.get()
            if workspace and not turn.private:
                await workspace.stage_inputs()
                blocks[0]["text"] += (
                    f"\n授权输入副本位于 {workspace.inputs}/<附件ID>/<文件名>。"
                    f"将成品复制到 {workspace.out}/ 顶层，用 [下载](outputs/文件名) 引用。"
                )
            await before_prompt()
        ctx.authorize()
        activity.generating()
        await send(proc, type="prompt", prompt=blocks)
        messages = Messages(turn)
        tasks = set()
        try:
            while True:
                event = await receive(proc, ctx)
                match event.get("type"):
                    case "message":
                        if e:
                            e.message(event.get("id"))
                        messages.apply(event)
                    case "update" if trace:
                        trace.observe_update(event["update"])
                    case "interaction" if trace:
                        tasks.add(
                            asyncio.create_task(interact(ctx, proc, trace, event))
                        )
                    case "progress":
                        activity.progress()
                    case "usage":
                        used, size = event.get("used"), event.get("size")
                        if (
                            type(used) is int
                            and type(size) is int
                            and 0 <= used <= size
                        ):
                            turn.usage(used, size)
                    case "end":
                        finish_reason(event.get("reason"))
                        turn.read_receipt()
                        return
                    case _:
                        raise Fault(PROTOCOL, 503)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)


async def interact(ctx, proc, trace, event):
    from harness_plugins.permissions import option_id
    from timeline.interactions import form

    data = event["data"]
    result = None
    if event["kind"] == "permission":
        options = data.get("options", [])
        result = option_id(options, "allow_once")
        if not result:
            choices = [
                {"id": o["optionId"], "label": o.get("name") or o["optionId"]}
                for o in options
                if o.get("optionId")
            ]
            if choices:
                result = await trace.ask(
                    (data.get("toolCall") or {}).get("title") or "工具需要授权", choices
                )
    elif event["kind"] == "form":
        result = await form(trace, data)
    ctx.authorize()
    await send(proc, type="reply", id=event["id"], value=result)
