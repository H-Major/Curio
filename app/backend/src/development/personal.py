"""Native account-backed ACP for answers, titles and summaries."""

from __future__ import annotations

import asyncio
from contextlib import AsyncExitStack
from tempfile import TemporaryDirectory

import answer_files
from acp_proxy.history import CannotResume
from db import require
from harness_plugins import agent, experience, permissions
from harness_plugins.registry import BUILTINS
from isolation.decisions import check_turn
from isolation.platforms import isolated_call
from tool_activity import ToolActivity

from . import host, worker
from .acp import Conversation
from .provider import Launch


def capability(call):
    name = call.get("name")
    if not isinstance(name, str):
        name = ""
    if name in ("websearch", "search_web", "web_search", "web_search_call"):
        return "search"
    raw = call.get("rawInput")
    if (
        "read_attachment" in name
        or isinstance(raw, dict)
        and raw.get("ToolName") == "read_attachment"
    ):
        return "attachment"
    if name in ("task", "delegate_task", "subagent"):
        return "delegate_task"
    if name in ("update_steps", "todo_write", "update_plan"):
        return "checklist"
    return "execute_code"


class PersonalConversation(Conversation):
    """Keep the selected native model, connection and agent bound to one invocation."""

    def __init__(self, launch, directory, check):
        self.turn = turn = launch.chat
        from timeline.runtime import current, trace_for

        execution = current.get()
        trace = trace_for(execution) if execution else None
        super().__init__(
            launch,
            directory,
            check,
            trace,
            turn.delta,
            turn.usage,
            replace=turn.replace,
        )
        self.activity = ToolActivity()
        self.used_tools = False
        self.agent = turn.model.agent

    def check_agent(self, state):
        if self.agent or self.launch.chat_mode:
            actual = agent.identity(
                self.launch.program, state, fixed=True, chat_mode=self.launch.chat_mode
            )
            agent.confirm(self.agent, actual)

    async def call(self, method, **params):
        result = await super().call(method, **params)
        if method in ("session/set_model", "session/set_config_option"):
            self.check_update(result)
        return result

    async def select(self, state, effort):
        self.check_agent(state)
        await super().select(state, effort)

    def check_update(self, data):
        if any(
            o.get("id") in ("mode", "agent") or o.get("category") == "mode"
            for o in data.get("configOptions", [])
        ):
            self.check_agent(data)

    async def answer(self, key, method, data):
        if (
            self.trace
            or method != "session/request_permission"
            or not self.sid
            or data.get("sessionId") != self.sid
        ):
            return await super().answer(key, method, data)
        self.check()
        call = data.get("toolCall") or {}
        kind = capability(call)
        grant = None
        if kind != "search" or self.turn.search:
            grant = await permissions.select(
                data.get("options", []), kind, self.turn, self.turn.approve
            )
        self.check()
        outcome = (
            {"outcome": "selected", "optionId": grant}
            if grant
            else {"outcome": "cancelled"}
        )
        await self.write(id=key, result={"outcome": outcome})

    def update(self, change):
        if change.get("sessionUpdate") == "config_option_update":
            self.check_update(change)
        if change.get("sessionUpdate") == "current_mode_update" and self.launch.chat_mode:
            self.launch.chat_mode.check(change.get("currentModeId"))
        if change.get("sessionUpdate") in ("tool_call", "tool_call_update"):
            self.used_tools = True
            cid = change.get("toolCallId")
            if isinstance(cid, str):
                prior = self.activity.current
                if change.get("status") in ("completed", "cancelled", "failed"):
                    self.activity.finish(cid)
                else:
                    kind = capability(change)
                    self.activity.start(
                        cid, kind, kind if kind in ("search", "attachment") else None
                    )
                if prior != self.activity.current and self.turn.activity:
                    self.turn.activity(self.activity.current)
        super().update(change)


@isolated_call
async def generate(ctx, secret, turn):
    """Use a versioned work directory selected by the scheduler, not by the client."""
    from workspaces.provider import Binding

    ctx.authorize()
    check_turn(ctx, turn)
    workspace = answer_files.current.get()
    spec = BUILTINS.require(ctx.harness_id)
    from timeline.runtime import current, trace_for

    execution = current.get()
    if execution:
        ticket = execution.ticket
        directory = execution.directory
        require(
            turn.owner_native
            and turn.approval_mode == "auto"
            and turn.target in ticket.targets
            and directory,
            "PERMISSION_DENIED",
            403,
        )
        if turn.target.development:
            require(not host.backend().delegated_account(), "DEVELOPMENT_ACCOUNT", 503)
    else:
        # Standalone program verification still supplies its own scratch workspace.
        require(
            workspace
            and workspace.base
            and workspace.private
            and not turn.private
            and turn.target.purpose == "answer"
            and not turn.target.development
            and turn.approval_mode in ("manual", "auto"),
            "PERMISSION_DENIED",
            403,
        )
        assert workspace
        ticket = workspace.ticket
        directory = {
            "path": str(workspace.work),
            "identity": worker.identity(workspace.work),
        }
    require(
        ticket.grant.role == "admin"
        and ticket.grant.user_id == ctx.owner
        and turn.target in ticket.targets
        and turn.target.execution
        and not experience.enabled(turn)
        and ctx.connection
        and spec.development,
        "PERMISSION_DENIED",
        403,
    )
    assert spec.development and ctx.connection and directory
    binding = Binding(
        ctx.connection,
        turn.model,
        turn.target.endpoint_revision,
        ctx.program.fingerprint,
    )
    async with AsyncExitStack() as stack:
        root = stack.enter_context(TemporaryDirectory(prefix="curio-chat-"))
        launch = Launch(
            root, str(ctx.program.executable), ctx.program, binding, secret, chat=turn
        )
        launch.approval_mode = turn.approval_mode
        await asyncio.to_thread(spec.development(), launch)
        ctx.authorize()
        checkpoint = launch.checkpoint
        if checkpoint:
            await checkpoint.prepare(ctx, turn, directory["path"])
        elif not launch.channel and turn.native and turn.native.source:
            raise CannotResume
        if launch.endpoint:
            await stack.enter_async_context(launch.endpoint(launch, ctx))
        from session_messaging.bridge import bridge as session_bridge

        assert isinstance(launch.host, host.Personal)
        servers = []
        trace = None
        if not turn.private and not getattr(ticket, "side_chat", False):
            servers.append(
                await stack.enter_async_context(
                    session_bridge(launch.host.platform, root, ticket)
                )
            )
        if execution:
            from .background import bridge

            trace = trace_for(execution)
            trace.configure(
                harness=spec.display_name,
                cwd=directory["path"],
                adapter=launch.trace_adapter,
            )
            if not getattr(ticket, "side_chat", False):
                servers.append(
                    await stack.enter_async_context(
                        bridge(
                            ticket.jobs.development,
                            trace,
                            execution.id,
                            directory,
                            root,
                            ctx.authorize,
                        )
                    )
                )
        if turn.token:
            attachment = launch.host.platform.attachments(
                turn.broker, turn.token, ctx.authorize
            )
            servers.append(await stack.enter_async_context(attachment))
        prompt = turn.prompt
        if not turn.private:
            require(workspace and workspace.base, "PERMISSION_DENIED", 403)
            assert workspace
            workspace.native_inputs = True
            await workspace.stage_inputs()
            prompt += (
                f"\n\n【本轮工作环境】在当前工作目录完成任务。授权输入副本位于 {workspace.inputs}/<附件ID>/<文件名>。"
                f"需要交付时将成品复制到本轮专用目录 {workspace.out}/ 顶层，用 [下载](outputs/文件名) 引用。不要暴露临时路径。"
            )
        ctx.authorize()
        if launch.channel:
            client = launch.channel(
                launch,
                directory,
                ctx.authorize,
                trace,
                turn.delta,
                turn.usage,
                turn.replace,
            )
        else:
            client = PersonalConversation(launch, directory, ctx.authorize)
        await client.send(
            prompt, turn.effort, servers, images=turn.images, attempt=turn.native
        )
        ctx.authorize()
        turn.read_receipt()
        if checkpoint and not client.used_tools and not turn.private:
            await checkpoint.save(client, turn)
