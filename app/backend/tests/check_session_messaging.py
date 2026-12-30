"""Opt-in subscription check. Real Curio admission, MCP, delivery and Codex CLI, no ACP."""

import asyncio
import json
import os
import secrets
import tempfile
import time

import pytest
from test_api import COMBO, Browser

from development import host
from session_messaging.bridge import bridge
from workspaces.tasks import current_ticket


@pytest.mark.skipif(
    os.getenv("CURIO_LIVE_MESSAGES") != "1", reason="two subscription calls"
)
def test_luna_exchange(tmp_path):
    with Browser(tmp_path) as ui:
        ui.confirm()
        a, b = ui.root(), ui.root()
        sample = secrets.token_hex(4)
        calls = []

        async def generate(sid, model, effort, prompt, delta, usage, approve, **kwargs):
            ticket = current_ticket.get()
            branch = ticket.jobs.runs[ticket.run]["branch_id"]
            # A later reply may start a new turn after the first CLI process exits.
            if branch == a and calls:
                delta("done")
                return
            assert branch not in calls
            calls.append(branch)
            with tempfile.TemporaryDirectory() as root:
                async with bridge(host.backend(), root, ticket) as server:
                    config = {
                        "model_reasoning_effort": "low",
                        "mcp_servers.curio.command": server["command"],
                        "mcp_servers.curio.args": server["args"],
                        "mcp_servers.curio.enabled_tools": [
                            "send_message",
                            "list_references",
                        ],
                        "mcp_servers.curio.tools.send_message.approval_mode": "approve",
                        "mcp_servers.curio.tools.list_references.approval_mode": "approve",
                    }
                    config.update(
                        {
                            "mcp_servers.curio.env." + p["name"]: p["value"]
                            for p in server["env"]
                        }
                    )
                    cmd = [
                        "codex",
                        "exec",
                        "--ephemeral",
                        "--ignore-user-config",
                        "--skip-git-repo-check",
                        "--sandbox",
                        "read-only",
                        "-m",
                        model,
                    ]
                    for k, v in config.items():
                        cmd.extend(["-c", k + "=" + json.dumps(v)])
                    instruction = "仅在这两个合成测试会话间用 Curio 发一条消息，不访问文件、命令或网络，不重试。"
                    if branch == b:
                        instruction += "把来信中 ping- 前缀改为 pong-，保留随机后缀，只把改后的字符串回复来源。"
                    client = await asyncio.create_subprocess_exec(
                        *cmd,
                        instruction + "\n" + prompt,
                        cwd=root,
                        stdin=asyncio.subprocess.DEVNULL,
                        stdout=asyncio.subprocess.DEVNULL,
                        stderr=asyncio.subprocess.DEVNULL,
                    )
                    try:
                        assert await asyncio.wait_for(client.wait(), 100) == 0
                    finally:
                        if client.returncode is None:
                            client.kill()
                            await client.wait()
                    delta("done")

        ui.agent.generate = generate
        ui.post(
            f"branches/{a}/questions",
            dict(
                **COMBO,
                harness_id="fake",
                references=[b],
                question="向附带会话发送以下原文，不带其他文字：ping-" + sample,
                tip_version_id=None,
            ),
        )
        deadline = time.monotonic() + 210
        while time.monotonic() < deadline:
            time.sleep(0.4)
            turns = [ui.branch(x)["turns"] for x in (a, b)]
            if len(calls) == 2 and all(
                t and t[0]["answer_versions"][0]["status"] == "completed" for t in turns
            ):
                break
            assert not any(
                t and t[0]["answer_versions"][0]["status"] == "failed" for t in turns
            )
        assert calls == [a, b]
        for turn, prefix in zip(turns, ("ping-", "pong-"), strict=True):
            assert [
                s["content"] for s in turn[0]["answer_versions"][0]["sent_messages"]
            ] == [prefix + sample]
