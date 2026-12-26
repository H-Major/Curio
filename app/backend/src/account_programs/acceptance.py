"""Durable acceptance batches. Only ephemeral actors and matching handles stay in memory."""

import asyncio
import json
import platform
import secrets
from contextlib import AsyncExitStack, suppress
from dataclasses import dataclass

from db import Fault, execution_context, file_io, require, uid
from harness_plugins.registry import BUILTINS
from harness_versions import metadata as md
from identity.common import audit, policy

from . import acceptance_parts, acceptance_target, helpers, local_copy, maintenance
from .compatibility import interval
from .execution import Combo
from .ledger import machine, owner
from .models import HARNESSES
from .publication import Publications
from .receipts import CASES, SUITE, evidence
from .workers import binding

ACTIVE = ("queued", "discovering", "verifying", "testing", "cleaning", "needs_choice")
CONFLICT = "STATE_CONFLICT"


@dataclass(frozen=True)
class Request:
    current: bool
    version: str | None
    adapter: str | None
    versions: dict[str, str] | None
    choice: str | None = None
    download: bool = False
    previous: acceptance_parts.Plan | None = None


class Acceptance(Publications):
    async def start(self):
        async with self.auth.store.gate:
            with self.auth.store.transaction() as db:
                db.execute(
                    "UPDATE hq_items SET stage='interrupted' WHERE stage IN ('queued','discovering','verifying','testing','cleaning','needs_choice')"
                )
                db.execute(
                    "UPDATE hq_jobs SET state='interrupted',revision=revision+1,updated_at=? WHERE state='running'",
                    (self.now,),
                )
                db.execute(
                    "DELETE FROM hq_requests WHERE created_at<? AND kind NOT IN ('publications','resumptions')",
                    (self.now - 90 * 86400,),
                )
        await self.load_heads()
        await self.version_sync.start()

    async def close(self):
        tasks = list(self.work.values()) + list(self.pending)
        if self.version_sync.task:
            tasks.append(self.version_sync.task)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await self.workers.aclose()

    def summary(self, h):
        p = self.programs.current.get(h)
        key, sources, reason = self.decision(p)
        item = self.db.execute(
            """SELECT i.* FROM hq_items i JOIN hq_jobs j ON j.id=i.job_id
            WHERE harness_id=? ORDER BY j.created_at DESC,j.rowid DESC LIMIT 1""",
            (h,),
        ).fetchone()
        if item and key and key == item["execution_id"] and reason == "unqualified":
            reason = item["reason"] or item["stage"]
        spec = BUILTINS.require(h)
        components = acceptance_parts.summary(self, spec)
        primary = next((c for c in components if c["id"] == spec.program.entry), None)
        bounds = None if primary else interval(self, h, machine(), p)
        return {
            "components": components,
            "repository_sync": self.version_sync.config is not None,
            "current_version": p.version if p else None,
            "adapter_version": p.acp_version if p else None,
            "paired": BUILTINS.require(h).program.paired,
            "min_version": primary["min_version"]
            if primary
            else bounds.lower
            if bounds
            else None,
            "max_version": primary["max_version"]
            if primary
            else bounds.upper
            if bounds
            else None,
            "reason": reason,
            "execution_id": key,
            "sources": sources,
            "actions": ["detect"] + (["resume"] if reason == "resume_required" else []),
            "job_id": item["job_id"] if item else None,
            "active_job_ids": [
                row[0]
                for row in self.db.execute(
                    "SELECT id FROM hq_jobs WHERE state='running' ORDER BY rowid"
                )
            ],
            "resume_required": reason == "resume_required",
        }

    async def prepare(self, actor, id):
        try:
            maintenance.check(self.auth, actor)
            if self.resolver.suspended and not self.pending - {asyncio.current_task()}:
                await self.load_heads()
            maintenance.check(self.auth, actor)
            result = await self.environment(inspect=True)
            state = result["state"]
        except asyncio.CancelledError:
            state = "missing"
        except helpers.FAILURES:
            state = "failed"
        async with self.auth.store.gate:
            with self.auth.store.transaction() as db:
                db.execute(
                    "UPDATE hq_instance SET state=?,updated_at=? WHERE operation_id=?",
                    (state, self.now, id),
                )
                audit(db, actor, self.now, "hq.environment", target=id, result=state)

    def begin_prepare(self, actor, id):
        if not self.programs.closed:
            self.preparing = asyncio.create_task(
                self.prepare(actor, id), context=execution_context()
            )
            self.pending.add(self.preparing)
            self.preparing.add_done_callback(self.pending.discard)

    async def ensure_identity(self):
        if not self.trust and not self.resolver.suspended and machine():
            with suppress(*helpers.FAILURES):
                await self.workers.initialize(self.instance)

    async def environment(self, *, inspect=False):
        from isolation.process import installed

        missing = []
        state = "ready"
        if not inspect and self.preparing and not self.preparing.done():
            state = "preparing"
        elif not machine():
            state = "unsupported"
        else:
            if policy(self.db)["sandbox_mode"] != "auto":
                missing.append("sandbox_off")
            if not installed():
                missing.append("sandbox")
            await self.ensure_identity()
            if self.resolver.suspended:
                missing.append("reconciling")
            statuses = await asyncio.gather(
                *(self.workers.call(role, "status") for role in binding.ROLES),
                return_exceptions=True,
            )
            for role, status in zip(binding.ROLES, statuses):
                if not isinstance(status, dict):
                    missing.append(role)
                    continue
                if status.get("dirty"):
                    missing.append("cleanup")
                if (
                    status.get("machine") != machine()
                    or status.get("suite") != SUITE
                    or not status.get("ready")
                ):
                    missing.append(role)
            if missing:
                state = "cleanup_required" if "cleanup" in missing else "missing"
        return {
            "machine": machine(),
            "arch": platform.machine(),
            "state": state,
            "missing": missing,
            "actions": ["cancel"]
            if state == "preparing"
            else ["cleanup"]
            if state == "cleanup_required"
            else ["prepare"]
            if missing
            else [],
            "operation_id": self.one("SELECT operation_id FROM hq_instance")[0],
        }

    def job(self, id):
        row = self.one(
            "SELECT id,revision,state,created_at,updated_at FROM hq_jobs WHERE id=?", id
        )
        items = []
        for item in self.db.execute(
            "SELECT * FROM hq_items WHERE job_id=? ORDER BY rowid", (id,)
        ):
            entry = {
                k: item[k]
                for k in (
                    "id",
                    "harness_id",
                    "stage",
                    "report_id",
                    "reason",
                    "execution_id",
                )
            }
            pending = self.choices.get(item["candidate_ref"])
            candidates = (
                [pending[3]]
                if pending and pending[0] > self.now and item["stage"] == "needs_choice"
                else []
            )
            items.append(
                dict(
                    **entry,
                    candidate_id=item["candidate_ref"],
                    candidates=candidates,
                    progress={
                        "completed": item["progress"],
                        "total": len(CASES),
                        "downloaded": self.downloaded.get(item["work_key"])
                        if item["stage"] == "verifying"
                        else None,
                    },
                    actions=[]
                    if item["stage"] == "cleaning"
                    else ["cancel"]
                    if item["stage"] in ACTIVE
                    else ["retry"],
                )
            )
        return dict(row, items=items)

    def create(self, scope, body):
        targets = (
            HARNESSES if body.targets == "all" else [t.harness_id for t in body.targets]
        )
        require(
            len(set(targets)) == len(targets) and set(targets) <= set(HARNESSES),
            "VALIDATION_ERROR",
            422,
        )
        self.choices = {k: v for k, v in self.choices.items() if v[0] > self.now}
        if body.targets != "all":
            for target in body.targets:
                if target.candidate_id:
                    self.handle(scope, target.harness_id, target.candidate_id)
        db = self.db
        require(
            db.execute("SELECT count(*) FROM hq_jobs WHERE state='running'").fetchone()[
                0
            ]
            < 32,
            "RATE_LIMITED",
            429,
        )
        id = uid()
        db.execute(
            "INSERT INTO hq_jobs VALUES(?,?,?,?,?,'running',1,?,?)",
            (id, *owner(scope), self.now, self.now),
        )
        actor = maintenance.actor(scope)
        for h in targets:
            target = (
                None
                if body.targets == "all"
                else next(t for t in body.targets if t.harness_id == h)
            )
            version = target.version if target else None
            adapter = target.adapter_version if target else None
            versions = target.versions if target else None
            spec = BUILTINS.require(h)
            if spec.program.targets and version:
                versions = {spec.program.entry: version}
                if adapter:
                    versions["adapter"] = adapter
            current = (
                versions is None
                and not version
                and (body.force or bool(target and target.candidate_id))
            )
            key = self.decision(self.programs.current.get(h))[0] if current else None
            digest = md.digest(
                [
                    SUITE,
                    h,
                    key,
                    machine(),
                    current,
                    version,
                    adapter,
                    versions,
                    policy(db)["revision"],
                ]
            )
            active = db.execute(
                "SELECT stage,progress FROM hq_items WHERE work_key=? AND stage IN ('queued','verifying','discovering','testing','cleaning')",
                (digest,),
            ).fetchone()
            db.execute(
                "INSERT INTO hq_items(id,job_id,harness_id,stage,work_key,execution_id,progress) VALUES(?,?,?,?,?,?,?)",
                (
                    uid(),
                    id,
                    h,
                    active[0] if active else "queued",
                    digest,
                    key,
                    active[1] if active else 0,
                ),
            )
            if not active:
                asyncio.get_running_loop().call_soon(
                    self.schedule,
                    actor,
                    digest,
                    h,
                    key,
                    Request(current, version, adapter, versions),
                    context=execution_context(),
                )
        return id

    def schedule(self, actor, digest, h, key, request):
        if not self.programs.closed and self.active(digest):
            task = asyncio.create_task(self.run(actor, digest, h, key, request))
            self.work[digest] = task
            task.add_done_callback(lambda _: self.downloaded.pop(digest, None))
            task.add_done_callback(
                lambda task: (
                    self.work.pop(digest, None)
                    if self.work.get(digest) is task
                    else None
                )
            )

    def active(self, digest):
        return self.db.execute(
            "SELECT * FROM hq_items WHERE work_key=? AND stage IN ('queued','verifying','discovering','testing','cleaning')",
            (digest,),
        ).fetchall()

    def update(self, item, stage, reason=None, progress=None, report=None, key=None):
        self.db.execute(
            """UPDATE hq_items SET stage=?,reason=?,progress=coalesce(?,progress),
             report_id=?,execution_id=coalesce(?,execution_id) WHERE id=?""",
            (stage, reason, progress, report, key, item["id"]),
        )
        self.db.execute(
            """UPDATE hq_jobs SET revision=revision+1,updated_at=?,state=CASE WHEN EXISTS(
            SELECT 1 FROM hq_items WHERE job_id=? AND stage IN ('queued','discovering','verifying','testing','cleaning','needs_choice')
            ) THEN 'running' ELSE 'finished' END WHERE id=?""",
            (self.now, item["job_id"], item["job_id"]),
        )

    def choose(self, scope, id, body, rev):
        require(self.job(id)["revision"] == rev, "REVISION_CONFLICT")
        item = self.one(
            "SELECT * FROM hq_items WHERE id=? AND job_id=?", body.item_id, id
        )
        require(item["stage"] == "needs_choice", CONFLICT)
        entry = self.choices.get(body.candidate_id)
        require(
            entry
            and item["candidate_ref"] == body.candidate_id
            and entry[0] > self.now
            and entry[1:3] == (owner(scope), body.item_id),
            CONFLICT,
        )
        assert entry is not None
        missing = bool(entry[3].get("download"))
        require(missing == (body.action in ("download", "recheck")), CONFLICT)
        digest = md.digest([item["work_key"], body.candidate_id, body.action])
        self.db.execute(
            "UPDATE hq_items SET work_key=? WHERE id=?", (digest, item["id"])
        )
        self.update(item, "queued")
        asyncio.get_running_loop().call_soon(
            self.schedule,
            maintenance.actor(scope),
            digest,
            item["harness_id"],
            item["execution_id"],
            Request(
                current=bool(item["execution_id"]),
                version=entry[3]["cli_version"],
                adapter=next(
                    (
                        c["version"]
                        for c in entry[3]["components"]
                        if c.get("role") == "adapter"
                    ),
                    None,
                ),
                versions=entry[4].versions if entry[4] else None,
                choice=None if missing else md.digest(entry[3]),
                download=body.action == "download",
                previous=entry[4],
            ),
            context=execution_context(),
        )

    def cancel(self, id, body, rev):
        require(self.job(id)["revision"] == rev, "REVISION_CONFLICT")
        items = self.db.execute(
            "SELECT * FROM hq_items WHERE job_id=? AND (? IS NULL OR id=?)",
            (id, body.item_id, body.item_id),
        ).fetchall()
        require(items, "NOT_FOUND", 404)
        for item in items:
            if item["stage"] not in ACTIVE:
                continue
            task = self.work.get(item["work_key"])
            if item["stage"] == "cleaning":
                continue
            if (
                task
                and len(self.active(item["work_key"])) == 1
                and item["stage"] in ("verifying", "testing")
            ):
                self.update(item, "cleaning")
                task.cancel()
            else:
                self.update(item, "cancelled")
                if task and not self.active(item["work_key"]):
                    task.cancel()

    async def supervised(self, actor, task, **params):
        """Stop the independent worker even if the session ends during a long download."""
        work = asyncio.create_task(
            self.workers.call("runner", "run", task=task, **params)
        )
        try:
            while not work.done():
                await asyncio.wait({work}, timeout=3)
                maintenance.check(self.auth, actor)
                require(policy(self.db)["sandbox_mode"] == "auto", CONFLICT)
            return work.result()
        except Fault:
            await self.workers.call("runner", "cancel", task=task)
            raise
        finally:
            if not work.done():
                work.cancel()
                await asyncio.gather(work, return_exceptions=True)

    async def ask(self, actor, digest, candidate, plan=None):
        async with maintenance.commit(self.auth, actor):
            for item in self.active(digest):
                token = secrets.token_hex(32)
                self.choices[token] = (
                    self.now + 1800,
                    owner(actor),
                    item["id"],
                    candidate,
                    plan,
                )
                self.db.execute(
                    "UPDATE hq_items SET candidate_ref=? WHERE id=?",
                    (token, item["id"]),
                )
                self.update(
                    item,
                    "needs_choice",
                    "missing_target" if candidate.get("download") else None,
                )

    async def run(self, actor, digest, h, key, request: Request):
        current, version, adapter = request.current, request.version, request.adapter
        choice, download = request.choice, request.download
        plan = None

        async def stage(value, reason=None, progress=None, report=None, receipt=None):
            async with self.auth.store.gate:
                with self.auth.store.transaction() as db:
                    rows = self.active(digest)
                    if not rows:
                        return
                    resolved = key
                    if receipt:
                        maintenance.check(self.auth, actor)
                        require(policy(db)["sandbox_mode"] == "auto", CONFLICT)
                        report = uid()
                        data = receipt["signed"]
                        resolved = md.digest(data["combo"])
                        db.execute(
                            "INSERT INTO hq_reports VALUES(?,?,?,?,?,?,?)",
                            (
                                report,
                                rows[0]["id"],
                                resolved,
                                md.digest(data),
                                json.dumps(receipt),
                                data["created_at"],
                                0,  # s0004 reserves a non-null expires_at column.
                            ),
                        )
                    for item in rows:
                        self.update(item, value, reason, progress, report, resolved)
                    if value not in ACTIVE:
                        audit(
                            db,
                            actor,
                            self.now,
                            "hq.accept",
                            target=h,
                            result=reason or value,
                        )

            if receipt and report and resolved:
                self.remember(receipt["signed"]["combo"])
                if not isinstance(actor, maintenance.LocalAcceptance):
                    self.version_sync.add(report, resolved)

        async def progress(n):
            maintenance.check(self.auth, actor)
            if isinstance(n, dict):
                require(
                    type(n.get("downloaded")) is int and 0 <= n["downloaded"] < 2**53,
                    CONFLICT,
                )
                self.downloaded[digest] = n["downloaded"]
                return
            require(
                type(n) is int
                and 0 <= n <= len(CASES)
                and policy(self.db)["sandbox_mode"] == "auto",
                CONFLICT,
            )
            await stage("testing" if n < len(CASES) else "cleaning", progress=n)

        task = None
        # Queued cancellations are already final. Keep the runner slot until
        # cancellation of a running item has finished cleaning up as well.
        await self.queue.acquire()
        try:
            async with AsyncExitStack() as stack:
                maintenance.check(self.auth, actor)
                await stage("discovering")
                if not machine():
                    return await stage("blocked", "unsupported")
                spec = BUILTINS.require(h)
                plugin = spec.release.acceptance
                if not plugin:
                    return await stage("blocked", "unsupported")
                if isinstance(actor, maintenance.LocalAcceptance):
                    p = actor.program
                    require(
                        current
                        and not download
                        and not choice
                        and not request.versions
                        and p.harness_id == h
                        and self.decision(p)[0] == key == actor.key,
                        CONFLICT,
                    )
                    await actor.verify()
                    version, adapter = p.version, p.acp_version
                elif current:
                    if not key:
                        return await stage("blocked", "no_current")
                    p = await self.programs.verify(h)
                    if not p or self.decision(p)[0] != key:
                        return await stage("blocked", "file_mismatch")
                    version, adapter = p.version, p.acp_version
                elif spec.program.targets:
                    env = await self.environment()
                    if "sandbox_off" in env["missing"]:
                        return await stage("blocked", "sandbox_off")
                    if env["state"] != "ready":
                        return await stage("blocked", "environment_missing")
                    plan = await acceptance_parts.plan(
                        self, actor, spec, request.versions
                    )
                    if request.versions is None and await plan.tested(self, spec):
                        return await stage("unchanged", "joint_tested")
                    if plan.missing and (
                        not download or not plan.permits_download(request.previous)
                    ):
                        return await self.ask(actor, digest, plan.choice(spec), plan)
                    if download and not plan.permits_download(request.previous):
                        return await stage("blocked", "file_mismatch")
                    p = None
                    version = plan.versions[spec.program.entry]
                else:
                    if version is None:
                        await self.ensure_identity()
                        if not self.trust:
                            return await stage("blocked", "environment_missing")
                        latest = await self.workers.call("runner", "latest", harness=h)
                        version, adapter = plugin.select(
                            latest["version"],
                            latest.get("adapter_version"),
                            spec.program.paired,
                        )
                        if not version or (spec.program.paired and not adapter):
                            return await stage("failed", "source_unavailable")
                    maintenance.check(self.auth, actor)
                    if policy(self.db)["sandbox_mode"] != "auto":
                        return await stage("blocked", "sandbox_off")
                    try:
                        p = await acceptance_target.find(
                            self.programs, h, version, adapter, stack, actor
                        )
                    except Fault as exc:
                        if exc.code == "PROGRAM_CHANGED":
                            return await stage("blocked", "file_mismatch")
                        raise
                    if p:
                        version, adapter = p.version, p.acp_version
                        key = self.decision(p)[0]
                        if not key or (choice and choice != key):
                            return await stage("blocked", "file_mismatch")
                    if not choice and acceptance_target.in_range(
                        self, h, machine(), version, adapter, p
                    ):
                        return await stage("unchanged", "in_range")
                    if not p and not download:
                        if choice:
                            return await stage("blocked", "file_mismatch")
                        return await self.ask(
                            actor,
                            digest,
                            {
                                "download": True,
                                "cli_version": version,
                                "components": [{"role": "adapter", "version": adapter}]
                                if adapter
                                else [],
                            },
                        )
                selected = p is not None and p is self.programs.current.get(h)
                local = local_copy.description(p, machine()) if p else None

                def matches(value):
                    return (
                        value.harness_id == h
                        and value.machine == machine()
                        and (not version or value.cli_version == version)
                        and (
                            not adapter
                            or any(
                                c.role == "adapter" and c.version == adapter
                                for c in value.components
                            )
                        )
                        and (
                            not (choice or key)
                            or md.digest(value.model_dump()) == (choice or key)
                        )
                    )

                env = await self.environment()
                if env["state"] != "ready":
                    return await stage(
                        "blocked",
                        "cleanup_failed"
                        if env["state"] == "cleanup_required"
                        else "environment_missing",
                    )
                maintenance.check(self.auth, actor)
                await stage("verifying")
                task, nonce = uid(), secrets.token_hex(32)
                deadline = int(self.now) + 1800
                # Retry a partial download once under the same deadline. A
                # failed suite, missing release or ambiguous response is final.
                retried = False
                while True:
                    try:
                        response = await self.supervised(
                            actor,
                            task,
                            nonce=nonce,
                            deadline=deadline,
                            harness=h,
                            version=version,
                            adapter_version=adapter,
                            expected=choice or key,
                            confirmed=current or download or choice is not None,
                            local=local,
                            copy_program=p,
                            parts={
                                "versions": plan.versions,
                                "local": plan.hashes,
                                "download": plan.missing,
                            }
                            if plan
                            else None,
                            copy_files={k: f.path for k, f in plan.local.items()}
                            if plan
                            else None,
                            allow_download=download and bool(plan.missing)
                            if plan
                            else download and not p,
                            skip=None,
                            suite=SUITE,
                            progress=progress,
                        )
                        break
                    except helpers.Rejected as error:
                        if (
                            retried
                            or plan is not None
                            or str(error) != "source_unavailable"
                            or not self.downloaded.get(digest)
                            or self.now >= deadline
                        ):
                            raise
                        maintenance.check(self.auth, actor)
                        require(policy(self.db)["sandbox_mode"] == "auto", CONFLICT)
                        self.downloaded.pop(digest, None)
                        retried = True
                        task, nonce = uid(), secrets.token_hex(32)
                if "choice" in response:
                    if isinstance(actor, maintenance.LocalAcceptance):
                        return await stage("blocked", "unsupported")
                    value = Combo.model_validate(response["choice"])
                    if choice or not matches(value):
                        return await stage("failed", "file_mismatch")
                    return await self.ask(actor, digest, value.model_dump())
                if isinstance(actor, maintenance.LocalAcceptance):
                    await actor.verify()
                if selected and await self.programs.verify(h) != p:
                    return await stage("failed", "file_mismatch")
                if not self.trust:
                    raise ValueError("missing trust")
                result = evidence(response, self.trust.runner, machine(), self.now)
                if result.task != task or result.nonce != nonce:
                    return await stage("failed", "evidence_incomplete")
                if plan:
                    if not plan.matches(result):
                        return await stage("failed", "file_mismatch")
                    await plan.verify(self.programs, h)
                if (result.release is None) != bool(local or plan) or not matches(
                    result.combo
                ):
                    return await stage("failed", "file_mismatch")
                await stage("passed", progress=len(CASES), receipt=response)
        except asyncio.CancelledError:
            if task is None:
                # Discovery was cancelled before any work reached the runner.
                # A new request may already be using the same work key.
                return
            try:
                await self.workers.call("runner", "cancel", task=task)
                await stage("cancelled")
            except helpers.FAILURES:
                await stage("interrupted", "cleanup_failed")
        except helpers.Rejected as exc:
            reason = str(exc)
            await stage(
                "failed",
                reason
                if reason
                in (
                    "test_failed",
                    "cleanup_failed",
                    "file_mismatch",
                    "source_unavailable",
                    "version_unavailable",
                    "unsupported",
                )
                else "evidence_incomplete",
            )
        except Fault as exc:
            if exc.code == "VERSION_REVOKED":
                await stage("blocked", "revoked")
            elif exc.code in (
                "PROGRAM_CHANGED",
                "INSTALL_INTEGRITY",
                "PROGRAM_PERMISSION",
            ):
                await stage("failed", "file_mismatch")
            else:
                await stage("interrupted", "session_lost")
        except helpers.FAILURES:
            with suppress(*helpers.FAILURES):
                await stage("failed", "evidence_incomplete")
        finally:
            self.queue.release()

    async def match(self, scope, id, candidate):
        report = self.report(id)
        require(not report["reason"], CONFLICT)
        h = report["combo"]["harness_id"]
        p = await self.programs.verify(h)
        maintenance.check(self.auth, scope)
        external = None
        if not p or self.decision(p)[0] != report["execution_id"]:
            external = await file_io(self.external_files, report["combo"])
            maintenance.check(self.auth, scope)
            if not external:
                return {"state": "missing", "candidates": [], "expires_at": None}
        if candidate:
            self.handle(scope, h, candidate)
        self.handles = {k: v for k, v in self.handles.items() if v[0] > self.now}
        token = secrets.token_hex(32)
        expires = self.now + 600
        self.handles[token] = (
            expires,
            owner(scope),
            h,
            p,
            report["execution_id"],
            external,
        )
        return {
            "state": "matched",
            "candidates": [dict(candidate_id=token, **report["combo"])],
            "expires_at": expires,
        }
