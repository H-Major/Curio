import asyncio
from datetime import UTC, datetime, timedelta

import commands as cmd
import titles
from context import compress
from db import Fault, now, require, uid
from records import error, remove, subtree, visible
from sessions import Sessions, bind


class Scheduler:
    """Serialize admission and maintenance with gate, DB transitions with db.lock.

    Provider calls run outside transactions. The live row owns unflushed text and seq
    until the terminal transaction commits and hands reads back to SQLite.
    """

    def __init__(self, db, provider):
        self.db = db
        self.provider = provider
        self.cfg = db.cfg
        self.sessions = Sessions(provider, self.emit)
        self.limit = asyncio.Semaphore(self.cfg.concurrency)
        self.runs = {}
        self.jobs = {}
        self.title_tasks = {}
        self.title_slot = asyncio.Semaphore(1)
        self.preparing = {}
        self.pending = {}
        self.listeners = {}
        self.stopping = False
        self.gate = asyncio.Lock()

    def emit(self, event):
        for q, ids in self.listeners.items():
            if "branch_id" not in event or event["branch_id"] in ids:
                if q.full():
                    while not q.empty():
                        q.get_nowait()
                    q.put_nowait(None)
                else:
                    q.put_nowait(event)

    def changed(self, t, rev):
        self.emit({"type": "tree.changed", "tree_id": t, "revision": rev})

    def snapshot(self, row):
        i = row["id"]
        r = self.runs.get(i, row)
        return {
            "run_id": i,
            "branch_id": r["branch_id"],
            "message_id": r["question_message_id"],
            "answer_version_id": r["planned_id"],
            "seq": r["seq"],
            "status": r["status"],
            "visible_status": visible(r),
            "text": r["partial_text"],
            "completed_version_id": r["answer_version_id"]
            if visible(r) == "completed"
            else None,
            "pending_approval": self.pending[i][0] if i in self.pending else None,
            "error": error(r["error_code"]),
            "model": r["model"],
            "effort": r["effort"],
            "updated_at": r["updated_at"],
        }

    def status(self, r):
        s = self.snapshot(r)
        self.emit(
            dict(
                type="run.status",
                **{
                    k: s[k]
                    for k in (
                        "branch_id",
                        "run_id",
                        "seq",
                        "status",
                        "visible_status",
                        "completed_version_id",
                        "error",
                    )
                },
            )
        )

    def tick(self, r):
        r.update(seq=r["seq"] + 1, updated_at=now())
        return {"run_id": r["id"], "branch_id": r["branch_id"], "seq": r["seq"]}

    def delta(self, r, text):
        if not text or r["status"] != "running" or r["id"] not in self.runs:
            return
        r["partial_text"] += text
        self.emit(dict(type="run.delta", delta=text, **self.tick(r)))

    async def approve(self, r):
        i, b = r["id"], r["branch_id"]
        if (
            not r["search_enabled"]
            or i in self.pending
            or r["status"] != "running"
            or not any(b in ids for ids in self.listeners.values())
        ):
            return False
        timeout = self.cfg.approval_timeout
        expires = datetime.now(UTC) + timedelta(seconds=timeout)
        info = {
            "approval_id": uid(),
            "run_id": i,
            "branch_id": b,
            "capability": "search",
            "expires_at": expires.isoformat(),
        }
        future = asyncio.get_running_loop().create_future()
        self.pending[i] = (info, future)
        self.tick(r)
        self.emit(dict(type="approval.requested", seq=r["seq"], **info))
        try:
            return await asyncio.wait_for(future, timeout)
        except TimeoutError:
            return False
        finally:
            self.pending.pop(i, None)
            if i in self.runs and r["status"] == "running":
                self.tick(r)
                self.status(r)

    def disconnect(self):
        for info, future in self.pending.values():
            if not future.done() and not any(
                info["branch_id"] in ids for ids in self.listeners.values()
            ):
                future.set_result(False)

    def reply(self, i, decision):
        for info, future in self.pending.values():
            if (
                info["approval_id"] == i
                and not future.done()
                and now() < info["expires_at"]
            ):
                future.set_result(decision == "allow_once")
                return {"approval_id": i, "decision": decision, "resolved_at": now()}
        raise Fault("PERMISSION_DENIED", 403)

    def budget(self, m):
        return min(self.cfg.budget, int(self.provider.windows.get(m, 258400) * 0.8))

    async def submit(self, op, i, data, key):
        async with self.gate, self.db.lock:
            require(not self.stopping, "BRANCH_BUSY")
            result, work = await self.db.transact(
                cmd.admit,
                self.provider,
                self.budget(data.get("model")),
                op,
                i,
                data,
                key,
            )
            if work:
                if op == "children":
                    req = result["request_id"]
                    self.preparing[req] = (
                        work[0],
                        asyncio.create_task(self.prepare(req, *work)),
                    )
                else:
                    self.queue(work)
            return result

    async def prepare(self, req, b, data, combo, history, room):
        sid = None
        try:
            async with self.limit, asyncio.timeout(180):
                try:
                    summary = await compress(
                        history,
                        room,
                        self.budget(combo[0]),
                        lambda x: self.provider.summarize(x, *combo[:2]),
                    )
                except Exception as exc:
                    if isinstance(exc, Fault) and exc.code == "INPUT_TOO_LONG":
                        raise
                    raise Fault("SUMMARY_FAILED", 503) from None
                sid = await self.provider.open(combo[2])
                async with self.db.lock:
                    r, t, revision = await self.db.transact(
                        cmd.commit_child, req, b, data, combo, summary, sid
                    )
                    self.sessions.attach(r["branch_id"], sid, 1)
                    sid = None
                    self.queue(r)
                    self.changed(t, revision)
        except Exception as exc:  # noqa: BLE001 - contain provider errors at the job boundary
            code = exc.code if isinstance(exc, Fault) else "CODEX_UNREACHABLE"
            await self.db.call(
                lambda d: d.update("requests", req, state="failed", error_code=code)
            )
        finally:
            self.preparing.pop(req, None)
            if sid:
                await self.provider.release(sid)

    def queue(self, r):
        i = r["id"]
        self.runs[i] = r
        self.jobs[i] = asyncio.create_task(self.execute(r))
        job = r.pop("title_job", None)
        if job:
            b = r["branch_id"]
            task = asyncio.create_task(self.name_branch(*job))
            self.title_tasks[b] = task
            task.add_done_callback(lambda _: self.title_tasks.pop(b, None))

    async def name_branch(self, row, model, effort):
        try:
            async with self.title_slot:
                title = await titles.generate(self.provider, row, model, effort)
            # Let in-flight child creation commit with its original tree revision.
            while self.preparing:
                await asyncio.gather(
                    *(asyncio.shield(job) for _, job in self.preparing.values()),
                    return_exceptions=True,
                )
            revision = await self.db.call(titles.apply, row, title)
            if revision:
                self.changed(row["tree_id"], revision)
        except Exception:  # noqa: BLE001 - isolate optional provider failures
            # Optional labels must never fail the question or expose prompt text.
            return

    async def flush(self):
        while True:
            await asyncio.sleep(self.cfg.flush_interval)

            def save(d):
                for r in self.runs.values():
                    if r["status"] == "running":
                        d.execute(
                            "update runs set seq=?,partial_text=?,updated_at=? where id=? and seq<?",
                            r["seq"],
                            r["partial_text"],
                            r["updated_at"],
                            r["id"],
                            r["seq"],
                        )

            if self.runs:
                await self.db.call(save)

    async def prompt(self, r, force=False):
        b = r["branch_id"]
        budget = self.budget(r["model"])
        sid, text, tip = await self.db.read(
            cmd.plan, r, self.sessions.live.get(b), budget, force
        )
        if not sid or not self.provider.valid(sid):
            if sid:
                _, text, tip = await self.db.read(cmd.plan, r, None, budget, True)
            await self.sessions.drop(b)
            sid = await self.provider.open(r["search_enabled"])
            try:
                gen = await self.db.call(bind, b, sid, tip, r["search_enabled"])
            except BaseException:
                await self.provider.release(sid)
                raise
            self.sessions.attach(b, sid, gen)
        try:
            await self.provider.generate(
                sid,
                r["model"],
                r["effort"],
                text,
                lambda x: self.delta(r, x),
                lambda u, s: self.sessions.update_context(b, sid, u, s),
                lambda: self.approve(r),
            )
        except Fault as exc:
            if (
                force
                or exc.code not in ("CONTEXT_FULL", "SESSION_LOST")
                or r["partial_text"]
            ):
                raise
            await self.prompt(r, True)

    async def execute(self, r):
        i, b = r["id"], r["branch_id"]
        status = "completed"
        try:
            async with self.limit:
                async with self.db.lock:
                    if i not in self.runs:
                        return
                    r["status"] = "running"
                    self.tick(r)
                    await self.db.transact(
                        lambda d: d.update("runs", i, status="running", seq=r["seq"])
                    )
                    self.status(r)
                async with asyncio.timeout(600):
                    await self.prompt(r)
        except asyncio.CancelledError:
            status = "cancelled"
        except Exception as exc:  # noqa: BLE001 - contain provider errors at the job boundary
            status = "failed"
            r["error_code"] = (
                exc.code if isinstance(exc, Fault) else "CODEX_UNREACHABLE"
            )
            if r["error_code"] == "INTERRUPTED":
                status = "interrupted"
        r["finishing"] = True
        async with self.db.lock:
            if i not in self.runs or self.stopping:
                return
            if r["cancelled_by_user"]:
                status = "cancelled"
            final = dict(r, status=status)
            final["remaining_percent"] = self.sessions.context.get(b, {}).get(
                "remaining_percent"
            )
            self.tick(final)
            await self.db.transact(cmd.finish, final)
            self.jobs.pop(i, None)
            self.runs.pop(i, None)
            self.status(final)
            if status != "completed":
                sid = self.sessions.live.pop(b, None)
                if b in self.sessions.context:
                    ctx = self.sessions.context[b]
                    ctx.update(seq=ctx["seq"] + 1, remaining_percent=None)
                    self.sessions.push(b)
            else:
                sid = None
        if sid:
            await self.provider.release(sid)

    async def cancel(self, i, seq):
        async with self.db.lock:
            r = self.runs.get(i)
            if not r:
                r, changed = await self.db.transact(cmd.late_cancel, i, seq)
                if changed:
                    self.status(r)
                    sid = self.sessions.live.pop(r["branch_id"], None)
                    if ctx := self.sessions.context.get(r["branch_id"]):
                        ctx.update(seq=ctx["seq"] + 1, remaining_percent=None)
                        self.sessions.push(r["branch_id"])
                else:
                    sid = None
            else:
                if r["cancelled_by_user"]:
                    return self.snapshot(r)
                queued = r["status"] == "queued"
                r.update(
                    cancelled_by_user=1, status="cancelled" if queued else "cancelling"
                )
                self.tick(r)
                await self.db.transact(
                    lambda d: d.update(
                        "runs",
                        i,
                        cancelled_by_user=1,
                        seq=r["seq"],
                        status=r["status"],
                        partial_text=r["partial_text"],
                        updated_at=r["updated_at"],
                    )
                )
                if i in self.pending:
                    _, future = self.pending.pop(i)
                    if not future.done():
                        future.set_result(False)
                if not r.get("finishing"):
                    self.jobs[i].cancel()
                if queued:
                    self.runs.pop(i)
                    self.jobs.pop(i)
                self.status(r)
                sid = None
            result = self.snapshot(r)
        if sid:
            await self.provider.release(sid)
        return result

    async def delete(self, table, i, rev):
        async with self.gate:
            async with self.db.lock:
                ids = await self.db.transact(subtree, table, i, rev, write=False)
                tasks = []
                for req, (b, task) in list(self.preparing.items()):
                    if b in ids:
                        tasks.append(task)
                        del self.preparing[req]
                for rid, r in list(self.runs.items()):
                    if r["branch_id"] in ids:
                        tasks.append(self.jobs.pop(rid))
                        del self.runs[rid]
                tasks.extend(self.title_tasks[b] for b in ids if b in self.title_tasks)
                for task in tasks:
                    task.cancel()
                t, revision, _ = await self.db.transact(remove, table, i, rev)
            await asyncio.gather(*tasks, return_exceptions=True)
            for b in ids:
                await self.sessions.drop(b)
                self.sessions.context.pop(b, None)
            self.changed(t, revision)

    async def stop(self):
        async with self.db.lock:
            self.stopping = True
            tasks = [*self.jobs.values(), *(job for _, job in self.preparing.values())]
            tasks.extend(self.title_tasks.values())
            for task in tasks:
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.jobs.clear()
        self.runs.clear()
        self.preparing.clear()
        await self.provider.close()
        self.sessions = Sessions(self.provider, self.emit)
