"""Opt-in ACP integration: actual native models, disposable Curio projects and accounts."""

import asyncio
import json
import os
import secrets
import shutil
import sqlite3
import time
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest
from leased_client import accounts
from test_development import create

from account_programs import selection
from account_programs.models import Selection
from db import Fault, uid
from harness_plugins.registry import BUILTINS
from session_messaging import bridge

pytestmark = pytest.mark.skipif(
    not (os.getenv("CURIO_MATRIX_INSTANCE") and os.getenv("CURIO_MATRIX_MODELS")),
    reason="requires native logins and paid inference",
)


async def install(admin, harnesses):
    """Copy installed programs and their selection receipts only. No chats or login data."""
    path = Path(os.environ["CURIO_MATRIX_INSTANCE"]).resolve()
    programs = admin.app.state.gateway.programs
    assert path != programs.instance and set(harnesses) <= set(BUILTINS.ids)
    with closing(
        sqlite3.connect((path / "system.sqlite3").as_uri() + "?mode=ro", uri=True)
    ) as db:
        states = dict(
            db.execute(
                "SELECT harness_id,program_state FROM harness_policy WHERE enabled=1"
            )
        )
    for folder in [*harnesses, "runtimes"]:
        src = path / "programs" / folder
        if src.is_dir():
            await asyncio.to_thread(
                shutil.copytree,
                src,
                programs.base / folder,
                dirs_exist_ok=True,
                symlinks=True,
            )
    for h in harnesses:
        state = Selection.model_validate_json(states[h])
        program = await selection.resolve(
            programs.base / h, programs.instance, programs.catalog[h], h, state
        )
        assert program
        programs.current[h] = replace(program, permits=programs.acceptance.allows)
        programs.selection[h] = state
        print("program", h, program.version, program.acp_version, flush=True)


async def branch(admin, project, name, h, model):
    data = await admin.request(
        "POST",
        "/trees",
        {"project_id": project["id"], "title": name, "harness_id": h},
        headers={
            "idempotency-key": uid(),
            "x-catalog-revision": str(
                (await admin.get("/projects"))["catalog_revision"]
            ),
        },
        status=201,
    )
    branch_id = data["root_branch"]["id"]
    await admin.request(
        "PATCH",
        f"/branches/{branch_id}/preferences",
        {
            "development_id": project["development"]["id"],
            "preference_revision": 1,
            "harness_id": h,
            "model": "@native/" + model,
            "effort": None,
        },
    )
    return branch_id


async def test_native_matrix(tmp_path, monkeypatch):
    models = json.loads(os.environ["CURIO_MATRIX_MODELS"])
    origins = os.getenv("CURIO_MATRIX_FROM", ",".join(models)).split(",")
    destinations = os.getenv("CURIO_MATRIX_TO", ",".join(models)).split(",")
    assert set(origins + destinations) <= models.keys() and models
    assert len(set(origins)) == len(origins) and len(set(destinations)) == len(
        destinations
    )
    assert all(isinstance(model, str) and model.strip() for model in models.values())
    assert not os.getenv("CURIO_DEVELOPMENT_USER")
    seen = {}
    invoke = bridge.invoke
    names = {}
    sources = {}
    started = time.monotonic()

    def log(*parts):
        print(round(time.monotonic() - started, 1), *parts, flush=True)

    async def observe(ticket, name, args):
        actor = ticket.jobs.runs[ticket.run]["branch_id"]
        # Bound live calls even if the model ignores the no-reply instruction.
        if name == "send_message" and (
            actor not in sources.values()
            or seen.get(actor, []).count(name) >= len(destinations)
        ):
            raise Fault("TEST_SEND_LIMIT")
        result = await invoke(ticket, name, args)
        seen.setdefault(actor, []).append(name)
        log("MCP", names.get(actor), name)
        return result

    monkeypatch.setattr(bridge, "invoke", observe)
    async with accounts(tmp_path) as (admin,):
        await install(admin, sorted(set(origins + destinations)))
        directory = tmp_path / "empty"
        directory.mkdir()
        project = (await create(admin, directory))["project"]
        targets = {}
        expected = {}
        for h in origins:
            sources[h] = await branch(admin, project, "source-" + h, h, models[h])
            names[sources[h]] = h
            for dest in destinations:
                label = "target-" + dest + "-" + secrets.token_hex(3)
                b = await branch(admin, project, label, dest, models[dest])
                names[b] = h + "->" + dest
                targets[h, dest] = b
                expected[b] = (label, secrets.token_hex(4))
        log("ready")
        for h, source in sources.items():
            ids = [targets[h, d] for d in destinations]
            prompt = (
                "Curio 内部合成测试。只调用 curio-sessions 的 list_references 一次，按返回的会话名匹配 reference。"
                "然后用该服务的 send_message 向以下每个目标各发送一次，不转交其他引用。"
                "正文为对应的完整字符串，不添加引号、前缀或解释。禁止命令、文件和外部网络，禁止重试。"
                "结束后本地只答 DONE。目标与正文如下。\n"
                + "\n".join(
                    f"{expected[b][0]}：Curio 测试。请勿回信或使用工具，只在本地回答 ACK-{expected[b][1]}"
                    for b in ids
                )
            )
            await admin.request(
                "POST",
                f"/branches/{source}/questions",
                {
                    "question": prompt,
                    "development_id": project["development"]["id"],
                    "model": "@native/" + models[h],
                    "tip_version_id": None,
                    "harness_id": h,
                    "references": ids,
                },
                headers={"idempotency-key": uid()},
                status=202,
            )

        def snapshot(d):
            return (
                d.rows(
                    "SELECT branch_id,status,error_code,partial_text,model FROM runs"
                ),
                d.rows(
                    "SELECT branch_id,peer,state,envelope FROM session_mail WHERE state!='shared'"
                ),
            )

        previous = {}
        deadline = time.monotonic() + 240
        while True:
            if time.monotonic() >= deadline:
                pytest.fail("ACP runs did not settle within 240 seconds")
            rows, mail = await admin.jobs.db.read(snapshot)
            for row in rows:
                b = row["branch_id"]
                if previous.get(b) != row["status"]:
                    previous[b] = row["status"]
                    log(
                        names[b],
                        row["status"],
                        row["error_code"],
                        "ack"
                        if b in expected
                        and "ACK-" + expected[b][1] in row["partial_text"]
                        else "",
                    )

            if (
                len(rows) >= len(sources)
                and not any(
                    r["status"] in ("running", "queued", "cancelling") for r in rows
                )
                and not any(m["state"] in ("inbox", "steering") for m in mail)
            ):
                break
            await asyncio.sleep(0.5)
        results = {}
        for (h, d), b in targets.items():
            body = "Curio 测试。请勿回信或使用工具，只在本地回答 ACK-" + expected[b][1]
            incoming = [
                m
                for m in mail
                if m["branch_id"] == b
                and m["peer"] == sources[h]
                and m["state"] == "started"
            ]
            sender = [
                m
                for m in mail
                if m["branch_id"] == sources[h]
                and m["peer"] == b
                and m["state"] == "sent"
            ]
            exact = len(incoming) == len(sender) == 1 and all(
                json.loads(m["envelope"])["content"] == body for m in incoming + sender
            )
            receipt = [
                r
                for r in rows
                if r["branch_id"] == b
                and r["model"] == "@native/" + models[d]
                and r["status"] == "completed"
                and r["partial_text"].strip() == "ACK-" + expected[b][1]
            ]
            results[h, d] = bool(exact and len(receipt) == 1)
            log("RESULT", h, d, "exact", exact, "ack", len(receipt))
        assert all(results.values())
        assert len(mail) == 2 * len(expected) and len(rows) == len(names)
        assert all(r["status"] == "completed" for r in rows)
        for b in sources.values():
            assert seen.get(b) == ["list_references"] + ["send_message"] * len(
                destinations
            )
