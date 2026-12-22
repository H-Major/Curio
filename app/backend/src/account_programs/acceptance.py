"""Durable acceptance batches. Only ephemeral actors and matching handles stay in memory."""

import asyncio
import json
import platform
import secrets
from contextlib import suppress

from db import Fault, execution_context, file_io, require, uid
from harness_versions import metadata as md
from identity.common import audit, policy

from . import helpers, maintenance
from .execution import Combo, Resolver, checked
from .ledger import machine, owner
from .models import HARNESSES
from .publication import Publications
from .receipts import CASES, REPORT_TTL, SUITE, evidence

ACTIVE = ("queued", "discovering", "verifying", "testing", "cleaning", "needs_choice")
CONFLICT = "STATE_CONFLICT"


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

    async def load_heads(self):
        instance = self.one("SELECT * FROM hq_instance")
        self.instance = instance["instance_uuid"]
        try:
            trust = helpers.installed()
            self.trust = trust if trust and trust.instance == self.instance else None
            if instance["issuer"] and (
                not self.trust or md.digest(self.trust.signer) != instance["issuer"]
            ):
                raise ValueError("lost trust")
            snapshots = []
            for row in self.db.execute(
                "SELECT * FROM hq_snapshots JOIN hq_heads USING(scope,revision)"
            ):
                local = row["scope"] == "instance"
                if local and not self.trust:
                    raise ValueError("missing trust")
                key = self.trust.signer if local and self.trust else self.project_key()
                snap = checked(
                    md.strict_json(row["payload"].encode()),
                    key,
                    self.instance if local else None,
                    self.now,
                )
                if row["revision"] != snap.revision or row["digest"] != md.digest(
                    snap.model_dump()
                ):
                    raise ValueError("head")
                snapshots.append(snap)
            self.resolver = Resolver(tuple(snapshots), suspended=True)
            if self.trust:
                await self.reconcile()
            elif any(s.scope == "instance" for s in snapshots):
                raise ValueError("signer missing")
            self.resolver = Resolver(tuple(snapshots))
            await self.expire()
        except helpers.FAILURES:
            self.resolver = Resolver(suspended=True)

    async def close(self):
        if self.timer:
            self.timer.cancel()
        tasks = list(self.work.values()) + list(self.pending)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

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
        return {
            "reason": reason,
            "execution_id": key,
            "sources": sources,
            "actions": ["detect"] + (["resume"] if reason == "resume_required" else []),
            "job_id": item["job_id"] if item else None,
            "resume_required": reason == "resume_required",
        }

    async def prepare(self, actor, id):
        from isolation.process import trusted_file

        child = None
        try:
            maintenance.check(self.auth, actor)
            trust = helpers.installed()
            if trust and trust.instance == self.instance:
                if trusted_file("/usr/bin/systemctl"):
                    child = await asyncio.create_subprocess_exec(
                        "/usr/bin/systemctl",
                        "--no-ask-password",
                        "start",
                        *(
                            f"curio-hq-{role}-{trust.service_uid}.service"
                            for role in ("runner", "signer")
                        ),
                        stdin=-3,
                        stdout=-3,
                        stderr=-3,
                        env={"PATH": "/usr/bin:/bin"},
                    )
                    await asyncio.wait_for(child.wait(), 15)
                maintenance.check(self.auth, actor)
                if (not self.pending - {asyncio.current_task()}) and (
                    self.resolver.suspended or not self.trust
                ):
                    await self.load_heads()
            result = await self.environment(inspect=True)
            state = result["state"]
        except asyncio.CancelledError:
            state = "missing"
        except helpers.FAILURES:
            state = "failed"
        finally:
            if child and child.returncode is None:
                with suppress(ProcessLookupError):
                    child.kill()
                await child.wait()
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
            # setup.sh can finish while an unbound server is running. Adopt only
            # a new, empty signer. Recovery still requires full reconciliation.
            trust = self.trust
            if (
                not trust
                and not self.resolver.suspended
                and not self.one("SELECT issuer FROM hq_instance")[0]
            ):
                with suppress(*helpers.FAILURES):
                    candidate = helpers.installed()
                    if candidate and candidate.instance == self.instance:
                        trust = candidate
            for role in ("runner", "signer"):
                try:
                    status = await helpers.call(trust, role, "status")
                    if status.get("dirty"):
                        missing.append("cleanup")
                    if (
                        status.get("machine") != machine()
                        or status.get("suite") != SUITE
                        or not status["ready"]
                        or (
                            role == "signer"
                            and not self.trust
                            and (
                                status["digest"] is not None
                                or status["pending"] is not None
                            )
                        )
                    ):
                        missing.append(role)
                except helpers.FAILURES:
                    missing.append(role)
            if not missing and not self.trust:
                self.trust = trust
            if missing:
                state = "cleanup_required" if "cleanup" in missing else "missing"
        return {
            "machine": machine(),
            "arch": platform.machine(),
            "state": state,
            "missing": missing,
            "instance_id": self.instance if not self.trust else None,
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
                    actions=["cancel"] if item["stage"] in ACTIVE else ["retry"],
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
            key = self.decision(self.programs.current.get(h))[0]
            digest = md.digest(
                [SUITE, h, key, machine(), body.force, policy(db)["revision"]]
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
                    body.force,
                    context=execution_context(),
                )
        return id

    def schedule(self, actor, digest, h, key, force, choice=None):
        if not self.programs.closed and self.active(digest):
            task = asyncio.create_task(self.run(actor, digest, h, key, force, choice))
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
            and entry[0] > self.now
            and entry[1:3] == (owner(scope), body.item_id),
            CONFLICT,
        )
        assert entry is not None
        digest = md.digest([item["work_key"], body.candidate_id])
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
            False,
            md.digest(entry[3]),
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
                and item["stage"] in ("verifying", "testing", "cleaning")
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
            helpers.call(self.trust, "runner", "run", task=task, **params)
        )
        try:
            while not work.done():
                await asyncio.wait({work}, timeout=3)
                maintenance.check(self.auth, actor)
                require(policy(self.db)["sandbox_mode"] == "auto", CONFLICT)
            return work.result()
        except Fault:
            await helpers.call(self.trust, "runner", "cancel", task=task)
            raise
        finally:
            if not work.done():
                work.cancel()
                await asyncio.gather(work, return_exceptions=True)

    async def run(self, actor, digest, h, key, force, choice):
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
                                data["created_at"] + REPORT_TTL,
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

        task = uid()
        nonce = secrets.token_hex(32)
        try:
            async with self.queue:
                maintenance.check(self.auth, actor)
                await stage("discovering")
                if not machine():
                    return await stage("blocked", "unsupported")
                p = await self.programs.verify(h)
                if self.decision(p)[0] != key:
                    return await stage("blocked", "file_mismatch")
                if key and not force and self.decision(p)[2] == "revoked":
                    return await stage("blocked", "revoked")
                if key and not force and not self.allows(p):
                    prior = self.db.execute(
                        "SELECT id FROM hq_reports WHERE execution_id=? AND expires_at>? ORDER BY created_at DESC LIMIT 1",
                        (key, self.now),
                    ).fetchone()
                    if prior and self.decision(p)[2] != "revoked":
                        self.report(prior[0])
                        return await stage(
                            "passed", progress=len(CASES), report=prior[0]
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
                target = key if force or not self.allows(p) else None
                if target and p and p.script:
                    return await stage("blocked", "unsupported")
                response = await self.supervised(
                    actor,
                    task,
                    nonce=nonce,
                    deadline=int(self.now) + 1800,
                    harness=h,
                    expected=choice or target,
                    confirmed=choice is not None,
                    skip=key if not force else None,
                    suite=SUITE,
                    progress=progress,
                )
                if "choice" in response:
                    value = Combo.model_validate(response["choice"])
                    require(
                        value.harness_id == h and value.machine == machine(), CONFLICT
                    )
                    async with maintenance.commit(self.auth, actor):
                        for item in self.active(digest):
                            token = secrets.token_hex(32)
                            self.choices[token] = (
                                self.now + 600,
                                owner(actor),
                                item["id"],
                                value.model_dump(),
                            )
                            self.db.execute(
                                "UPDATE hq_items SET candidate_ref=? WHERE id=?",
                                (token, item["id"]),
                            )
                            self.update(item, "needs_choice")
                    return
                if response == {"unchanged": True} and not force and self.allows(p):
                    return await stage("unchanged")
                if not self.trust:
                    raise ValueError("missing trust")
                result = evidence(response, self.trust.runner, machine(), self.now)
                require(
                    result.task == task
                    and result.nonce == nonce
                    and result.combo.harness_id == h
                    and (
                        not (choice or target)
                        or md.digest(result.combo.model_dump()) == (choice or target)
                    ),
                    CONFLICT,
                )
                await stage("passed", progress=len(CASES), receipt=response)
        except asyncio.CancelledError:
            try:
                await helpers.call(self.trust, "runner", "cancel", task=task)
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
                    "unsupported",
                )
                else "evidence_incomplete",
            )
        except Fault:
            await stage("interrupted", "session_lost")
        except helpers.FAILURES:
            with suppress(*helpers.FAILURES):
                await stage("failed", "evidence_incomplete")

    async def match(self, scope, id, candidate):
        report = self.report(id)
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
