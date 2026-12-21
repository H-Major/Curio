import asyncio
import base64
import logging
from collections import OrderedDict
from collections.abc import Callable
from contextvars import Context
from datetime import UTC, datetime, timedelta

import commands as cmd
import drafts
import titles
from attachments import BlobStore, ToolEnv
from context import BranchHistory, compress
from db import (
    Fault,
    current_principal,
    execution_context,
    now,
    require,
    task_check,
    uid,
)
from harness_plugins.registry import BUILTINS
from maintenance import preferences
from model_settings import opencode_visible, summary_effort
from reader_broker import AuthorizedBlob, ReaderBroker
from records import batch_question_files, error, remove, subtree, visible
from sessions import Sessions, bind
from workspaces.tasks import STORAGE_FAILURE, TaskAuthority, current_ticket

logger = logging.getLogger(__name__)


class Scheduler:
    """Serialize admission and maintenance with gate, DB transitions with db.lock.

    Provider calls run outside transactions. The live row owns unflushed text and seq
    until the terminal transaction commits and hands reads back to SQLite.
    """

    def __init__(
        self, db, provider=None, *, adapters=(), store=None, broker=None, tool_env=None
    ):
        self.db = db
        self.on_revoke: Callable | None = None
        # Only the retired single-user service supplies a positional provider.
        if provider is not None:
            self.provider = provider
            adapters = (provider, *adapters)
        self.cfg = db.cfg
        self.tool_env = tool_env or ToolEnv.detect(self.cfg)
        self.store = store or BlobStore(self.cfg)
        self.broker = broker or ReaderBroker(
            self.store, self.tool_env, timeout=self.cfg.reader_timeout
        )
        self.providers = {p.harness_id: p for p in adapters}
        if len(self.providers) != len(adapters):
            raise ValueError("Duplicate harness id")
        self.pools = {
            h: Sessions(p, self.emit, allowed=self.callback_allowed)
            for h, p in self.providers.items()
        }
        if provider is not None:
            self.sessions = self.pools[provider.harness_id]
        self.limits = {
            h: asyncio.Semaphore(
                self.cfg.harness_concurrency.get(h, self.cfg.concurrency)
            )
            for h, p in self.providers.items()
        }
        self.progress = {}
        self.prepare_owners = {}
        self.prepare_models = {}
        self.title_configs = {}
        self.runs = {}
        self.jobs = {}
        self.title_tasks = {}
        self.title_slots = {h: asyncio.Semaphore(1) for h in self.providers}
        self.preparing = {}
        self.pending = {}
        self.listeners = {}
        self.deliver: Callable[[dict], None] | None = None
        self.authority: TaskAuthority | None = None
        self.owner_id = getattr(db, "owner_id", None)
        self.tickets = {}
        self.approval_history = OrderedDict()
        self.retiring = set()
        self.stopping = False
        self.gate = asyncio.Lock()

    def callback_allowed(self):
        if not self.owner_id:
            return True
        ticket = current_ticket.get()
        return bool(ticket and ticket.jobs is self and ticket.valid())

    def emit(self, event):
        if self.owner_id:
            if (ticket := current_ticket.get()) and (
                ticket.jobs is not self or not ticket.valid()
            ):
                return
            if self.deliver:
                self.deliver(event)
            return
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

    def snapshot(self, row, d=None):
        i = row["id"]
        r = self.runs.get(i, row)
        # An HTTP read must not expose text still awaiting its first
        # checkpoint. Preserve the matching sequence for delta replay.
        if d is not None and self.owner_id and r["partial_text"] != row["partial_text"]:
            r = dict(
                r,
                partial_text=row["partial_text"],
                seq=row["seq"],
                updated_at=row["updated_at"],
            )
        qfiles = r.get("question_files")
        if qfiles is None:
            qv = r["question_version_id"]
            if d is not None:
                qfiles = batch_question_files(d, [qv])[qv]
            else:
                qfiles = {
                    "question_version_id": qv,
                    "attachments": [],
                    "focus_attachment_ids": [],
                }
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
            "harness_id": r.get("harness_id"),
            "compression": r.get("compression"),
            "tool_activity": r.get("tool_activity")
            if r["status"] == "running"
            else None,
            "model": r["model"],
            "effort": r["effort"],
            "question_files": qfiles,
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
                        "compression",
                        "tool_activity",
                    )
                },
            )
        )

    def tick(self, r):
        r.update(seq=r["seq"] + 1, updated_at=now())
        return {"run_id": r["id"], "branch_id": r["branch_id"], "seq": r["seq"]}

    def charge(self, r, text, *, replace=False):
        if not self.owner_id:
            return
        i = r["id"]
        require(not r.get("output_exhausted"), "STORAGE_LIMIT", 507)
        try:
            self.tickets[i].output.consume(text, replace=replace)
        except Fault:
            r["output_exhausted"] = True
            self.broker.revoke_run(i)
            if self.jobs[i] is not asyncio.current_task():
                self.jobs[i].cancel()
            raise

    def delta(self, r, text):
        if (
            not text
            or r["status"] != "running"
            or r.get("finishing")
            or self.runs.get(r["id"]) is not r
            or not self.live(r["id"])
        ):
            return
        self.charge(r, text)
        r["partial_text"] += text
        self.emit(dict(type="run.delta", delta=text, **self.tick(r)))

    def replace_text(self, r, text):
        if (
            r["status"] != "running"
            or r.get("finishing")
            or self.runs.get(r["id"]) is not r
            or not self.live(r["id"])
            or r["partial_text"] == text
        ):
            return
        self.charge(r, text, replace=True)
        r["partial_text"] = text
        self.emit(dict(type="run.replace", text=text, **self.tick(r)))

    async def approve(self, r):
        i, b = r["id"], r["branch_id"]
        if (
            not r["search_enabled"]
            or self.runs.get(i) is not r
            or not self.live(i)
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
            granted = await asyncio.wait_for(future, timeout)
            return granted and self.runs.get(i) is r and self.live(i)
        except TimeoutError:
            return False
        finally:
            if self.owner_id:
                self.approval_history[info["approval_id"]] = True
                if len(self.approval_history) > 512:
                    self.approval_history.popitem(last=False)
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
        self.check_actor()
        known = i in self.approval_history
        for info, future in self.pending.values():
            if info["approval_id"] == i:
                known = True
            if (
                info["approval_id"] == i
                and not future.done()
                and now() < info["expires_at"]
                and self.live(info["run_id"])
            ):
                future.set_result(decision == "allow_once")
                return {"approval_id": i, "decision": decision, "resolved_at": now()}
        if self.owner_id and not known:
            raise Fault("NOT_FOUND", 404)
        raise Fault("PERMISSION_DENIED", 403)

    def check_actor(self):
        if self.owner_id:
            who = current_principal.get()
            require(
                self.authority
                and who
                and who.user_id == self.owner_id
                and self.authority.auth.live(who),
                "SESSION_INVALID",
                401,
            )

    async def summarize(self, provider, text, model, effort):
        self.scope()
        return await provider.summarize(text, model, effort)

    def live(self, run_id):
        if not self.owner_id:
            return True
        ticket = self.tickets.get(run_id)
        return bool(ticket and ticket.valid())

    def slot(self, h):
        if self.owner_id:
            ticket = current_ticket.get()
            if not ticket or ticket.jobs is not self:
                raise Fault("PERMISSION_DENIED", 403)
            return ticket.slot(h)
        return self.limits[h]

    def scope(self):
        if not self.owner_id:
            return None
        ticket = current_ticket.get()
        if not ticket or ticket.jobs is not self:
            raise Fault("PERMISSION_DENIED", 403)
        ticket.check()
        return ticket.grant, ticket.targets[0]

    def resolve(self, h):
        require(h in self.providers, "HARNESS_UNAVAILABLE", 422)
        if self.owner_id:
            require(
                self.authority and self.authority.enabled(self, h),
                "HARNESS_UNAVAILABLE",
                503,
            )
        return self.providers[h]

    def check_visible(self, p, prefs, model):
        if not self.owner_id and p.harness_id == "opencode":
            require(opencode_visible(prefs, model), "MODEL_UNAVAILABLE", 503)
            return
        defaults = (
            prefs
            if not self.owner_id and p is self.provider
            else prefs["harness_preferences"].get(p.harness_id, {})
        )
        require(
            model not in defaults.get("hidden_models", []), "MODEL_UNAVAILABLE", 503
        )

    def usage(self, d, b):
        h = d.get("branches", b)["harness_id"]
        if h in self.pools:
            return self.pools[h].snapshot(d, b)
        return {
            "branch_id": b,
            "generation": 0,
            "context": {"seq": 0, "remaining_percent": None},
            "quota": {
                "pool_id": h or "unbound:pending",
                "seq": 0,
                "five_hour_percent": None,
                "week_percent": None,
            },
        }

    def request(self, d, i):
        result = cmd.request_status(d, i)
        if result["status"] == "preparing":
            result.update(self.progress.get(i, {}))
        return result

    async def cancel_request(self, i):
        self.check_actor()
        async with self.db.lock:

            def cancel(d):
                result = cmd.request_status(d, i)
                if result["status"] == "preparing":
                    d.update(
                        "requests", i, state="failed", error_code="SUMMARY_CANCELLED"
                    )
                    cmd.unlock_child_draft(d, i)
                return cmd.request_status(d, i)

            result = await self.db.transact(cancel)
            if result["status"] == "failed" and i in self.preparing:
                self.preparing.pop(i)[1].cancel()
                self.prepare_owners.pop(i, None)
                self.prepare_models.pop(i, None)
                self.progress.pop(i, None)
            return result

    def budget(self, m, provider=None):
        if provider is None:
            require(not self.owner_id, "HARNESS_REQUIRED", 422)
            provider = self.provider
        size = provider.model_window(m) or 258400
        return min(self.cfg.budget, size * 4 // 5)

    def busy(self, h):
        return (
            any(r["harness_id"] == h for r in self.runs.values())
            or any(h in self.prepare_owners.get(i, ()) for i in self.preparing)
            or any(
                self.title_configs.get(b, {}).get(
                    "harness_id", None if self.owner_id else self.provider.harness_id
                )
                == h
                for b in self.title_tasks
            )
        )

    def using_model(self, matches):
        return (
            any(matches(r["model"]) for r in self.runs.values())
            or any(matches(m) for items in self.prepare_models.values() for m in items)
            or any(matches(c["model"]) for c in self.title_configs.values())
        )

    async def maintain_credentials(self, *, reconnect=False):
        if self.owner_id:
            return
        async with self.gate:
            if self.busy(self.provider.harness_id) or self.stopping:
                return
            prefs = await self.db.read(preferences)
            caps = self.provider.caps
            disconnected = (
                caps["connection_status"] != "connected"
                or caps["auth_status"] != "authenticated"
            )
            if (
                self.provider.needs_restart(prefs)
                or self.provider.rotation_due()
                or (reconnect and disconnected)
            ):
                await self.provider.check(prefs)

    async def submit(self, op, i, data, key):
        self.check_actor()
        if not self.owner_id and hasattr(self.provider, "rotation_due"):

            def owner(d):
                if op == "retry":
                    return d.get("runs", i)["harness_id"]
                if op == "children" and data.get("harness_id"):
                    return data["harness_id"]
                b = d.get("messages", i)["branch_id"] if op == "regenerate" else i
                return d.get("branches", b)["harness_id"]

            if await self.db.read(owner) == self.provider.harness_id:
                await self.maintain_credentials(reconnect=True)

        async with self.gate, self.db.lock:
            require(not self.stopping, "BRANCH_BUSY")
            ticket = None

            def admission(d):
                nonlocal ticket
                result, work = cmd.admit(d, self, op, i, data, key)
                if self.owner_id and work:
                    if self.authority is None:
                        raise Fault("PERMISSION_DENIED", 403)
                    ticket = self.authority.claim(self, d, key)
                return result, work

            disconnected = False
            try:
                if self.owner_id:
                    # The access and scheduler barriers stay with this coroutine
                    # through the commit and handoff. A lost response cannot leave
                    # an accepted row without a scheduled job.
                    commit = asyncio.create_task(self.db.transact(admission))
                    while not commit.done():
                        try:
                            await asyncio.shield(commit)
                        except asyncio.CancelledError:
                            disconnected = True
                    result, work = commit.result()
                else:
                    result, work = await self.db.transact(admission)
            except BaseException:
                if ticket:
                    ticket.close()
                raise
            if work:
                if op == "children":
                    req = result["request_id"]
                    payload = work[1]
                    self.prepare_owners[req] = {payload["harness_id"]}
                    self.prepare_models[req] = {work[2][0]}
                    if title := payload.get("title_config"):
                        self.prepare_models[req].add(title["model"])
                        self.prepare_owners[req].add(title["harness_id"])
                    if payload["branch_summary"]:
                        self.prepare_models[req].add(payload["branch_summary"]["model"])
                        self.prepare_owners[req].add(
                            payload["branch_summary"]["harness_id"]
                        )
                    coro = self.prepare(req, *work)
                    self.preparing[req] = (
                        work[0],
                        ticket.start(coro)
                        if ticket
                        else asyncio.create_task(coro, context=execution_context()),
                    )
                else:
                    self.queue(work, ticket)
            if disconnected:
                raise asyncio.CancelledError
            return result

    async def prepare(self, req, b, data, combo, background: BranchHistory):
        sid = None
        provider = self.providers.get(data["harness_id"])
        try:
            provider = self.resolve(data["harness_id"])

            def report(progress):
                self.progress[req] = {
                    "seq": self.progress.get(req, {}).get("seq", 0) + 1,
                    "compression": progress,
                }

            summary = ""
            if background.covered:
                config = data["branch_summary"]
                require(config, "SUMMARY_NOT_CONFIGURED", 422)
                service = self.providers.get(config["harness_id"])
                if not service:
                    raise Fault("SUMMARY_UNAVAILABLE", 503)
                model = config["model"]
                async with self.slot(service.harness_id):
                    effort = summary_effort(service, config)
                    if not self.owner_id and service.harness_id not in (
                        "opencode",
                        "dsh",
                    ):
                        require(
                            service.caps["connection_status"] == "connected"
                            and service.caps["auth_status"] == "authenticated",
                            "SUMMARY_UNAVAILABLE",
                            503,
                        )
                    service.validate(model, effort)
                    provider.validate(*combo[:2])
                    summary = await compress(
                        background.turns[: background.covered],
                        background.summary_room(background.covered),
                        self.budget(model, service) - 128,
                        lambda x: self.summarize(service, x, model, effort),
                        report,
                        expand=background.expand,
                    )
            async with asyncio.timeout(180):
                fork_vid = data["anchor"]["message_version_id"]
                inherited, _ = await self.db.read(
                    lambda d: drafts.compute_materials(d, b, fork_version_id=fork_vid)
                )
                if not data.get("attachment_ids") and not inherited["items"]:
                    if self.owner_id:
                        async with self.slot(provider.harness_id):
                            sid = await provider.open_for(combo[0], combo[2])
                    else:
                        sid = await provider.open_for(combo[0], combo[2])

            def commit(d):
                require(
                    d.get("requests", req)["state"] == "preparing", "SUMMARY_CANCELLED"
                )
                provider.validate(*combo[:2])
                result = cmd.commit_child(
                    d, req, b, data, combo, summary, sid, background=background
                )
                cmd.check_child_prompt(
                    d, result[0], provider, self.budget(combo[0], provider)
                )
                return result

            async with self.db.lock:
                r, t, revision = await self.db.transact(commit)
                if sid:
                    self.pools[provider.harness_id].attach(
                        r["branch_id"], sid, 1, model=r["model"], scope=self.scope()
                    )
                    sid = None
                self.queue(r, current_ticket.get())
                self.changed(t, revision)
        except Exception as exc:  # noqa: BLE001 - sanitize errors at the job boundary
            if isinstance(exc, Fault):
                code = exc.code
                logger.warning(
                    "Child branch prepare fault request_id=%s branch_id=%s code=%s",
                    req,
                    b,
                    code,
                )
            else:
                code = provider.unavailable_code if provider else "HARNESS_UNAVAILABLE"
                logger.error(
                    "Child branch prepare failed unexpectedly request_id=%s branch_id=%s",
                    req,
                    b,
                )

            def fail_req(d):
                if d.get("requests", req)["state"] != "preparing":
                    return
                d.update("requests", req, state="failed", error_code=code)
                cmd.unlock_child_draft(d, req)

            await self.db.call(fail_req)
        finally:
            self.prepare_owners.pop(req, None)
            self.prepare_models.pop(req, None)
            self.preparing.pop(req, None)
            self.progress.pop(req, None)
            if sid and provider:
                await provider.release(sid)

    def queue(self, r, ticket=None):
        i = r["id"]
        if self.owner_id:
            require(ticket and ticket.jobs is self, "PERMISSION_DENIED", 403)
        self.runs[i] = r
        if ticket:
            ticket.ready(r)
            self.tickets[i] = ticket
            handle = ticket.start(self.execute(r))
            handle.add_done_callback(
                lambda _: self.tickets.pop(i, None), context=Context()
            )
            self.jobs[i] = handle
        else:
            self.jobs[i] = asyncio.create_task(
                self.execute(r), context=execution_context()
            )
        job = r.pop("title_job", None)
        if job and (not ticket or ticket.title and not ticket.title.closed):
            b = r["branch_id"]
            task = (
                ticket.title.start(self.name_branch(*job))
                if ticket
                else asyncio.create_task(
                    self.name_branch(*job), context=execution_context()
                )
            )
            self.title_tasks[b] = task
            self.title_configs[b] = job[1]

            def finished(task):
                if self.title_tasks.get(b) is task:
                    self.title_tasks.pop(b, None)
                    self.title_configs.pop(b, None)

            task.add_done_callback(finished)

    async def name_branch(self, row, config):
        try:
            target = self.resolve(config["harness_id"])
            async with (
                self.title_slots[target.harness_id],
                self.slot(target.harness_id),
            ):
                title = await titles.generate(
                    target, row, config["model"], config["effort"]
                )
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
            if self.owner_id:
                for ticket in tuple(self.tickets.values()):
                    await self.flush_ticket(ticket)
                continue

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

    async def flush_ticket(self, ticket):
        # Still check authorization on every tick, including during slow local
        # program verification. Idle turns need no SQLite writer transaction.
        if not ticket.valid():
            return
        row = self.runs.get(ticket.run)
        if not row or row["status"] != "running" or row["seq"] == ticket.checkpoint.seq:
            return
        token = task_check.set(ticket.check)
        try:
            saved = await self.db.call(self.flush_one, ticket)
            # Another delta can arrive during commit. Only acknowledge the
            # sequence captured inside the successful transaction.
            if saved is not None:
                ticket.checkpoint.confirm(saved)
        except Fault:
            ticket.revoke()
        except STORAGE_FAILURE:
            ticket.revoke()
            logger.error("Could not persist run fragments")
        finally:
            task_check.reset(token)

    def flush_one(self, d, ticket):
        row = self.runs.get(ticket.run)
        if (
            row
            and row["status"] == "running"
            and self.tickets.get(ticket.run) is ticket
        ):
            sequence = row["seq"]
            d.execute(
                """update runs set seq=?,partial_text=?,updated_at=?
                   where id=? and status='running' and seq<?""",
                sequence,
                row["partial_text"],
                row["updated_at"],
                ticket.run,
                sequence,
            )
            return sequence

    async def _load_native_images(
        self, internal_materials: dict, native_image_ids: set[str]
    ) -> list[dict]:
        images: list[dict] = []
        for aid in sorted(native_image_ids):
            meta = internal_materials.get(aid)
            if not meta or meta["blob_state"] != "available":
                continue
            async with self.store.leases.lease(meta["blob_id"]):
                path = await asyncio.to_thread(
                    self.store.verify_or_quarantine, meta["blob_id"], meta["sha256"]
                )
                if path is None:
                    await self.db.call(
                        lambda d, bid=meta["blob_id"]: d.update(
                            "attachment_blobs", bid, state="missing"
                        )
                    )
                    continue
                raw = await asyncio.to_thread(path.read_bytes)
                images.append(
                    {
                        "attachment_id": aid,
                        "mime_type": meta["media_type"],
                        "data": base64.b64encode(raw).decode("ascii"),
                    }
                )
        return images

    async def prompt(self, r, force=False):
        b = r["branch_id"]
        provider = self.resolve(r["harness_id"])
        provider.validate(r["model"], r["effort"])
        if r["search_enabled"]:
            require(provider.supports_search(r["model"]), "SEARCH_UNAVAILABLE", 503)
        sessions = self.pools[r["harness_id"]]
        budget = self.budget(r["model"], provider)
        files_cap = provider.caps.get("files") or {}
        model_files = provider.model_files(r["model"])
        native_exts = tuple(model_files.get("native_image_extensions") or ())
        reader_ready = bool(files_cap.get("reader_ready", False))
        ocr_ready = bool(files_cap.get("ocr_ready", False))

        (
            sid,
            text,
            tip,
            effective_search,
            auth_sig,
            internal_materials,
            native_image_ids,
        ) = await self.db.read(
            lambda d: cmd.plan(
                d,
                r,
                sessions.live.get(b)
                if (
                    sessions.context.get(b, {}).get("account")
                    == provider.caps.get("auth_account")
                    and sessions.context.get(b, {}).get("model") == r["model"]
                    and sessions.scopes.get(b) == self.scope()
                )
                else None,
                sessions.auth_sigs.get(b),
                budget,
                force,
                native_image_exts=native_exts,
                reader_ready=reader_ready,
                ocr_ready=ocr_ready,
            )
        )

        # A model with native image input can still receive those images when
        # the isolated document parser is unavailable. Never grant it an MCP
        # session in that case, including one left over from a prior turn.
        needs_reader = bool(internal_materials) and reader_ready
        # Account grants for native images can authorize vision without any
        # reader permission. Keep the legacy session policy for older clients.
        if self.owner_id and internal_materials.keys() <= native_image_ids:
            needs_reader = False
        cmd.check_materials(
            provider,
            r["model"],
            internal_materials,
            native_image_ids,
            search=effective_search,
        )
        session_token = sessions.session_tokens.get(b) if sid else None

        if (
            not sid
            or not provider.compatible(sid, r["model"])
            or needs_reader != bool(session_token)
        ):
            if sid:
                (
                    _,
                    text,
                    tip,
                    effective_search,
                    auth_sig,
                    internal_materials,
                    native_image_ids,
                ) = await self.db.read(
                    lambda d: cmd.plan(
                        d,
                        r,
                        None,
                        None,
                        budget,
                        True,
                        native_image_exts=native_exts,
                        reader_ready=reader_ready,
                        ocr_ready=ocr_ready,
                    )
                )
            if isinstance(text, tuple):
                history, room, required = text

                def report(progress):
                    r["compression"] = progress
                    self.tick(r)
                    self.status(r)

                try:
                    summary = await compress(
                        history,
                        room,
                        budget - 128,
                        lambda x: self.summarize(provider, x, r["model"], r["effort"]),
                        report,
                    )
                    current = await self.db.read(
                        lambda d: cmd.plan(
                            d,
                            r,
                            None,
                            None,
                            self.budget(r["model"], provider),
                            True,
                            native_image_exts=native_exts,
                            reader_ready=reader_ready,
                            ocr_ready=ocr_ready,
                        )
                    )
                    require(
                        current[1] == text and current[4] == auth_sig,
                        "REVISION_CONFLICT",
                    )
                    r["rebuilt_with_summary"] = True
                    text = summary + "\n\n" + required
                    report(dict(r["compression"], progress=100))
                finally:
                    r["compression"] = None
                    self.tick(r)
                    self.status(r)
            await sessions.drop(b, self.broker)
            mcp_servers = []
            session_token = None
            if needs_reader:
                session_token = self.broker.allocate_session_token()
                cfg = self.broker.mcp_server_config(session_token)
                if provider.harness_id != "fake":
                    require(cfg, "FILE_READER_UNAVAILABLE", 422)
                if cfg:
                    mcp_servers.append(cfg)
            try:
                self.scope()
                sid = await provider.open_for(
                    r["model"], effective_search, mcp_servers=mcp_servers
                )
            except BaseException:
                self.broker.revoke_session_token(session_token)
                raise
            try:
                async with self.db.lock:
                    require(r["id"] in self.runs, "INTERRUPTED")
                    gen = await self.db.transact(
                        bind, b, sid, tip, int(effective_search)
                    )
            except BaseException:
                self.broker.revoke_session_token(session_token)
                await provider.release(sid)
                raise
            sessions.attach(
                b,
                sid,
                gen,
                auth_sig=auth_sig,
                session_token=session_token,
                model=r["model"],
                scope=self.scope(),
            )

        require(r["id"] in self.runs, "INTERRUPTED")
        # Activate per-run reader grant right before generating, revoke unconditionally in finally
        gen_cur = sessions.context.get(b, {}).get("generation", 1)
        if needs_reader and session_token:
            grants = [
                AuthorizedBlob(
                    attachment_id=aid,
                    blob_id=m["blob_id"],
                    sha256=m["sha256"],
                    extension=m["extension"],
                    state=m["blob_state"],
                )
                for aid, m in internal_materials.items()
            ]
            self.broker.register_run(
                r["id"], b, gen_cur, grants, session_token=session_token
            )

        images = (
            await self._load_native_images(internal_materials, native_image_ids)
            if native_image_ids
            else []
        )

        def activity(value):
            if (
                r["id"] not in self.runs
                or not self.live(r["id"])
                or r["status"] != "running"
                or r.get("tool_activity") == value
            ):
                return
            r["tool_activity"] = value
            self.tick(r)
            self.status(r)

        try:
            self.scope()
            await provider.generate(
                sid,
                r["model"],
                r["effort"],
                text,
                lambda x: self.delta(r, x),
                lambda u, s: (
                    sessions.update_context(b, sid, u, s)
                    if self.live(r["id"])
                    else None
                ),
                lambda: self.approve(r),
                images=images,
                activity=activity,
                **(
                    {"replace": lambda text: self.replace_text(r, text)}
                    if (spec := BUILTINS.get(provider.harness_id))
                    and spec.features.replace_text
                    else {}
                ),
            )
        except Fault as exc:
            if (
                force
                or not provider.rebuild_on_session_error
                or exc.code not in ("CONTEXT_FULL", "SESSION_LOST")
                or r["partial_text"]
                or isinstance(text, tuple)
                or r.get("rebuilt_with_summary")
            ):
                raise
            await self.prompt(r, True)
        finally:
            self.broker.revoke_run(r["id"])

    async def execute(self, r):
        i, b = r["id"], r["branch_id"]
        status = "completed"
        sessions = self.pools.get(r["harness_id"])
        provider = self.providers.get(r["harness_id"])
        try:
            provider = self.resolve(r["harness_id"])
            sessions = self.pools[r["harness_id"]]
            async with self.slot(r["harness_id"]):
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
        except Exception as exc:  # noqa: BLE001 - sanitize errors at the job boundary
            status = "failed"
            if isinstance(exc, Fault):
                r["error_code"] = exc.code
                logger.warning(
                    "Run failed run_id=%s branch_id=%s code=%s",
                    i,
                    b,
                    exc.code,
                )
            else:
                r["error_code"] = (
                    provider.unavailable_code if provider else "HARNESS_UNAVAILABLE"
                )
                logger.error(
                    "Run failed unexpectedly run_id=%s branch_id=%s",
                    i,
                    b,
                )
            if r["error_code"] == "INTERRUPTED":
                status = "interrupted"
        finally:
            self.broker.revoke_run(i)
        r["finishing"] = True
        async with self.db.lock:
            if i not in self.runs or self.stopping:
                return
            if r["cancelled_by_user"]:
                status = "cancelled"
                # A late transport callback can fail its invocation check
                # during cleanup. The accepted stop remains the sole result.
                r["error_code"] = None
            elif r.get("output_exhausted"):
                status = "failed"
                r["error_code"] = "STORAGE_LIMIT"
            final: dict = dict(r, status=status)
            final["remaining_percent"] = (
                sessions.context.get(b, {}).get("remaining_percent")
                if sessions
                else None
            )
            self.tick(final)
            await self.db.transact(cmd.finish, final)
            if ticket := self.tickets.get(i):
                ticket.checkpoint.confirm(final["seq"])
            self.jobs.pop(i, None)
            self.runs.pop(i, None)
            self.status(final)
            if status != "completed" and sessions is not None:
                sid = sessions.live.pop(b, None)
                sessions.scopes.pop(b, None)
                sessions.auth_sigs.pop(b, None)
                tok = sessions.session_tokens.pop(b, None)
                self.broker.revoke_session_token(tok)
                if b in sessions.context:
                    ctx = sessions.context[b]
                    ctx.update(seq=ctx["seq"] + 1, remaining_percent=None)
                    sessions.push(b)
            else:
                sid = None
        if sid and provider:
            await provider.release(sid)

    async def cancel(self, i, seq):
        self.check_actor()
        provider = None
        self.broker.revoke_run(i)
        async with self.db.lock:
            r = self.runs.get(i)
            if not r:
                r, changed = await self.db.transact(cmd.late_cancel, i, seq)
                if changed:
                    sessions = self.pools.get(r["harness_id"])
                    self.status(r)
                    if sessions is None:
                        return self.snapshot(r)
                    provider = sessions.provider
                    sid = sessions.live.pop(r["branch_id"], None)
                    sessions.scopes.pop(r["branch_id"], None)
                    sessions.auth_sigs.pop(r["branch_id"], None)
                    tok = sessions.session_tokens.pop(r["branch_id"], None)
                    self.broker.revoke_session_token(tok)
                    if ctx := sessions.context.get(r["branch_id"]):
                        ctx.update(seq=ctx["seq"] + 1, remaining_percent=None)
                        sessions.push(r["branch_id"])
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
                if ticket := self.tickets.get(i):
                    ticket.checkpoint.confirm(r["seq"])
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
        if sid and provider:
            await provider.release(sid)
        return result

    async def delete(self, table, i, rev):
        async with self.gate, self.db.lock:
            ids = await self.db.transact(subtree, table, i, rev, write=False)
            upload_ids = await self.db.transact(
                lambda d: [
                    r["id"]
                    for r in d.rows(
                        "select u.id from draft_uploads u join drafts dr on dr.id=u.draft_id where dr.branch_id in ("
                        + ",".join("?" for _ in ids)
                        + ")",
                        *ids,
                    )
                ],
                write=False,
            )
            t, revision, _ = await self.db.transact(remove, table, i, rev)
            self.isolate(ids, upload_ids, True)
        await self.store.gc_pending_blobs(self.db)
        self.changed(t, revision)

    def isolate(self, branches, upload_ids, remove):
        """Detach old handles under db.lock. Never release a replacement session."""
        if self.on_revoke:
            self.on_revoke(branches=branches)
        for ids in self.listeners.values():
            ids.difference_update(branches)
        self.disconnect()
        for upload in upload_ids:
            self.store.cancel_upload(upload)
        tasks = []
        for req, (branch, task) in list(self.preparing.items()):
            if branch in branches:
                tasks.append(task)
                self.preparing.pop(req, None)
                self.prepare_models.pop(req, None)
                self.prepare_owners.pop(req, None)
                self.progress.pop(req, None)
        for b in branches:
            if b in self.title_tasks:
                tasks.append(self.title_tasks[b])
        releases = []
        if remove:
            for rid, run in list(self.runs.items()):
                if run["branch_id"] in branches:
                    self.runs.pop(rid)
                    self.broker.revoke_run(rid)
                    tasks.append(self.jobs.pop(rid))
            for b in branches:
                self.broker.revoke_branch(b)
                for pool in self.pools.values():
                    sid = pool.live.pop(b, None)
                    pool.scopes.pop(b, None)
                    pool.auth_sigs.pop(b, None)
                    pool.context.pop(b, None)
                    pool.selected.pop(b, None)
                    self.broker.revoke_session_token(pool.session_tokens.pop(b, None))
                    if sid:
                        releases.append((pool.provider, sid))
        for task in tasks:
            task.cancel()

        async def drain():
            await asyncio.gather(*tasks, return_exceptions=True)
            await asyncio.gather(
                *(provider.release(sid) for provider, sid in releases),
                return_exceptions=True,
            )

        if tasks or releases:
            retired = asyncio.create_task(drain(), context=Context())
            self.retiring.add(retired)
            retired.add_done_callback(self.retiring.discard)

    async def stop(self):
        await asyncio.gather(*self.retiring, return_exceptions=True)
        self.broker.revoke_all()
        self.store.cancel_all_uploads()
        async with self.db.lock:
            self.stopping = True
            tasks = [*self.jobs.values(), *(job for _, job in self.preparing.values())]
            tasks.extend(self.title_tasks.values())
            for task in tasks:
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.jobs.clear()
        self.runs.clear()
        self.pending.clear()
        self.approval_history.clear()
        self.tickets.clear()
        self.preparing.clear()
        self.prepare_owners.clear()
        self.prepare_models.clear()
        self.title_configs.clear()
        self.progress.clear()
        await asyncio.gather(
            *(p.close() for p in self.providers.values()), return_exceptions=True
        )
        self.pools = {
            h: Sessions(p, self.emit, allowed=self.callback_allowed)
            for h, p in self.providers.items()
        }
        if not self.owner_id and hasattr(self, "provider"):
            self.sessions = self.pools[self.provider.harness_id]
