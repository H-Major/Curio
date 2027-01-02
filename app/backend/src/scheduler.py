import asyncio
import base64
import logging
from collections import OrderedDict
from collections.abc import Callable
from contextvars import Context
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import answer_files
import commands as cmd
import drafts
import path_spans
import titles
from acp_proxy import steering
from acp_proxy.history import CannotResume, History
from acp_proxy.history import scope as position_scope
from attachments import READER_EXTENSIONS, VIDEO_EXTENSIONS, BlobStore, ToolEnv
from context import BranchHistory, compress, summary_prompt
from db import (
    Fault,
    current_principal,
    now,
    require,
    task_check,
    uid,
)
from development.provider import Developer, is_native, native_history
from harness_plugins import activity as clock
from harness_plugins.registry import BUILTINS
from model_settings import summary_effort
from reader_broker import AuthorizedBlob, ReaderBroker
from records import batch_question_files, error, remove, subtree, visible
from sessions import Sessions, bind
from timeline import runtime as timeline
from timeline import store as timeline_store
from timeline.reducer import current as current_execution
from workspaces.tasks import STORAGE_FAILURE, TaskAuthority, current_ticket

if TYPE_CHECKING:
    from session_messaging.network import Network

logger = logging.getLogger(__name__)


class Scheduler:
    """Serialize admission and maintenance with gate, DB transitions with db.lock.

    Provider calls run outside transactions. The live row owns unflushed text and seq
    until the terminal transaction commits and hands reads back to SQLite.
    """

    network: "Network"
    history: History | None = None
    development: Any = None
    demo: Any = None

    def __init__(self, db, *, adapters=(), store=None, broker=None, tool_env=None):
        self.db = db
        self.on_revoke: Callable | None = None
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
        self.progress = {}
        self.prepare_owners = {}
        self.prepare_models = {}
        self.title_configs = {}
        self.runs = {}
        self.jobs = {}
        self.title_tasks = {}
        self.workspace_lock = asyncio.Lock()
        self.auxiliaries = {}
        self.side_runs = {}
        self.title_slots = {h: asyncio.Semaphore(1) for h in self.providers}
        self.preparing = {}
        self.pending = {}
        self.listeners = {}
        self.is_viewed: Callable[[str], bool] = lambda _: False
        self.deliver: Callable[[dict], None] | None = None
        self.authority: TaskAuthority | None = None
        self.owner_id = db.owner_id
        self.tickets = {}
        self.approval_history = OrderedDict()
        self.retiring = set()
        self.stopping = False
        self.gate = asyncio.Lock()
        from question_queue.service import Followups

        self.followups = Followups(self)
        from session_messaging.dispatch import Mailbox

        self.mail = Mailbox(self)

    def callback_allowed(self):
        ticket = current_ticket.get()
        return bool(ticket and ticket.jobs is self and ticket.valid())

    def emit(self, event):
        if (ticket := current_ticket.get()) and (
            ticket.jobs is not self or not ticket.valid()
        ):
            return
        if self.mail.pending and event["type"] in (
            "queue.changed",
            "run.status",
            "catalog.changed",
        ):
            self.mail.wake()
        if self.deliver:
            self.deliver(event)

    def changed(self, t, rev):
        self.emit({"type": "tree.changed", "tree_id": t, "revision": rev})

    def demo_control(self, who, run_id):
        ticket = self.tickets.get(run_id)
        return bool(
            ticket
            and ticket.initiator == who.session_id
            and not ticket.revoked
            and not ticket.closed
        )

    def demo_prepare(self, who, request_id):
        assert self.authority
        return any(
            t.jobs is self
            and t.request_id == request_id
            and t.initiator == who.session_id
            and not t.revoked
            and not t.closed
            for t in self.authority.active.values()
        )

    def snapshot(self, row, d=None, *, committed=False):
        i = row["id"]
        r = self.runs.get(i, row)
        # An HTTP read must not expose text still awaiting its first
        # checkpoint. Preserve the matching sequence for delta replay.
        if (d is not None or committed) and r["partial_text"] != row["partial_text"]:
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
        pending = self.pending[i][0] if i in self.pending else None
        extra = {}
        if r.get("path_spans"):
            extra["path_spans"] = r["path_spans"]
        elif d is not None:
            extra.update(path_spans.fields(d.get("message_versions", r["question_version_id"])))
        notes = (
            cmd.followups.guidance(d, [i]).get(i, []) if d else r.get("guidance", [])
        )
        if notes:
            extra["guidance"] = notes
        extra["accepting_guidance"] = self.followups.accepting(i)
        who = current_principal.get()
        if who and who.role == "demo":
            own = self.demo_control(who, i)
            extra["can_cancel"] = own
            if pending:
                pending = dict(pending, can_approve=own)
        return {
            **extra,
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
            "pending_approval": pending,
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

    def status(self, r, *, resolved=None):
        s = self.snapshot(r)
        self.emit(
            dict(
                type="run.status",
                **({"resolved_approval_id": resolved} if resolved else {}),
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
                        "accepting_guidance",
                    )
                },
            )
        )

    def tick(self, r):
        r.update(seq=r["seq"] + 1, updated_at=now())
        return {"run_id": r["id"], "branch_id": r["branch_id"], "seq": r["seq"]}

    def charge(self, r, text, *, replace=False):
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
        if r.pop("_guidance_break", False) and text and r["partial_text"]:
            trailing = len(r["partial_text"]) - len(r["partial_text"].rstrip("\n"))
            leading = len(text) - len(text.lstrip("\n"))
            if trailing + leading < 2:
                text = "\n" * (2 - trailing - leading) + text
        self.charge(r, text)
        if text:
            clock.progress()
        r["partial_text"] += text
        if execution := r.get("_timeline"):
            execution.append(text)
        position = self.tick(r)
        if not execution:
            self.emit(dict(type="run.delta", delta=text, **position))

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
        clock.progress()
        r["partial_text"] = text
        if execution := r.get("_timeline"):
            execution.replace(text)
        position = self.tick(r)
        if not execution:
            self.emit(dict(type="run.replace", text=text, **position))

    async def approve(self, r, capability="search", persistent=False):
        i, b = r["id"], r["branch_id"]
        if (
            (capability == "search" and not r["search_enabled"])
            or self.runs.get(i) is not r
            or not self.live(i)
            or i in self.pending
            or r["status"] != "running"
            or r.get("cancelled_by_user")
        ):
            return False
        if self.tickets[i].approval_mode == "auto" and not persistent:
            return True
        timeout = self.cfg.approval_timeout
        expires = datetime.now(UTC) + timedelta(seconds=timeout)
        info = {
            "approval_id": uid(),
            "run_id": i,
            "branch_id": b,
            "capability": capability,
            "persistent": persistent,
            "description": "允许后，Harness 可能记住该选择，今后不再询问。"
            if persistent
            else None,
            "expires_at": expires.isoformat(),
        }
        future = asyncio.get_running_loop().create_future()
        self.pending[i] = (info, future)
        self.tick(r)
        self.emit(dict(type="approval.requested", seq=r["seq"], **info))
        try:
            with clock.waiting():
                granted = await asyncio.wait_for(future, timeout)
            return granted and self.runs.get(i) is r and self.live(i)
        except TimeoutError:
            return False
        finally:
            self.approval_history[info["approval_id"]] = True
            if len(self.approval_history) > 512:
                self.approval_history.popitem(last=False)
            self.pending.pop(i, None)
            if i in self.runs and r["status"] == "running":
                self.tick(r)
                self.status(r, resolved=info["approval_id"])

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
                who = current_principal.get()
                assert who
                require(
                    who.role != "demo" or self.demo_control(who, info["run_id"]),
                    "PERMISSION_DENIED",
                    403,
                )
                expected = "allow_always" if info["persistent"] else "allow_once"
                require(decision in ("deny", expected), "PERMISSION_DENIED", 403)
                future.set_result(decision == expected)
                return {"approval_id": i, "decision": decision, "resolved_at": now()}
        if not known:
            raise Fault("NOT_FOUND", 404)
        raise Fault("PERMISSION_DENIED", 403)

    def check_actor(self):
        who = current_principal.get()
        require(
            self.authority
            and who
            and who.user_id == self.owner_id
            and self.authority.auth.live(who),
            "SESSION_INVALID",
            401,
        )

    async def summarize(self, provider, text, model, effort, max_bytes):
        self.scope()
        return await provider.summarize(text, model, effort, max_bytes)

    def summary_budget(self, model, provider):
        return self.budget(model, provider) - len(summary_prompt("", self.cfg.budget).encode())

    def live(self, run_id):
        ticket = self.tickets.get(run_id)
        return bool(ticket and ticket.valid())

    def slot(self, h):
        ticket = current_ticket.get()
        if not ticket or ticket.jobs is not self:
            raise Fault("PERMISSION_DENIED", 403)
        return ticket.slot(h)

    def scope(self):
        ticket = current_ticket.get()
        if not ticket or ticket.jobs is not self:
            raise Fault("PERMISSION_DENIED", 403)
        ticket.check()
        return ticket.grant, ticket.targets[0]

    def resolve(self, h, *, development=False):
        require(h in self.providers, "HARNESS_UNAVAILABLE", 422)
        ticket = current_ticket.get()
        if development or (
            ticket
            and ticket.jobs is self
            and ticket.targets
            and ticket.targets[0].development
            and ticket.targets[0].harness_id == h
        ):
            return Developer(self.providers[h])
        require(
            self.authority and self.authority.enabled(self, h),
            "HARNESS_UNAVAILABLE",
            503,
        )
        return self.providers[h]

    def check_visible(self, p, prefs, model):
        defaults = prefs["harness_preferences"].get(p.harness_id, {})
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
            who = current_principal.get()
            if who and who.role == "demo":
                result["can_cancel"] = self.demo_prepare(who, i)
        return result

    async def cancel_request(self, i):
        self.check_actor()
        who = current_principal.get()
        assert who
        require(
            who.role != "demo" or self.demo_prepare(who, i), "PERMISSION_DENIED", 403
        )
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

    def budget(self, m, provider):
        size = provider.model_window(m) or 258400
        return min(self.cfg.budget, size * 4 // 5)

    def busy(self, h):
        return (
            any(r["harness_id"] == h for r in self.runs.values())
            or any(r.ticket.targets[0].harness_id == h for r in self.side_runs.values())
            or any(h in self.prepare_owners.get(i, ()) for i in self.preparing)
            or any(
                self.title_configs.get(b, {}).get("harness_id", None) == h
                for b in self.title_tasks
            )
        )

    def using_model(self, matches):
        return (
            any(matches(r["model"]) for r in self.runs.values())
            or any(matches(r.ticket.targets[0].model) for r in self.side_runs.values())
            or any(matches(m) for items in self.prepare_models.values() for m in items)
            or any(matches(c["model"]) for c in self.title_configs.values())
        )

    async def submit(self, op, i, data, key):
        self.check_actor()
        async with self.gate, self.db.lock:
            require(not self.stopping, "BRANCH_BUSY")
            ticket = None
            renewals = {}

            def admission(d):
                nonlocal ticket
                result, work = cmd.admit(d, self, op, i, data, key)
                if work:
                    if self.authority is None:
                        raise Fault("PERMISSION_DENIED", 403)
                    if op == "retry":
                        b = work["branch_id"]
                        renewals.update(
                            self.followups.renew(
                                d, d.get("branches", b), cmd.followups.pending(d, b)
                            )
                        )
                    origin = None
                    if op == "children" and work[1]["same_harness"]:
                        origin = work[0], work[1]["anchor"]["message_version_id"]
                    ticket = self.authority.claim(self, d, key, origin=origin)
                return result, work

            disconnected = False
            try:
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
            except BaseException:
                if ticket:
                    ticket.close()
                raise
            if work:
                if renewals:
                    self.followups.register(work["branch_id"], renewals)
                self.start_work(op, result, work, ticket)
            if disconnected:
                raise asyncio.CancelledError
            return result

    def start_work(self, op, result, work, ticket):
        if ticket is None:
            raise Fault("PERMISSION_DENIED", 403)
        ticket.native.resume = op == "questions"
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
                self.prepare_owners[req].add(payload["branch_summary"]["harness_id"])
            coro = self.prepare(req, *work)
            self.preparing[req] = (
                work[0],
                ticket.start(coro),
            )
        else:
            self.queue(work, ticket)

    def _reader_for_followup(self, provider, ticket, native_source):
        # A live follow-up can supply the first file. Preopened child
        # sessions must announce exactly the same tools as the first turn.
        return bool(
            not native_source
            and self.broker.ready
            and (provider.caps.get("files") or {}).get("reader_ready")
            and (ticket.targets[0].read or provider.harness_id == "fake")
        )

    async def _open_session(self, provider, model, search, needs_reader):
        token = self.broker.allocate_session_token() if needs_reader else None
        try:
            servers = []
            if token:
                config = self.broker.mcp_server_config(token)
                if provider.harness_id != "fake":
                    require(config, "FILE_READER_UNAVAILABLE", 422)
                if config:
                    servers.append(config)
            self.scope()
            sid = await provider.open_for(model, search, mcp_servers=servers)
            return sid, token
        except BaseException:
            self.broker.revoke_session_token(token)
            raise

    async def prepare(self, req, b, data, combo, background: BranchHistory):
        sid = session_token = None
        provider = self.providers.get(data["harness_id"])
        try:
            provider = self.resolve(data["harness_id"])

            def report(progress):
                self.progress[req] = {
                    "seq": self.progress.get(req, {}).get("seq", 0) + 1,
                    "compression": progress,
                }

            ticket = current_ticket.get()
            assert ticket
            fork_vid = data["anchor"]["message_version_id"]
            inherited, files = await self.db.read(
                lambda d: drafts.compute_materials(d, b, fork_version_id=fork_vid)
            )
            child = None
            if self.history and data["same_harness"] and hasattr(provider, "fork_at"):
                origin, state = self.history.lookup(
                    position_scope(*self.scope()),
                    b,
                    fork_vid,
                    persistent=isinstance(provider, Developer),
                )
                allowed = {
                    (
                        m["attachment_id"],
                        files[m["attachment_id"]]["blob_id"],
                        m["availability"],
                    )
                    for m in inherited["items"]
                }
                if (
                    origin
                    and origin.size <= data["native_room"]
                    and origin.allows(allowed)
                ):
                    async with self.slot(provider.harness_id):
                        child = await provider.fork_at(origin, *combo[:2], state=state)
                    if child:
                        background.covered = 0

            summary = ""
            if (
                background.covered
                and not data["branch_summary"]
                and isinstance(provider, Developer)
                and is_native(combo[0])
            ):
                summary = native_history(
                    background.turns[: background.covered],
                    background.summary_room(background.covered),
                )
            elif background.covered:
                if ticket.summary_error:
                    raise Fault(ticket.summary_error, 503)
                config = data["branch_summary"]
                require(config, "SUMMARY_NOT_CONFIGURED", 422)
                service = self.providers.get(config["harness_id"])
                if not service:
                    raise Fault("SUMMARY_UNAVAILABLE", 503)
                model = config["model"]
                async with self.slot(service.harness_id):
                    effort = summary_effort(service, config)
                    service.validate(model, effort)
                    provider.validate(*combo[:2])
                    summary = await compress(
                        background.turns[: background.covered],
                        background.summary_room(background.covered),
                        self.summary_budget(model, service),
                        lambda x, limit: self.summarize(service, x, model, effort, limit),
                        report,
                        expand=background.expand,
                    )
            async with asyncio.timeout(180):
                if (
                    not data.get("attachment_ids")
                    and not data.get("_has_files")
                    and not inherited["items"]
                ):
                    async with self.slot(provider.harness_id):
                        sid, session_token = await self._open_session(
                            provider, combo[0], combo[2],
                            self._reader_for_followup(provider, ticket, child),
                        )

            def commit(d):
                require(
                    d.get("requests", req)["state"] == "preparing", "SUMMARY_CANCELLED"
                )
                provider.validate(*combo[:2])
                result = cmd.commit_child(
                    d, req, b, data, combo, summary, sid, background=background
                )
                timeline.admit(d, ticket, result[0]["id"])
                cmd.check_child_prompt(
                    d, result[0], provider, self.budget(combo[0], provider), child
                )
                return result

            async with self.db.lock:
                r, t, revision = await self.db.transact(commit)
                if sid:
                    self.pools[provider.harness_id].attach(
                        r["branch_id"], sid, 1, session_token=session_token,
                        model=r["model"], scope=self.scope()
                    )
                    sid = None
                if item := data.get("_queue"):
                    self.followups.transferred(b, r["branch_id"], item)
                ticket.native.source = child
                self.queue(r, ticket)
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
                self.broker.revoke_session_token(session_token)
                await provider.release(sid)

    def queue(self, r, ticket=None):
        i = r["id"]
        if ticket is None or ticket.jobs is not self:
            raise Fault("PERMISSION_DENIED", 403)
        self.runs[i] = r
        ticket.ready(r)
        timeline.attach(r, ticket)
        self.tickets[i] = ticket
        handle = ticket.start(self.execute(r))

        def release(_):
            self.tickets.pop(i, None)
            if not self.stopping:
                self.followups.wake(r["branch_id"])
                if self.mail.pending:
                    self.mail.wake()

        handle.add_done_callback(release, context=Context())
        self.jobs[i] = handle
        job = r.pop("title_job", None)
        if job and ticket.title and not ticket.title.closed:
            b = r["branch_id"]
            task = ticket.title.start(self.name_branch(*job))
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
            for ticket in tuple(self.tickets.values()):
                await self.flush_ticket(ticket)
            for execution in list(self.auxiliaries.values()):
                if execution.changed and execution.ticket.valid():
                    try:
                        await timeline.flush(execution)
                    except (Fault, *STORAGE_FAILURE):
                        execution.ticket.revoke()

    async def flush_ticket(self, ticket):
        # Still check authorization on every tick, including during slow local
        # program verification. Idle turns need no SQLite writer transaction.
        if not ticket.valid():
            return
        row = self.runs.get(ticket.run)
        if (
            not row
            or row["status"] != "running"
            or (
                row["seq"] == ticket.checkpoint.seq
                and not (row.get("_timeline") and row["_timeline"].changed)
            )
        ):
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
            execution = row.get("_timeline")
            if sequence == ticket.checkpoint.seq and not (
                execution and execution.changed
            ):
                return
            snapshot = execution.freeze(row) if execution else None
            d.execute(
                """update runs set seq=?,partial_text=?,updated_at=?
                   where id=? and status='running' and seq<?""",
                sequence,
                row["partial_text"],
                row["updated_at"],
                ticket.run,
                sequence,
            )
            timeline_store.checkpoint(d, row, snapshot)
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
        ticket = current_ticket.get()
        assert ticket
        try:
            await self._prompt(r, ticket, force)
        except CannotResume:
            if force or ticket.native.delivered or r["partial_text"]:
                raise Fault("SESSION_LOST", 503) from None
            self.scope()
            self.broker.revoke_run(r["id"])
            ticket.native.source = ticket.native.state = None
            ticket.native.prefix_rejected = False
            await self._prompt(r, ticket, True)

    async def _prompt(self, r, ticket, force):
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
        reader_ready = bool(
            files_cap.get("reader_ready")
            and (ticket.targets[0].read or provider.harness_id == "fake")
        )
        ocr_ready = bool(files_cap.get("ocr_ready", False))

        attempt = ticket.native
        if (
            not force
            and attempt.resume
            and self.history
            and r["previous_tip"]
            and hasattr(provider, "fork_at")
        ):
            attempt.source, attempt.state = self.history.lookup(
                position_scope(*self.scope()),
                b,
                r["previous_tip"],
                persistent=isinstance(provider, Developer),
            )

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
                native=attempt.source,
                native_image_exts=native_exts,
                reader_ready=reader_ready,
                ocr_ready=ocr_ready,
            )
        )

        workspace = answer_files.current.get()
        if workspace and (
            isinstance(provider, Developer) or ticket.targets[0].execution
        ):
            await workspace.prepare(
                r, internal_materials, not isinstance(provider, Developer)
            )
        # Download-only products must not make ordinary follow-ups require
        # a reader. Only expose formats understood by the selected channel.
        internal_materials = {
            key: meta
            for key, meta in internal_materials.items()
            if not meta.get("generated")
            or key in native_image_ids
            or (
                meta["extension"] in model_files.get("readable_extensions", ())
                and ticket.targets[0].read
            )
        }
        attempt.auth = tuple(sorted(auth_sig))
        # Require a real delivery channel, never a prediction about model skills.
        reader_ids = {
            aid
            for aid, meta in internal_materials.items()
            if meta["extension"] in READER_EXTENSIONS
        }
        needs_reader = reader_ready and bool(reader_ids - native_image_ids)
        copy_ids = internal_materials.keys() - native_image_ids
        if reader_ready:
            copy_ids = copy_ids - reader_ids
        required_copies = [
            internal_materials[aid] for aid in copy_ids
            if internal_materials[aid]["blob_state"] == "available"
        ]
        if required_copies:
            video_copies_required = any(
                m["extension"] in VIDEO_EXTENSIONS for m in required_copies
            )
            require(
                workspace
                and workspace.base
                and (
                    isinstance(provider, Developer)
                    or provider.input_copies(r["model"], ticket)
                ),
                "VIDEO_INPUT_UNAVAILABLE" if video_copies_required else "FILE_READER_UNAVAILABLE",
                422,
            )
        if not internal_materials and self._reader_for_followup(provider, ticket, attempt.source):
            needs_reader = True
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
                        native=attempt.source,
                        native_image_exts=native_exts,
                        reader_ready=reader_ready,
                        ocr_ready=ocr_ready,
                    )
                )
            if (
                isinstance(text, tuple)
                and isinstance(provider, Developer)
                and is_native(r["model"])
            ):
                history, room, required = text
                text = native_history(history, room) + "\n\n" + required
            elif isinstance(text, tuple):
                history, room, required = text

                def report(progress):
                    r["compression"] = progress
                    self.tick(r)
                    self.status(r)

                try:
                    summary = await compress(
                        history,
                        room,
                        self.summary_budget(r["model"], provider),
                        lambda x, limit: self.summarize(
                            provider, x, r["model"], r["effort"], limit
                        ),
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
            sid, session_token = await self._open_session(
                provider, r["model"], effective_search, needs_reader
            )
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
                if aid in reader_ids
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

        window = steering.Window(
            ticket,
            provider,
            session_token,
            workspace,
            budget - len(text.encode()) - 2048 * len(images),
            len(images),
            sum(internal_materials[x]["size_bytes"] for x in native_image_ids),
        )
        token = steering.current.set(window)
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
                lambda *args: self.approve(r, *args),
                images=images,
                activity=activity,
                **(
                    {"replace": lambda text: self.replace_text(r, text)}
                    if (spec := BUILTINS.get(provider.harness_id))
                    and (spec.features.replace_text or r.get("_timeline"))
                    else {}
                ),
            )
        except Fault as exc:
            if (
                force
                or window.sent
                or window.received
                or not provider.rebuild_on_session_error
                or exc.code not in ("CONTEXT_FULL", "SESSION_LOST")
                or r["partial_text"]
                or isinstance(text, tuple)
                or r.get("rebuilt_with_summary")
            ):
                raise
            await self.prompt(r, True)
        finally:
            steering.current.reset(token)
            if window.received or window.sent:
                ticket.native.completed = None
                sessions.auth_sigs.pop(b, None)
            self.broker.revoke_run(r["id"])

    async def execute(self, r):
        e = r.get("_timeline")
        token = current_execution.set(e)
        try:
            async with answer_files.Workspace(self, current_ticket.get()) as workspace:
                await self._execute(r, workspace)
        finally:
            current_execution.reset(token)

    async def _execute(self, r, workspace):
        i, b = r["id"], r["branch_id"]
        status = "completed"
        run = None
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
                    execution = r.get("_timeline")
                    if execution:
                        execution.move("starting")

                    def start(d):
                        d.update("runs", i, status="running", seq=r["seq"])
                        timeline_store.checkpoint(d, r)

                    await self.db.transact(start)
                    self.status(r)
                async with clock.watch(clock.IDLE, "RUN_IDLE_TIMEOUT") as run:
                    if execution and r["harness_id"] != "fake":
                        await timeline.directory(execution)
                    await self.prompt(r)
                    await timeline.drain(execution)
                    async with clock.watch(
                        clock.IO_IDLE, "DELIVERY_FAILED", dependent=True
                    ):
                        await workspace.collect(r)
        except asyncio.CancelledError:
            status = "cancelled"
        except Exception as exc:  # noqa: BLE001 - sanitize errors at the job boundary
            status = "failed"
            if isinstance(exc, Fault):
                r["error_code"] = exc.code
                logger.warning(
                    "Run failed run_id=%s branch_id=%s code=%s%s",
                    i,
                    b,
                    exc.code,
                    " limits_hit=" + ",".join(sorted(run.resources.limits_hit))
                    if run and run.resources.limits_hit
                    else "",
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
            elif r["error_code"] == "HARNESS_CANCELLED":
                status = "cancelled"
                r["error_code"] = None
        finally:
            self.broker.revoke_run(i)
        r["finishing"] = True
        if execution := r.get("_timeline"):
            if execution.trace and not execution.trace.closed:
                execution.trace.finish()
            for task in execution.media.values():
                if not task.done():
                    task.cancel()
            await timeline.drain(execution)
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
            if execution and execution.trace:
                r["development_summary"] = execution.trace.persistent_summary()
            final: dict = dict(r, status=status)
            final["remaining_percent"] = (
                sessions.context.get(b, {}).get("remaining_percent")
                if sessions
                else None
            )
            self.tick(final)
            viewed = status == "completed" and self.is_viewed(b)
            try:
                await self.db.transact(cmd.finish, final, viewed)
            except STORAGE_FAILURE:
                # Check the same run under the scheduler lock. Only the SQLite
                # write may be retried. Never call the provider a second time.
                def settle(d):
                    saved = d.get("runs", i)
                    if saved["status"] in ("queued", "running", "cancelling"):
                        cmd.finish(d, final, viewed)
                    else:
                        final.update(saved)

                await self.db.transact(settle)
            if ticket := self.tickets.get(i):
                if (
                    status == "completed"
                    and self.history
                    and ticket.native.completed
                    and ticket.valid()
                ):
                    self.history.retain(
                        position_scope(ticket.grant, ticket.targets[0]),
                        b,
                        r["planned_id"],
                        ticket.native.completed,
                        ticket.native.state,
                    )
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
        who = current_principal.get()
        assert who
        require(
            who.role != "demo" or self.demo_control(who, i), "PERMISSION_DENIED", 403
        )
        provider = None
        self.broker.revoke_run(i)
        async with self.db.lock:
            r = self.runs.get(i)
            if not r:
                r, changed = await self.db.transact(cmd.late_cancel, i, seq)
                if changed:
                    if self.history:
                        self.history.forget(r["branch_id"], r["planned_id"])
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

                def cancel_run(d):
                    cmd.followups.pause(d, r["branch_id"], "cancelled")
                    d.update(
                        "runs",
                        i,
                        cancelled_by_user=1,
                        seq=r["seq"],
                        status=r["status"],
                        partial_text=r["partial_text"],
                        updated_at=r["updated_at"],
                    )

                    timeline_store.checkpoint(d, r)

                await self.db.transact(cancel_run)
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
            if self.history:
                for branch in ids:
                    self.history.forget(branch)
        await self.store.gc_pending_blobs(self.db)
        self.changed(t, revision)

    def isolate(self, branches, upload_ids, remove):
        """Detach old handles under db.lock. Never release a replacement session."""
        self.followups.detach(branches)
        for side in list(self.side_runs.values()):
            if side.branch in branches:
                side.stop()
        if self.on_revoke:
            self.on_revoke(branches=branches)
        for ids in self.listeners.values():
            ids.difference_update(branches)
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
            self.followups.close()
            tasks = [*self.jobs.values(), *(job for _, job in self.preparing.values())]
            tasks.extend(self.title_tasks.values())
            tasks.extend(side.ticket.handle for side in self.side_runs.values())
            tasks.extend(self.followups.workers.values())
            tasks.extend(self.followups.deliveries.values())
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
