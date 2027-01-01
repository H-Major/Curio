"""The development adapter reuses the workspace scheduler and its single-use leases."""

from __future__ import annotations

import asyncio
import json
import shutil
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager, AsyncExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Protocol

import answer_files
from acp_proxy.history import signature
from db import Fault, current_principal, require
from harness_plugins.agent import ChatMode
from harness_plugins.delivery import Delivery
from harness_plugins.registry import BUILTINS
from identity.common import is_remote
from personal_connections.driver import Operation
from personal_credentials import VaultError
from workspaces.tasks import Target

from . import host
from .bindings import DEFAULT, is_native

OMITTED = "\n【上下文超过容量，已省略中间历史】\n"


def native_history(turns, room):
    """Preserve the initial instructions and latest work without running another agent."""
    data = "\n\n".join(turns).encode()
    if len(data) <= room:
        return data.decode()
    available = room - len(OMITTED.encode())
    require(available > 8, "INPUT_TOO_LONG", 422)
    start = available // 4
    return (
        data[:start].decode(errors="ignore")
        + OMITTED
        + data[-(available - start) :].decode(errors="ignore")
    )


def binary(runtime, spec):
    backend = host.backend()
    selected = runtime.gateway.programs.get(spec.id)
    if selected:
        executable = getattr(selected, "executable", None)
        return selected, str(executable) if executable else None
    name = spec.program.binary_name or spec.id
    path = name if backend.delegated_account() else shutil.which(name)
    return None, path


def version(runtime, spec):
    require(
        spec and spec.development and not runtime.demo,
        "HARNESS_UNAVAILABLE",
        503,
    )
    row = runtime.gateway.auth.db.execute(
        "SELECT enabled,revision FROM harness_policy WHERE harness_id=?", (spec.id,)
    ).fetchone()
    # An unconfigured installation can use its native CLI. An explicit
    # deactivation takes precedence over installation discovery.
    require(row and (row[0] or row[1] == 1), "HARNESS_UNAVAILABLE", 503)
    state = runtime.gateway.tasks.execution_vault(runtime.jobs).list(spec.id)
    require(state.enabled or state.activation_revision == 1, "HARNESS_UNAVAILABLE", 503)
    program, path = binary(runtime, spec)
    require(path, "HARNESS_UNAVAILABLE", 503)
    return row[1], state.activation_revision, program.fingerprint if program else path


def available(runtime, spec):
    who = current_principal.get()
    if not who or who.role != "admin" or not spec.development:
        return False
    try:
        version(runtime, spec)
        return True
    except (Fault, VaultError, OSError):
        return False


def native_target(provider, model, directory):
    h = provider.harness_id
    require(BUILTINS.require(h).development, "MODEL_UNAVAILABLE", 422)
    revision, personal, fingerprint = version(provider.runtime, BUILTINS.require(h))
    return Target(
        "answer",
        h,
        model,
        revision,
        personal,
        program_fingerprint=fingerprint,
        read=True,
        vision=True,
        development=directory,
    )


class Checkpoint(Protocol):
    identity: str | None

    async def prepare(self, ctx, turn, cwd) -> None: ...
    async def save(self, client, turn) -> None: ...


class Launch:
    def __init__(self, root, executable, program, binding, secret, *, chat=None):
        self.root = Path(root)
        self.command = [executable]
        self.program = program
        self.chat = chat
        self.chat_mode: ChatMode | None = None
        self.host = host.Personal() if chat is not None else host
        self.delegated = (
            None if chat is not None else host.backend().delegated_account()
        )
        self.env = {} if self.delegated else host.environment()
        if chat is not None:
            # Do not let another provider login in the service environment
            # override the selected connection or leak into ordinary tools.
            for name in tuple(self.env):
                if name.upper().endswith(("_API_KEY", "_AUTH_TOKEN", "_ACCESS_TOKEN")):
                    self.env.pop(name)
            existing = self.env.get("NO_PROXY", self.env.get("no_proxy", ""))
            self.env["no_proxy"] = self.env["NO_PROXY"] = "localhost,127.0.0.1,::1," + existing
        self.binding = binding
        self.secret = secret
        self.model = binding.native.id if binding else None
        self.auth = None
        self.prompt_error: Callable[[dict], str | None] | None = None
        self.check_connection = None
        self.fork_before = None
        self.checkpoint: Checkpoint | None = None
        self.endpoint: Callable[..., AbstractAsyncContextManager] | None = None
        self.delivery: Delivery | None = None
        self.trace_adapter = None
        self.channel = None
        self.stream_factory = None
        self.persistent_thread = False
        self.identity_files = []
        self.internal_fork = None
        self.steer_with_prompt = False
        self.inbox_steering = False
        self.approval_mode: str | None = None

    @property
    def persistent(self):
        # A delegated account or disposable credential profile cannot be
        # re-identified from the host environment.
        return bool(self.identity_files) and not self.delegated and self.binding is None

    def identity(self):
        if not self.persistent:
            return None
        parts = []
        for name in [self.command[0], *getattr(self, "identity_files", ())]:
            path = Path(name).expanduser()
            try:
                st = path.stat()
                parts.append(
                    (str(path), st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)
                )
            except OSError:
                parts.append((str(path), None))
        # Only a digest is used in an encrypted per-workspace reference.
        return signature(
            [
                parts,
                self.approval_mode,
                host.backend().identity(),
                {
                    k: v
                    for k, v in self.env.items()
                    if k.endswith(
                        ("_KEY", "_TOKEN", "_BASE_URL", "_HOME", "_CONFIG_CONTENT")
                    )
                    or k == "HOME"
                },
            ]
        )

    def inherit(self, source: Path, folder: str, names: tuple[str, ...]):
        """Import only plugin-specified preferences into this temporary profile."""
        from contextlib import suppress

        for name in names:
            original = source / name
            dest = self.root / folder / name
            with suppress(OSError):
                if not original.exists():
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                if original.is_file():
                    shutil.copyfile(original, dest)
                elif original.is_dir():
                    try:
                        dest.symlink_to(original.resolve(), target_is_directory=True)
                    except OSError:
                        # Standard Windows accounts may lack symlink privileges.
                        shutil.copytree(original, dest, symlinks=True)

    def write(self, name, value):
        path = self.root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(
            value if isinstance(value, bytes) else json.dumps(value).encode()
        )
        return str(path)


class Developer:
    """Bound directory facade. Account-backed calls share the owner dispatcher."""

    rebuild_on_session_error = False
    unavailable_code = "DEVELOPMENT_UNAVAILABLE"

    def __init__(self, provider):
        self.managed = provider
        self.harness_id = provider.harness_id
        require(BUILTINS.get(self.harness_id), "HARNESS_UNAVAILABLE", 503)
        self.plugin = BUILTINS.require(self.harness_id)
        require(
            self.plugin.development,
            "HARNESS_UNAVAILABLE",
            503,
        )
        self.runtime = provider.runtime

    @property
    def caps(self):
        return {"files": self.managed.tools.files_capability(), "auth_account": None}

    def validate(self, model, effort):
        if is_native(model):
            require(self.plugin.development, "MODEL_UNAVAILABLE", 422)
            require(0 < len(model) <= 4096 and effort is None, "MODEL_UNAVAILABLE", 422)
            version(self.runtime, self.plugin)
        else:
            self.managed.validate(model, effort)

    def model_files(self, model):
        if is_native(model):
            return self.managed.tools.model_files_capability(vision=True)
        return self.managed.model_files(model)

    def supports_search(self, model):
        # Native project tools obey the selected agent's policy, never the
        # ordinary search proxy/approval protocol.
        return False

    def model_window(self, model):
        return None if is_native(model) else self.managed.model_window(model)

    async def summarize(self, text, model, effort, max_bytes):
        require(not is_native(model), "SUMMARY_NOT_CONFIGURED", 422)
        return await self.managed.summarize(text, model, effort, max_bytes)

    def compatible(self, sid, model):
        return self.managed.compatible(sid, model)

    async def open_for(self, *args, **kwargs):
        return await self.managed.open_for(*args, **kwargs)

    async def release(self, sid):
        await self.managed.release(sid)

    async def verified_binary(self):
        program, executable = binary(self.runtime, self.plugin)
        if program:
            programs = self.managed.gateway.programs
            require(
                await programs.verify(self.harness_id, development=True) is program,
                "HARNESS_UNAVAILABLE",
                503,
            )
        return program, executable

    async def fork_at(self, ref, model, effort, *, state=None):
        """A non-generating ACP operation. No reader or background task grant."""
        from .acp import Conversation

        ticket = self.managed.ticket()
        target = ticket.targets[0]
        if not (
            ticket.grant.role == "admin"
            and target.development
            and target.model == model
            and is_native(model)
            and not host.backend().delegated_account()
        ):
            return None
        directory = json.loads(target.development)
        program, executable = await self.verified_binary()
        ticket.check()
        with TemporaryDirectory(prefix="curio-fork-") as root:
            launch = Launch(root, executable, program, None, None)
            factory = self.plugin.development
            assert factory
            factory()(launch)
            # Compare the source with this turn's policy without granting a
            # non-generating fork any auto-approval flags.
            launch.approval_mode = ticket.approval_mode
            if model != DEFAULT:
                launch.model = model[len(DEFAULT) + 1 :]
            client = Conversation(launch, directory, ticket.check, None, None, None)
            return await client.fork(ref, ticket.request_id, effort)

    async def generate(
        self,
        sid,
        model,
        effort,
        prompt,
        delta,
        usage,
        approve,
        *,
        images=None,
        activity=None,
        replace=None,
    ):
        from .acp import Conversation
        from .background import bridge

        p = self.managed
        ticket = p.ticket()
        frozen = ticket.targets[0]
        entry = p.sessions.get(sid)
        require(
            ticket.grant.role == "admin"
            and frozen.development
            and frozen.purpose == "answer"
            and entry
            and not entry.private
            and not entry.consumed
            and entry.target == frozen
            and model == frozen.model
            and ticket.run,
            "PERMISSION_DENIED",
            403,
        )
        assert entry and frozen.development and ticket.run
        if not is_native(model) and not host.backend().delegated_account():
            return await p.generate(
                sid,
                model,
                effort,
                prompt,
                delta,
                usage,
                approve,
                images=images,
                activity=activity,
                replace=replace,
            )
        entry.consumed = True
        directory = json.loads(frozen.development)
        hub = self.runtime.development
        from timeline.runtime import current, trace_for

        execution = current.get()
        trace = (
            trace_for(execution)
            if execution
            else hub.trace(ticket.run, directory["project_id"])
        )
        owner = asyncio.current_task()

        def check():
            require(
                owner
                and not owner.cancelling()
                and (
                    ticket.side_active() and ticket.valid()
                    if ticket.side_chat
                    else ticket.jobs.live(ticket.run)
                )
                and p.sessions.get(sid) is entry
                and not trace.closed,
                "INTERRUPTED",
            )

        try:
            check()
            await host.call("check", directory=directory)
            program, executable = await self.verified_binary()
            binding = secret = None
            if not is_native(model):
                binding = p.bind(model)
                ctx = Operation(
                    p.owner,
                    self.harness_id,
                    program,
                    binding.item,
                    binding.item,
                    is_remote(ticket.grant.entry),
                    check,
                    lambda: p.gateway.auth.domains,
                )
                ctx, secret = await p.gateway.connections.execution(
                    p.vault, ctx, ticket.request_id
                )
                ctx.authorize()

            async with AsyncExitStack() as stack:
                root = stack.enter_context(TemporaryDirectory(prefix="curio-run-"))
                launch = Launch(root, executable, program, binding, secret)
                launch.approval_mode = ticket.approval_mode
                factory = self.plugin.development
                assert factory
                factory()(launch)
                if model == DEFAULT:
                    launch.model = directory.get("native_model")
                if model.startswith(DEFAULT + "/"):
                    launch.model = model[len(DEFAULT) + 1 :]
                check()
                trace.configure(
                    harness=self.plugin.display_name,
                    cwd=directory["path"],
                    adapter=launch.trace_adapter,
                )
                trace.write(f"{self.plugin.display_name} · {directory['path']}\n")
                if OMITTED in prompt:
                    trace.add_notice(
                        "上下文超过容量，已省略中间历史",
                        level="warning",
                        code="OMITTED",
                        key="omitted",
                    )
                    trace.write(OMITTED)
                mcp = []
                if entry.token:
                    reader = host.backend().attachments(p.broker, entry.token, check)
                    mcp.append(await stack.enter_async_context(reader))
                if not getattr(ticket, "side_chat", False):
                    background = await stack.enter_async_context(
                        bridge(
                            hub, trace, ticket.run, directory, root, check, launch.delegated
                        )
                    )
                    mcp.append(background)
                    from session_messaging.bridge import bridge as session_bridge

                    folder = Path(root) / "sessions"
                    folder.mkdir(mode=0o700)
                    mcp.append(
                        await stack.enter_async_context(
                            session_bridge(host.backend(), folder, ticket, launch.delegated)
                        )
                    )
                workspace = answer_files.current.get()
                if workspace and workspace.base:
                    if launch.delegated:
                        await host.grant_access(
                            workspace.base, launch.delegated, writable=False
                        )
                        await host.grant_access(workspace.out, launch.delegated)
                    prompt += (
                        f"\n\n本轮授权输入副本位于 {workspace.inputs}/<附件ID>/<文件名>。"
                        "\nCurio 文件交付规则：用户要求提供文件、下载或文件链接时，"
                        "除了在项目中完成指定操作，还必须使用工具"
                        f"将成品复制到 {workspace.out}/ 顶层，保留原文件名。"
                        "这是本轮专用的交付目录，项目中已有同名文件也需要这一步。"
                        "复制成功后用 [下载](outputs/文件名) 引用。"
                        "本地绝对路径、file://、仅文件名的链接都不能下载。"
                        "复制失败时说明原因。不要输出临时路径或复制无关文件。"
                    )
                client = Conversation(
                    launch, directory, check, trace, delta, usage, replace=replace
                )
                try:
                    await client.send(
                        prompt, effort, mcp, images=images, attempt=ticket.native
                    )
                finally:
                    if (
                        client.model
                        and model == DEFAULT
                        and ticket.run in ticket.jobs.runs
                    ):
                        ticket.jobs.runs[ticket.run]["development_model"] = client.model
        except Fault as exc:
            trace.add_notice(exc.code, level="error", code=exc.code)
            trace.write(f"\n{exc.code}\n")
            raise
        finally:
            p.sessions.pop(sid, None)
            trace.finish()
            if ticket.run in ticket.jobs.runs:
                ticket.jobs.runs[ticket.run]["development_summary"] = (
                    trace.persistent_summary()
                )
