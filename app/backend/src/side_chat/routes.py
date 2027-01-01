"""Side chat operations. Only create can allocate an ID; a late save cannot reopen it."""

import asyncio
import json

from fastapi import Query
from pydantic import Field

import records
from context import pair
from contracts import Contract, ResponseVerbosity
from db import finish_io, require, uid
from development import bindings
from maintenance import preferences
from timeline.contracts import Id, Nat

from . import files, history
from .execution import SideRun


class Quote(Contract):
    text: str = Field(min_length=1)
    branch_id: str
    version: str


class Draft(Contract):
    question: str = ""
    quotes: list[Quote] = Field(default_factory=list)
    harness_id: str
    model: str
    effort: str | None = None
    verbosity: ResponseVerbosity = "default"


class Edit(Contract):
    revision: Nat
    draft: Draft


class Submit(Edit):
    operation: Id
    development_id: str | None = None
    files: list[Id] = Field(default_factory=list, max_length=10)


class Answer(Contract):
    answers: dict[str, str | list[str]]


def source(d, chat_id, *, snapshot=False):
    chat = d.one(
        "SELECT * FROM side_chats WHERE id=?"
        if snapshot
        else "SELECT id, branch_id, revision, draft, origin FROM side_chats WHERE id=?",
        chat_id,
    )
    branch = d.get("branches", chat["branch_id"])
    tree = records.require_tree(d, branch["tree_id"])
    return chat, branch, tree["project_id"]


def create(d, branch):
    require(
        d.value("SELECT 1 FROM messages WHERE branch_id=? LIMIT 1", branch),
        "INVALID_ANCHOR",
        422,
    )
    key = uid()
    d.insert("side_chats", id=key, branch_id=branch)
    return view(d, key)


def view(d, key, turn=None):
    chat, _, _ = source(d, key)
    uploads = d.rows(
        "SELECT id,turn_id,name FROM side_files WHERE chat_id=? AND attachment_id IS NOT NULL ORDER BY rowid",
        key,
    )
    turns = []
    rows = (
        d.rows("SELECT * FROM side_turns WHERE chat_id=? AND id=?", key, turn)
        if turn
        else d.rows("SELECT * FROM side_turns WHERE chat_id=? ORDER BY rowid", key)
    )
    for row in rows:
        turns.append(
            {
                "id": row["id"],
                "operation": row["operation"],
                "input": json.loads(row["input"]),
                "answer": row["answer"],
                "status": row["status"],
                "error": row["error"],
                "steps": json.loads(row["steps"]),
            }
        )
    return {
        "id": key,
        "branch_id": chat["branch_id"],
        "revision": chat["revision"],
        "origin": json.loads(chat["origin"] or "null"),
        "draft": json.loads(chat["draft"]),
        "turns": turns,
        "files": uploads,
    }


def edit(d, key, body):
    chat, _, _ = source(d, key)
    require(chat["revision"] == body.revision, "DRAFT_CONFLICT")
    d.update(
        "side_chats",
        key,
        revision=body.revision + 1,
        draft=body.draft.model_dump_json(),
    )
    return {"revision": body.revision + 1}


async def send(jobs, key, body):
    jobs.check_actor()
    run = None
    work: tuple = ()

    def admit(d):
        nonlocal run, work
        chat, node, project = source(d, key, snapshot=True)
        old = d.rows(
            "SELECT id,input FROM side_turns WHERE chat_id=? AND operation=?",
            key,
            body.operation,
        )
        data = body.draft.model_dump()
        if old:
            require(json.loads(old[0]["input"]) == data, "KEY_CONFLICT")
            refs = [
                row[0]
                for row in d.execute(
                    "SELECT id FROM side_files WHERE turn_id=? ORDER BY rowid",
                    old[0]["id"],
                )
            ]
            require(sorted(refs) == sorted(body.files), "KEY_CONFLICT")
            return view(d, key, old[0]["id"])
        require(chat["revision"] == body.revision, "DRAFT_CONFLICT")
        require(
            key not in jobs.side_runs
            and not d.value(
                "SELECT 1 FROM side_turns WHERE chat_id=? AND status='running'", key
            ),
            "BRANCH_BUSY",
        )
        require(
            body.draft.question.strip() or body.draft.quotes, "VALIDATION_ERROR", 422
        )
        branch = chat["branch_id"]
        directory = bindings.snapshot(d, node, body.model_dump(), "questions", branch)
        h, model = data["harness_id"], data["model"]
        provider = jobs.resolve(h, development=bool(directory))
        prefs = preferences(d)
        jobs.check_visible(provider, prefs, model)
        provider.validate(model, data["effort"])
        search = bool(prefs["search_enabled"] and provider.supports_search(model))
        auth = jobs.authority
        grant = auth.grant(jobs, d)
        require(grant.role == "admin", "PERMISSION_DENIED", 403)
        target = auth.target(
            jobs,
            h,
            model,
            "answer",
            search=search,
            development=json.dumps(directory) if directory else None,
        )
        if chat["snapshot"] is None:
            snapshot, origin = history.freeze(d, branch)
            d.update(
                "side_chats",
                key,
                snapshot=json.dumps(snapshot, ensure_ascii=False),
                origin=json.dumps(origin),
            )
        else:
            snapshot = json.loads(chat["snapshot"])
        turns = snapshot["history"]
        for row in d.rows(
            "SELECT input,answer FROM side_turns WHERE chat_id=? AND status='completed' ORDER BY rowid",
            key,
        ):
            turns.append(
                pair(history.question(json.loads(row["input"])), row["answer"])
            )
        turn = uid()
        d.insert(
            "side_turns",
            id=turn,
            chat_id=key,
            input=body.draft.model_dump_json(),
            operation=body.operation,
            status="running",
        )
        for file in body.files:
            require(
                d.execute(
                    """UPDATE side_files SET turn_id=? WHERE id=? AND chat_id=?
                AND turn_id IS NULL AND attachment_id IS NOT NULL""",
                    turn,
                    file,
                    key,
                ).rowcount
                == 1,
                "INVALID_ATTACHMENT_INPUT",
                422,
            )
        materials = history.inputs(d, chat, snapshot)
        cleared = body.draft.model_copy(update={"question": "", "quotes": []})
        d.update(
            "side_chats",
            key,
            draft=cleared.model_dump_json(),
            revision=body.revision + 1,
        )
        work = (provider, data, turns, materials, directory)
        run = SideRun(jobs, grant, target, chat, turn, project)
        return view(d, key, turn)

    async with jobs.gate, jobs.db.lock:
        require(not jobs.stopping, "BRANCH_BUSY")
        commit = asyncio.create_task(jobs.db.transact(admit))
        disconnected = False
        try:
            while not commit.done():
                try:
                    await asyncio.shield(commit)
                except asyncio.CancelledError:
                    disconnected = True
            result = commit.result()
        except BaseException:
            if run:
                run.ticket.close()
            raise
        if run:
            run.start(*work)
        if disconnected:
            raise asyncio.CancelledError
        return result


def register(router, jobs):
    db = jobs.db
    files.register(router, jobs)

    @router.post("/branches/{id}/side-chats", status_code=201)
    async def open_side_chat(id: str):
        return await db.call(create, id)

    @router.get("/side-chats/{id}")
    async def get_side_chat(id: str):
        return await db.read(view, id)

    @router.patch("/side-chats/{id}")
    async def save_side_chat(id: str, body: Edit):
        return await db.call(edit, id, body)

    @router.post("/side-chats/{id}/turns", status_code=202)
    async def send_side_question(id: str, body: Submit):
        return await send(jobs, id, body)

    @router.get("/side-chats/{id}/turns/{turn}")
    async def side_progress(
        id: str, turn: str, after: str = "", offset: int = Query(0, ge=0)
    ):
        await db.read(source, id)
        live = jobs.side_runs.get(id)
        if live and live.ticket.run == turn:
            result = await live.progress(after, offset)
            if result is not None:
                return result
        final = await db.read(view, id, turn)
        require(final["turns"], "NOT_FOUND", 404)
        return {"done": True, "turn": final["turns"][0]}

    @router.post("/side-chats/{id}/turns/{turn}/stop", status_code=204)
    async def stop_side_answer(id: str, turn: str):
        await db.read(source, id)
        live = jobs.side_runs.get(id)
        if live and live.ticket.run == turn:
            live.stop()

    @router.post("/side-chats/{id}/turns/{turn}/answers/{key}", status_code=204)
    async def side_reply(id: str, turn: str, key: str, body: Answer):
        await db.read(source, id)
        live = jobs.side_runs.get(id)
        require(
            live and live.ticket.run == turn and key in live.trace.questions,
            "REQUEST_RESOLVED",
        )
        live.trace.reply(key, live.trace.validate_answers(key, body.answers))

    @router.delete("/side-chats/{id}", status_code=204)
    async def close_side_chat(id: str):
        def remove(d):
            pending = d.rows(
                "SELECT id FROM side_files WHERE chat_id=? AND attachment_id IS NULL",
                id,
            )
            d.execute("DELETE FROM side_chats WHERE id=?", id)
            records.cleanup_orphans(d)
            return pending

        async def close():
            async with jobs.gate, db.lock:
                pending = await db.transact(remove)
                if live := jobs.side_runs.get(id):
                    live.stop()
                for item in pending:
                    jobs.store.cancel_upload(item["id"])
            await jobs.store.gc_pending_blobs(db)

        await finish_io(asyncio.create_task(close()))
