"""One durable FIFO per branch. Only the head can become an execution ticket."""

from __future__ import annotations

import asyncio
import json
import logging
from contextvars import Context
from dataclasses import dataclass

import commands
import drafts
import path_spans
import records
from db import Fault, current_principal, now, remote_request, require, task_check, uid
from development import bindings
from harness_plugins.preferences import approval_mode
from identity.common import is_remote
from identity.security import RateLimit
from maintenance import preferences
from session_messaging import store as links
from workspaces.tasks import Grant, Target, Ticket, current_ticket

from . import storage

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Permit:
    grant: Grant
    target: Target
    approval: str
    initiator: str | None
    auxiliary: tuple[Target, ...]


def principal():
    actor = current_principal.get()
    if actor is None:
        raise Fault("SESSION_INVALID", 401)
    return actor


def receipt(d, request):
    r = d.one("SELECT * FROM queue_receipts WHERE request_id=?", request)
    result = json.loads(r["receipt_json"])
    item = r["item_id"]
    rid = r["result_run_id"]
    row = d.rows("SELECT * FROM queue_items WHERE id=?", item)
    run = d.rows("SELECT * FROM runs WHERE id=?", rid)
    b = (
        row[0]["branch_id"]
        if row
        else run[0]["branch_id"]
        if run
        else result["branch_id"]
    )
    node = d.get("branches", b)
    records.require_tree(d, node["tree_id"])
    progress = {
        "state": row[0]["state"]
        if row and r["outcome"] in ("waiting", "preparing", "steering")
        else r["outcome"],
        "item_id": item,
        "current_branch_id": b,
        "run_id": rid,
        "answer_version_id": run[0]["answer_version_id"] if run else None,
        "preparation_request_id": row[0]["preparation_request_id"] if row else None,
        "reason": node["queue_paused_reason"],
    }
    return {"status": "accepted", "receipt": result, "progress": progress}


class Followups:
    def __init__(self, jobs):
        self.jobs = jobs
        self.permits: dict[str, Permit] = {}
        self.locations: dict[str, str] = {}
        self.workers = {}
        self.waiting = set()
        self.channels = {}
        self.deliveries = {}

    @property
    def busy(self):
        return bool(self.workers or self.waiting or self.deliveries)

    def close(self):
        self.permits.clear()
        self.locations.clear()
        self.waiting.clear()

    def forget(self, item):
        self.permits.pop(item, None)
        self.locations.pop(item, None)

    def detach(self, branches):
        for item, b in list(self.locations.items()):
            if b in branches:
                self.forget(item)
        self.waiting.difference_update(branches)

    def register(self, b, permits):
        self.permits.update(permits)
        self.locations.update(dict.fromkeys(permits, b))

    def revoke(self, event):
        affected = set()
        for item, p in list(self.permits.items()):
            if (
                event.user_id
                and event.user_id != p.grant.user_id
                and not (
                    p.grant.role == "demo"
                    and event.connection_id
                    and self.jobs.demo.uses(event.user_id)
                )
            ):
                continue
            if p.target.matches(event):
                b = self.locations[item]
                self.forget(item)
                affected.add(b)
        self.waiting.difference_update(affected)
        if affected:
            jobs = self.jobs
            jobs.authority.retire(
                jobs, jobs.db.call(self.pause_revoked, affected), self.check_scope
            )

    def pause_revoked(self, d, branches):
        for b in branches:
            if any(x["id"] not in self.permits for x in storage.pending(d, b)):
                storage.pause(d, b, "revoked")

    def accepting(self, rid):
        r = self.jobs.runs.get(rid)
        return bool(
            r
            and rid in self.channels
            and rid not in self.jobs.pending
            and not r.get("finishing")
            and r["status"] == "running"
            and not r.get("compression")
            and rid not in self.deliveries
            and self.channels[rid].enabled
            and self.channels[rid].ready()
        )

    def controls(self, row, permit=None):
        actor = principal()
        p = permit or self.permits.get(row["id"])
        return (
            actor.role != "demo"
            or row["state"] == "withdrawn"
            or (not p and row["state"] in ("waiting", "uncertain"))
            or bool(p and p.initiator == actor.session_id)
        )

    def unavailable(self, row, run, choice, permit=None):
        p = permit or self.permits.get(row["id"])
        if row["state"] != "waiting" or not run or not self.controls(row, p):
            return "not_active"
        rid = run["id"]
        ticket = self.jobs.tickets.get(rid)
        if not ticket or not p or ticket.initiator != p.initiator:
            return "not_active"
        if (
            p.target != ticket.targets[0]
            or p.approval != ticket.approval_mode
            or any(
                choice[k] != run[k]
                for k in ("model", "effort", "response_verbosity", "harness_id")
            )
            or bool(choice["search"]) != bool(run["search_enabled"])
        ):
            return "different_target"
        window = self.channels.get(rid)
        if window and row["id"] in window.rejected:
            return window.rejected[row["id"]]
        if not self.accepting(rid):
            return "unavailable"
        return None

    def try_steer(self, d, node, rows, row, run, permit=None):
        # A newly admitted item has a permit only inside this transaction.
        if not run or node["queue_paused_reason"] or any(
            x["state"] != "waiting" for x in rows
        ):
            return False
        choice = json.loads(row["choice_json"])
        if self.unavailable(row, run, choice, permit):
            return False
        for ref in choice.get("references", []):
            links.grant(d, node["id"], ref)
        d.update(
            "queue_items",
            row["id"],
            state="steering",
            target_run_id=run["id"],
            updated_at=now(),
        )
        return True

    def snapshot(self, d, b):
        node = d.get("branches", b)
        records.require_tree(d, node["tree_id"])
        active = records.active(d, b)
        rows = d.rows(
            "SELECT * FROM queue_items WHERE branch_id=? AND state!='guided' ORDER BY position,created_at",
            b,
        )
        files = storage.files(d, [r["id"] for r in rows])
        items = []
        withdrawn = []
        blocked = node["queue_paused_reason"] or any(
            r["state"] in ("uncertain", "steering") for r in rows
        )
        for row in rows:
            choice = json.loads(row["choice_json"])
            item = row["id"]
            reason = self.unavailable(row, active[0] if active else None, choice)
            if not reason and blocked:
                reason = "unavailable"
            control = self.controls(row)
            dest = withdrawn if row["state"] == "withdrawn" else items
            dest.append(
                dict(
                    item_id=item,
                    **path_spans.fields(row),
                    question_files=files[item],
                    can_control=control,
                    can_withdraw=control and row["state"] == "waiting",
                    can_steer=not reason,
                    steer_unavailable_reason=reason,
                    **{
                        k: row[k]
                        for k in (
                            "position",
                            "state",
                            "question",
                            "target_run_id",
                            "preparation_request_id",
                        )
                    },
                    **{
                        k: choice[k]
                        for k in ("harness_id", "model", "effort", "response_verbosity")
                    },
                )
            )
        return {
            "library_id": d.value("SELECT library_id FROM catalog_state"),
            "branch_id": b,
            "queue_revision": node["queue_revision"],
            "items": items,
            "withdrawn": withdrawn,
            "after_run_id": node["queue_after_run_id"],
            "tip_version_id": node["active_tip_id"],
            "paused": bool(node["queue_paused_reason"]),
            "reason": node["queue_paused_reason"],
        }

    def permit(self, d, node, choice):
        jobs = self.jobs
        grant = jobs.authority.grant(jobs, d)
        dev = bindings.snapshot(d, node, choice, "questions", node["id"])
        if dev and choice["model"] != bindings.DEFAULT:
            dev.pop("native_model", None)
        target = jobs.authority.target(
            jobs,
            choice["harness_id"],
            choice["model"],
            "answer",
            search=choice["search"],
            development=json.dumps(dev) if dev else None,
        )
        auxiliary = []
        for name, purpose in (("title_config", "title"), ("branch_summary", "summary")):
            if config := choice.get(name):
                try:
                    auxiliary.append(
                        jobs.authority.target(
                            jobs, config["harness_id"], config["model"], purpose
                        )
                    )
                except Fault:
                    # Naming is optional. An unavailable summary must fail only if later required.
                    pass
        actor = principal()
        return Permit(
            grant,
            target,
            choice["approval"],
            actor.session_id if actor.role == "demo" else None,
            tuple(auxiliary),
        )

    def add(self, d, node, data, item, rows, run):
        b = node["id"]
        jobs = self.jobs
        expected = data["expected_run_id"]
        tip = node["active_tip_id"]
        if run:
            require(
                run["id"] == expected
                and run["status"] != "cancelling"
                and data["tip_version_id"] == tip,
                "RUN_CHANGED",
            )
        elif expected:
            prev = d.get("runs", expected)
            require(
                prev["branch_id"] == b
                and records.visible(prev) == "completed"
                and prev["answer_version_id"] == tip
                and prev["previous_tip"] == data["tip_version_id"]
                and d.value(
                    "SELECT id FROM runs WHERE branch_id=? ORDER BY rowid DESC LIMIT 1",
                    b,
                )
                == expected,
                "RUN_CHANGED",
            )
        else:
            require(rows and data["tip_version_id"] == tip, "QUEUE_CHANGED")
        h = data["harness_id"]
        model = data["model"]
        require(node["harness_id"] and model, "MODEL_UNAVAILABLE", 422)
        prefs = preferences(d)
        provider = jobs.resolve(h, development=bool(data.get("development_id")))
        jobs.check_visible(provider, prefs, model)
        provider.validate(model, data["effort"])
        draft = commands._extract_draft_tuple(data)
        require(draft, "DRAFT_CONFLICT")
        assert draft
        did, rev, ids, focused = draft
        original = drafts.validate_submission_draft(
            d,
            branch_id=b,
            kind="question",
            draft_id=did,
            draft_revision=rev,
            attachment_ids=ids,
            focus_attachment_ids=focused,
        )
        require(
            original["question"].strip() == data["question"].strip()
            and set(focused) == set(drafts._focus_ids(d, did))
            and (original["harness_id"] or node["harness_id"]) == h
            and (
                not original["harness_id"]
                or (original["model"], original["effort"]) == (model, data["effort"])
            ),
            "DRAFT_CONFLICT",
        )
        counts = [
            p
            for manager in jobs.authority.workspaces
            for p in manager.followups.permits.values()
            if p.target.harness_id == h
        ]
        pool = jobs.authority.pool(h)
        if (
            sum(p.grant.user_id == jobs.owner_id for p in counts)
            + max(0, pool.claims[jobs.owner_id] - pool.active[jobs.owner_id])
            >= jobs.cfg.queue_user_waiting
            or len(counts) + max(0, pool.claims.total() - pool.capacity)
            >= jobs.cfg.queue_total_waiting
        ):
            raise RateLimit()
        choice = {
            "references": links.selected(d, b, data.get("references"), jobs.network),
            "harness_id": h,
            "model": model,
            "effort": data["effort"],
            "development_id": data.get("development_id"),
            "response_verbosity": data.get("response_verbosity")
            or prefs["response_verbosity"],
            "search": bool(prefs["search_enabled"] and provider.supports_search(model)),
            "approval": approval_mode(d, principal()),
            "title_config": prefs["title_config"],
            "branch_summary": prefs["branch_summary"],
            "previous_default": prefs["harness_preferences"].get(h, {}).get("default"),
        }
        permit = self.permit(d, node, choice)
        d.insert(
            "queue_items",
            id=item,
            branch_id=b,
            state="waiting",
            question=data["question"],
            path_spans=path_spans.encode(data["question"], data.get("path_spans", [])),
            source_tip_id=tip,
            position=(rows[-1]["position"] if rows else 0) + 1,
            choice_json=storage.SavedChoice.model_validate(choice).model_dump_json(),
            created_at=now(),
            updated_at=now(),
        )
        storage.move_draft(d, item, data)
        if not rows:
            d.update("branches", b, queue_after_run_id=expected, queue_tip_id=tip)
        return permit

    def renew(self, d, node, rows):
        result = {}
        for row in rows:
            require(row["state"] == "waiting", "QUEUE_CHANGED")
            item = row["id"]
            if item in self.permits:
                continue
            choice = json.loads(row["choice_json"])
            # Explicit continuation can recreate authority after a restart.
            require(principal().role != "demo", "PERMISSION_DENIED", 403)
            require(
                choice["approval"] == approval_mode(d, principal()),
                "PERMISSION_DENIED",
                403,
            )
            result[item] = self.permit(d, node, choice)
        return result

    async def command(self, b, op, body, key, item=None):
        self.jobs.check_actor()
        data = body.model_dump()
        digest = commands._canonical_payload(op, b, dict(data, item_id=item))
        additions = {}

        def mutate(d):
            nonlocal item
            old = d.rows("SELECT * FROM requests WHERE key=?", key)
            if old:
                require(old[0]["error_code"] != "OPERATION_CLOSED", "OPERATION_CLOSED")
                require(old[0]["payload_hash"] == digest, "KEY_CONFLICT")
                return receipt(d, old[0]["id"])["receipt"], False
            req = uid()
            node = d.get("branches", b)
            records.require_tree(d, node["tree_id"])
            require(node["queue_revision"] == body.queue_revision, "QUEUE_CHANGED")
            rows = storage.pending(d, b)
            active = records.active(d, b)
            run = active[0] if active else None
            fields = {}
            if op == "queue_add":
                item = uid()
                additions[item] = self.add(d, node, data, item, rows, run)
                state = "waiting"
                if body.prefer_steer and run and self.try_steer(
                    d, node, rows, d.get("queue_items", item), run, additions[item]
                ):
                    fields["target_run_id"] = run["id"]
                    state = "steering"
            elif op == "queue_resume":
                require(
                    rows
                    and not run
                    and node["queue_paused_reason"]
                    and body.tip_version_id == node["active_tip_id"]
                    and node["queue_after_run_id"] == body.after_run_id,
                    "QUEUE_CHANGED",
                )
                require(
                    self.controls(rows[0]) or principal().role != "demo",
                    "PERMISSION_DENIED",
                    403,
                )
                additions.update(self.renew(d, node, rows))
                d.update(
                    "branches",
                    b,
                    queue_tip_id=node["active_tip_id"],
                    queue_paused_reason=None,
                )
                state = "resumed"
            else:
                row = d.get("queue_items", item)
                require(row["branch_id"] == b, "NOT_FOUND", 404)
                require(self.controls(row), "PERMISSION_DENIED", 403)
                if op == "queue_steer":
                    require(run and run["id"] == body.expected_run_id, "RUN_CHANGED")
                    require(
                        self.try_steer(d, node, rows, row, run),
                        "GUIDANCE_UNAVAILABLE",
                    )
                    fields["target_run_id"] = body.expected_run_id
                    state = "steering"
                else:
                    expected = {
                        "queue_withdraw": "waiting",
                        "queue_restore": "withdrawn",
                        "queue_resolve": "uncertain",
                    }[op]
                    require(row["state"] == expected, "QUEUE_CHANGED")
                    fields = storage.restore(
                        d,
                        row,
                        if_empty=op == "queue_restore"
                        or (
                            data.get("decision") != "skip"
                            and data.get("restore_if_empty", False)
                        ),
                    )
                    state = "restored" if fields else "withdrawn"
                    if op == "queue_resolve" and body.decision == "skip":
                        state = "skipped"
                        if node["queue_paused_reason"] == "uncertain":
                            d.update("branches", b, queue_paused_reason=None)
                    storage.outcome(d, item, state)
            revision = storage.changed(d, b)
            result = dict(
                operation=op,
                branch_id=b,
                request_id=req,
                queue_revision=revision,
                item_id=item,
                **fields,
            )
            d.insert(
                "requests",
                id=req,
                key=key,
                operation=op,
                parent_id=b,
                payload_hash=digest,
                state="ready",
                created_at=now(),
            )
            d.insert(
                "queue_receipts",
                request_id=req,
                item_id=item,
                outcome=state,
                receipt_json=json.dumps(result),
                updated_at=now(),
            )
            return result, True

        async with self.jobs.gate, self.jobs.db.lock:
            task = asyncio.create_task(self.jobs.db.transact(mutate))
            interrupted = False
            while not task.done():
                try:
                    await asyncio.shield(task)
                except asyncio.CancelledError:
                    interrupted = True
            result, fresh = task.result()
            if fresh:
                self.register(b, additions)
                if target := result.get("target_run_id"):
                    self.start_delivery(b, item, result["request_id"], target)
                elif op != "queue_add" and item:
                    self.forget(item)
                self.wake(b)
            if interrupted:
                raise asyncio.CancelledError
            return result

    def capacity_available(self):
        for b in tuple(self.waiting):
            self.wake(b)

    def wake(self, b):
        self.waiting.discard(b)
        if self.jobs.stopping or b in self.workers or b not in self.locations.values():
            return
        ctx = Context()
        ctx.run(task_check.set, self.check_scope)
        self.workers[b] = asyncio.create_task(self.drive(b), context=ctx)

    def check_scope(self):
        w = self.jobs.authority.workspaces.get(self.jobs)
        require(
            w
            and not w.restoring
            and not self.jobs.stopping
            and w.owner == self.jobs.owner_id,
            "LIBRARY_CHANGED",
        )

    async def drive(self, b):
        jobs = self.jobs
        ticket = None

        def take(d):
            nonlocal ticket
            if b not in self.locations.values() or records.active(d, b):
                return
            rows = storage.pending(d, b)
            if not rows or any(r["state"] != "waiting" for r in rows):
                return
            node = d.get("branches", b)
            if node["queue_paused_reason"]:
                return
            tree = records.require_tree(d, node["tree_id"])
            row = rows[0]
            item = row["id"]
            permit = self.permits.get(item)
            require(
                permit
                and permit.grant.library_id
                == d.value("SELECT library_id FROM catalog_state"),
                "PERMISSION_DENIED",
                403,
            )
            assert permit is not None
            require(node["active_tip_id"] == node["queue_tip_id"], "REVISION_CONFLICT")
            choice = json.loads(row["choice_json"])
            op = (
                "children"
                if choice["harness_id"] != node["harness_id"]
                else "questions"
            )
            data = {
                k: choice[k]
                for k in (
                    "harness_id",
                    "model",
                    "effort",
                    "response_verbosity",
                    "development_id",
                )
            }
            data.update(
                **path_spans.fields(row),
                question=row["question"],
                _queue=item,
                _targets=choice.get("references"),
            )
            if op == "children":
                require(node["active_tip_id"], "INVALID_ANCHOR")
                data.update(
                    origin="harness_switch",
                    title="",
                    revision=tree["revision"],
                    anchor={
                        "kind": "answer",
                        "message_version_id": node["active_tip_id"],
                    },
                )
            else:
                data["tip_version_id"] = node["active_tip_id"]
            bound = Ticket(
                jobs.authority,
                jobs,
                permit.grant,
                item,
                (permit.target,),
                ephemeral=True,
            )
            token = current_ticket.set(bound)
            remote = remote_request.set(is_remote(permit.grant.entry))
            key = uid()
            try:
                bound.check()
                result, work = commands.admit(d, jobs, op, b, data, key)
            finally:
                current_ticket.reset(token)
                remote_request.reset(remote)
                bound.close()
            ticket = jobs.authority.claim(jobs, d, key, permit=permit)
            if op == "children":
                storage.outcome(d, item, "preparing", req=result["request_id"])
                storage.changed(d, b)
            return item, op, result, work

        try:
            async with jobs.gate, jobs.db.lock:
                try:
                    work = await jobs.db.transact(take)
                    if work:
                        item, op, result, payload = work
                        jobs.start_work(op, result, payload, ticket)
                        if op == "questions":
                            self.forget(item)
                except RateLimit:
                    if ticket:
                        ticket.close()
                    self.waiting.add(b)
                except Exception as exc:  # noqa: BLE001 - isolate queue errors from other branches
                    if ticket:
                        ticket.close()
                    if jobs.stopping:
                        return
                    if not isinstance(exc, Fault):
                        log.error("Queue dispatch failed (%s)", type(exc).__name__)
                    await jobs.db.transact(
                        storage.pause,
                        b,
                        exc.code if isinstance(exc, Fault) else "QUEUE_FAILED",
                    )
        finally:
            self.workers.pop(b, None)

    def transferred(self, source, dest, item):
        self.forget(item)
        for key, b in self.locations.items():
            if b == source:
                self.locations[key] = dest

    def start_delivery(self, b, item, request, rid):
        from .guidance import deliver

        window = self.channels.get(rid)
        if not window:
            from .guidance import settle

            jobs = self.jobs

            async def release():
                await jobs.db.call(settle, b, item, request, rid, "not_sent")
                self.wake(b)

            jobs.authority.retire(jobs, release(), self.check_scope)
            return
        task = asyncio.create_task(
            deliver(self, b, item, request, rid, window), context=window.context.copy()
        )
        self.deliveries[rid] = task

        def finished(done):
            # A task cancelled before its first await never enters deliver's
            # finally. The run's terminal transaction settles the durable row.
            if self.deliveries.get(rid) is done:
                self.deliveries.pop(rid, None)

        task.add_done_callback(finished, context=Context())
