"""Freeze only committed main-chat facts. No native session or approval is copied."""

import json

import context
import drafts
import records
from db import require
from question_queue.storage import joined


def step(body):
    code = body.get("exit_code")
    state = {
        "pending": "等待中",
        "in_progress": "执行中",
        "completed": "已完成",
        "failed": "失败",
        "cancelled": "已取消",
    }.get(body["state"], body["state"])
    return f"{body['label']} · {state}" + (f" ({code})" if code is not None else "")


def freeze(d, branch):
    path = records.PathView(d, branch)
    running = next(
        (r for r in records.active(d, branch) if not r["cancelled_by_user"]), None
    )
    tip = path.tip
    q = None
    if running:
        q = running["question_version_id"]
        tip = path.versions[q]["predecessor_version_id"]
    turns = path.originals(tip)
    count = path.path.index(tip) // 2 + 1 if tip else 0
    if running and q:
        turns.extend(path.prior_turns(q))
        question = joined(
            path.history_input(q), path.supplements.get(running["planned_id"], [])
        )
        turns.append(
            context.pair(
                question, "【回答中，以下是已输出部分】\n" + running["partial_text"]
            )
        )
        count += 1
    require(turns, "INVALID_ANCHOR", 422)
    version = running["planned_id"] if running else tip
    run_id = running["id"] if running else path.attempts[tip]["id"] if tip else None
    steps = d.rows(
        """SELECT i.body_json FROM timeline_items i JOIN timeline_executions e
        ON e.id=i.execution_id WHERE e.run_id=? AND i.kind='tool'
        ORDER BY i.position DESC LIMIT 24""",
        run_id,
    )
    if steps:
        turns[-1] += "\n【工具进度】\n" + "\n".join(
            step(json.loads(r["body_json"])) for r in reversed(steps)
        )
    _, materials = drafts.compute_materials(
        d, branch, run_id=running["id"] if running else None
    )
    return {
        "history": turns,
        "files": list(materials),
        "active": running["id"] if running else None,
        "tip": tip,
    }, {"number": count, "running": bool(running), "version": version}


def inputs(d, chat, snapshot):
    # Resolve the original authorization path, never later main-chat uploads.
    _, available = drafts.compute_materials(
        d,
        chat["branch_id"],
        run_id=snapshot["active"],
        version_id=None if snapshot["active"] else snapshot["tip"],
    )
    require(set(snapshot["files"]) <= available.keys(), "INVALID_ATTACHMENT_INPUT", 422)
    files = {key: available[key] for key in snapshot["files"]}
    for row in d.rows(
        """SELECT a.id attachment_id,a.blob_id,a.extension,a.name,a.media_type,
        a.preview_kind,b.size_bytes,b.sha256,b.state blob_state
        FROM side_files s JOIN attachments a ON s.attachment_id=a.id
        JOIN attachment_blobs b ON b.id=a.blob_id WHERE s.chat_id=? AND s.turn_id IS NOT NULL""",
        chat["id"],
    ):
        files[row["attachment_id"]] = row
    return files


def question(data):
    parts = [
        "【引用原文】\n" + "\n".join("> " + line for line in quote["text"].splitlines())
        for quote in data["quotes"]
    ]
    parts.append(data["question"])
    return context.format_quoted_question("\n\n".join(parts).strip())


async def prompt(jobs, provider, data, history, material):
    model = data["model"]
    budget = jobs.budget(model, provider)
    tail = "\n\n".join(
        filter(
            None,
            (
                history[-1],
                material,
                "【独立侧聊】以上是背景资料。只回答下方侧问，不接手主聊任务，不更改文件或外部状态。",
                question(data),
            ),
        )
    )
    tail = context.with_response_verbosity(tail, data["verbosity"])
    room = budget - len(tail.encode()) - 2
    prefix = "\n\n".join(history[:-1])
    if prefix and len(prefix.encode()) > room:
        prefix = await context.compress(
            history[:-1],
            room,
            jobs.summary_budget(model, provider),
            lambda text, limit: jobs.summarize(
                provider, text, model, data["effort"], limit
            ),
        )
    return context.fit("\n\n".join(filter(None, (prefix, tail))), budget)
