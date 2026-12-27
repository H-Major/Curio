"""Two-phase instance decisions. A prepared signature is never a runtime grant."""

import asyncio
import json
from contextlib import ExitStack, suppress

import httpx

from db import Fault, execution_context, file_io, require, uid
from harness_versions import metadata as md
from identity.common import audit, policy

from . import deployment, helpers, maintenance, repository
from .execution import Resolver, checked, combo
from .project_review import LOCAL, ProjectReview
from .receipts import evidence, proposal

CONFLICT = "STATE_CONFLICT"


class Publications(ProjectReview):
    def publication(self, id):
        result = super().publication(id)
        if result["scope"] == "instance":
            row = self.one(
                """SELECT payload FROM hq_previews JOIN hq_publications
                ON hq_publications.preview_id=hq_previews.id WHERE hq_publications.id=?""",
                id,
            )
            result["deploy"] = json.loads(row["payload"]).get("deploy", False)
        return result

    def catalogs(self, h=None):
        from .ledger import machine

        selected = []
        for name, p in self.programs.current.items():
            if not h or name == h:
                key, sources, reason = self.decision(p)
                selected.append(
                    {
                        "execution_id": key,
                        "combo": combo(p, machine()),
                        "sources": sources,
                        "reason": reason,
                    }
                )
        sources = [
            {
                "scope": "builtin",
                "revision": 0,
                "entries": [e for e in selected if "builtin" in e["sources"]],
            }
        ]
        if h:
            sources.append(
                {
                    "scope": "repository",
                    "revision": 0,
                    "entries": [
                        {"execution_id": key, "combo": record.model_dump()}
                        for key, record in repository.current(machine(), h)
                        if not any(
                            s.disabled_since(key) for s in self.resolver.snapshots
                        )
                        and not any(
                            (part.name, part.version) in self.programs.catalog[h].denied
                            for part in record.components
                        )
                    ],
                }
            )
        for s in self.resolver.snapshots:
            entries = [
                g.model_dump(exclude={"valid_until"})
                for g in s.grants
                if g.combo.current and (not h or h == g.combo.harness_id)
            ]
            sources.append(
                {
                    "scope": s.scope,
                    "revision": s.revision,
                    "entries": entries,
                    "decisions": [d.model_dump() for d in s.decisions],
                }
            )
        available = self.project_available()
        return {
            "sources": sources,
            "selected": selected,
            "project_available": available,
            "project_local": available and self.recipient() == LOCAL,
        }

    def make_preview(self, scope, body):
        from .ledger import machine, owner

        action = body.action
        dest = "project" if action == "submit" else "instance"
        if isinstance(scope, maintenance.LocalAcceptance):
            maintenance.check(self.auth, scope)
            require(
                action == "grant" and not body.deploy and len(body.items) == 1, CONFLICT
            )
        require(
            not self.resolver.suspended
            and (self.trust if dest == "instance" else self.project_available()),
            "SERVICE_UNAVAILABLE",
            503,
        )
        changes = []
        outbound = []
        seen = set()
        expires = self.now + 86400
        for item in body.items:
            if action == "disable":
                key = item.execution_id
                found = next(
                    (
                        (h, p)
                        for h, p in self.programs.current.items()
                        if self.decision(p)[0] == key
                    ),
                    None,
                )
                grant = next(
                    (
                        g
                        for s in self.resolver.snapshots
                        for g in s.grants
                        if g.execution_id == key
                    ),
                    None,
                )
                if found:
                    combination = combo(found[1], machine())
                elif grant:
                    combination = grant.combo.model_dump()
                elif key in self.tested:
                    combination = self.tested[key]
                elif (
                    (record := repository.bundled().get(key))
                    and record.current
                    and record.machine == machine()
                ):
                    combination = record.model_dump()
                else:
                    raise Fault(CONFLICT, 409)
                if not combination:
                    raise Fault(CONFLICT, 409)
                h = combination["harness_id"]
                require(
                    not any(s.disabled_since(key) for s in self.resolver.snapshots),
                    CONFLICT,
                )
                change = {"reason": body.reason}
            else:
                report = self.report(item.report_id)
                require(action in report["actions"], CONFLICT)
                key = report["execution_id"]
                combination = report["combo"]
                h = combination["harness_id"]
                change = {
                    "report_id": report["id"],
                    "evidence_id": report["evidence_id"],
                }
                if body.deploy:
                    change.update(deployment.describe(self.programs, h, combination))
                elif isinstance(scope, maintenance.LocalAcceptance):
                    require(
                        key == scope.key and h == scope.program.harness_id, CONFLICT
                    )
                elif dest == "instance":
                    entry = self.handle(scope, h, item.candidate_id)
                    require(entry[4] == key, CONFLICT)
                    expires = min(expires, entry[0])
                    change.update(candidate_id=item.candidate_id)
                else:
                    outbound.append(self.outbound(combination))
            require(h not in seen, "VALIDATION_ERROR", 422)
            seen.add(h)
            current, sources, _ = self.decision(self.programs.current.get(h))
            changes.append(
                dict(
                    harness_id=h,
                    execution_id=key,
                    combo=combination,
                    selected=current == key,
                    sources=sources if current == key else [],
                    **change,
                )
            )
        id = uid()
        affected = [c["harness_id"] for c in changes if c["selected"] or body.deploy]
        payload = {
            "id": id,
            "action": action,
            "scope": dest,
            "deploy": body.deploy,
            "base_revision": self.revision(dest),
            "expires_at": expires,
            "changes": changes,
            "impact": {
                "active": bool(affected),
                "busy_harnesses": sum(bool(self.programs.busy(h)) for h in affected),
                "tasks": sum(self.programs.claims(h) for h in affected),
                "resume_required": action in ("disable", "reinstate"),
            },
            "outbound": outbound,
            "recipient": self.recipient() if outbound else None,
        }
        self.db.execute(
            "INSERT INTO hq_previews VALUES(?,?,?,?,?,?,?,?,?,NULL)",
            (
                id,
                *owner(scope),
                policy(self.db)["revision"],
                json.dumps(payload),
                md.digest(payload),
                expires,
            ),
        )
        return id

    def reserve(self, scope, body, rev):
        preview = self.preview(scope, body.preview_id)
        require(
            preview["digest"] == body.preview_digest
            and preview["base_revision"] == rev,
            "REVISION_CONFLICT",
        )
        dest = preview["scope"]
        if dest == "instance":
            require(
                not self.resolver.suspended
                and not self.db.execute(
                    "SELECT 1 FROM hq_publications WHERE scope='instance' AND state IN ('pending','signing','committed','reconciling')"
                ).fetchone(),
                CONFLICT,
            )
        id = uid()
        self.db.execute(
            "UPDATE hq_previews SET consumed_at=? WHERE id=?",
            (self.now, body.preview_id),
        )
        self.db.execute(
            "INSERT INTO hq_publications VALUES(?,?,?,?,'pending',?,?,NULL,NULL,NULL,?,?)",
            (
                id,
                body.preview_id,
                dest,
                preview["action"],
                scope.admin
                if isinstance(scope, maintenance.LocalAcceptance)
                else scope["curio.principal"].user_id,
                rev,
                self.now,
                self.now,
            ),
        )
        for c in preview["changes"]:
            self.db.execute(
                """INSERT INTO hq_publication_items(publication_id,harness_id,execution_id,evidence_id,state)
                VALUES(?,?,?,?,'pending')""",
                (id, c["harness_id"], c["execution_id"], c.get("evidence_id")),
            )
        if isinstance(scope, maintenance.LocalAcceptance):
            require(
                dest == "instance"
                and preview["action"] == "grant"
                and not preview["deploy"],
                CONFLICT,
            )
            return id
        asyncio.get_running_loop().call_soon(
            self.launch,
            maintenance.actor(scope),
            id,
            preview,
            context=execution_context(),
        )
        return id

    def launch(self, actor, id, preview):
        if self.programs.closed:
            return
        task = asyncio.create_task(
            self.publish(actor, id, preview)
            if preview["scope"] == "instance"
            else self.submit(actor, id, preview)
        )
        self.pending.add(task)
        task.add_done_callback(self.pending.discard)

    def mark(self, id, state, reason=None):
        self.db.execute(
            "UPDATE hq_publications SET state=?,reason=?,updated_at=? WHERE id=?",
            (state, reason, self.now, id),
        )
        self.db.execute(
            "UPDATE hq_publication_items SET state=?,reason=? WHERE publication_id=?",
            (state, reason, id),
        )

    async def validate_changes(self, actor, preview):
        changes = []
        for c in preview["changes"]:
            key = c["execution_id"]
            if preview["action"] == "disable":
                changes.append({"execution_id": key, "reason": c["reason"]})
            else:
                h = c["harness_id"]
                if isinstance(actor, maintenance.LocalAcceptance):
                    require(
                        key == actor.key and actor.program.harness_id == h, CONFLICT
                    )
                    await actor.verify()
                elif not preview.get("deploy"):
                    await self.verify_handle(actor, h, c["candidate_id"], c["combo"])
                    require(
                        self.handle(actor, h, c["candidate_id"])[4] == key, CONFLICT
                    )
                receipt = json.loads(
                    self.one(
                        "SELECT receipt FROM hq_reports WHERE id=? AND evidence_id=?",
                        c["report_id"],
                        c["evidence_id"],
                    )[0]
                )
                require(md.digest(receipt["signed"]) == c["evidence_id"], CONFLICT)
                changes.append({"execution_id": key, "receipt": receipt})
        maintenance.check(self.auth, actor)
        self.preview(actor, preview["id"], consumed=True)
        return changes

    async def publish(self, actor, id, preview):
        from .ledger import machine

        committed = False
        deployments = []
        reservations = ExitStack()
        switched = False
        try:
            if not self.trust:
                raise Fault("SERVICE_UNAVAILABLE", 503)
            changes = await self.validate_changes(actor, preview)
            if preview.get("deploy"):
                targets = [change["harness_id"] for change in preview["changes"]]
                if any(self.programs.busy(h) for h in targets):
                    async with maintenance.commit(self.auth, actor):
                        self.mark(id, "pending", "waiting_idle")
                    while any(self.programs.busy(h) for h in targets):
                        await asyncio.sleep(1)
                        maintenance.check(self.auth, actor)
                        self.preview(actor, preview["id"], consumed=True)
                    async with maintenance.commit(self.auth, actor):
                        self.mark(id, "pending")
                for change, item in zip(preview["changes"], changes, strict=True):
                    h = change["harness_id"]
                    deployments.append(
                        deployment.Deployment(
                            self.programs, actor, change, item["receipt"]
                        )
                    )
                    reservations.enter_context(self.programs.reserve(h))
                for target in deployments:
                    await target.prepare()
                self.preview(actor, preview["id"], consumed=True)
            previous = self.snapshot()
            issued = int(self.now)
            expected = proposal(
                previous,
                self.instance,
                self.trust.signer,
                preview["action"],
                changes,
                self.trust.runner,
                machine(),
                issued,
            )
            async with maintenance.commit(self.auth, actor):
                self.mark(id, "signing")
            envelope = await self.workers.call(
                "signer",
                "prepare",
                operation=id,
                decision=preview["action"],
                changes=changes,
                issued=issued,
                base=preview["base_revision"],
            )
            signed = checked(
                envelope, self.trust.signer, self.instance, self.now, previous
            )
            require(signed == expected, CONFLICT)
            for target in deployments:
                await target.verify()
            await self.validate_changes(actor, preview)
            async with maintenance.commit(self.auth, actor) as (db, now):
                self.preview(actor, preview["id"], consumed=True)
                digest = self.install_head(signed, envelope)
                db.execute(
                    "UPDATE hq_instance SET issuer=?,generation=?",
                    (signed.issuer, signed.generation),
                )
                db.execute(
                    "UPDATE hq_publications SET revision=?,digest=? WHERE id=?",
                    (signed.revision, digest, id),
                )
                for target in deployments:
                    require(
                        not any(
                            snap.disabled_since(target.change["execution_id"])
                            for snap in self.resolver.snapshots
                            if snap.scope == "project"
                        ),
                        CONFLICT,
                    )
                    target.persist(db, now)
                self.mark(id, "committed")
                audit(db, actor, now, "hq." + preview["action"], target=id)
            committed = True
            if preview["action"] == "disable":
                await self.activate(signed)
            await self.workers.call("signer", "commit", operation=id, digest=digest)
            status = await self.workers.call("signer", "status")
            require(status["digest"] == digest, CONFLICT)
            for target in deployments:
                target.activate()
            switched = True
            if preview["action"] != "disable":
                await self.activate(signed)
            async with self.auth.store.gate:
                with self.auth.store.transaction():
                    self.mark(id, "active")
        except (*helpers.FAILURES, httpx.HTTPError) as exc:
            if not committed:
                with suppress(*helpers.FAILURES):
                    await self.workers.call("signer", "abort", operation=id)
            async with self.auth.store.gate:
                with self.auth.store.transaction():
                    self.mark(
                        id,
                        "reconciling"
                        if committed
                        else "conflict"
                        if isinstance(exc, Fault)
                        else "failed",
                        deployment.failure(exc)
                        if deployments
                        else "file_mismatch"
                        if isinstance(exc, Fault)
                        else "evidence_incomplete",
                    )
            if committed and deployments and not switched:
                # The durable selection and grant committed together. Do not
                # let later maintenance overwrite them with a stale selection.
                for target in deployments:
                    target.activate()
                await self.load_heads()
                switched = not self.resolver.suspended
        finally:
            reservations.close()
            for target in deployments:
                if switched and target.new is not target.old:
                    self.programs._notify(target.h)
                    if self.programs.automatic:
                        self.programs.automatic.schedule(target.h)
                if not committed or switched:
                    with suppress(*helpers.FAILURES):
                        await file_io(target.cleanup, committed)

    async def load_heads(self):
        from .ledger import machine

        instance = self.one("SELECT * FROM hq_instance")
        try:
            if not self.trust or self.resolver.suspended:
                self.bind()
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
            self.tested.clear()
            if self.trust:
                for row in self.db.execute(
                    "SELECT receipt FROM hq_reports WHERE rowid IN (SELECT max(rowid) FROM hq_reports GROUP BY execution_id)"
                ):
                    with suppress(*helpers.FAILURES):
                        report = evidence(
                            json.loads(row[0]), self.trust.runner, machine(), self.now
                        )
                        self.remember(report.combo.model_dump())
            self.resolver = Resolver(tuple(snapshots))
            await self.apply_disables()
        except helpers.FAILURES:
            self.resolver = Resolver(suspended=True)

    async def reconcile(self):
        status = await self.workers.call("signer", "status")
        head = self.snapshot()
        digest = md.digest(head.model_dump()) if head else None
        if pending := status.get("pending"):
            row = self.db.execute(
                "SELECT digest FROM hq_publications WHERE id=?", (pending,)
            ).fetchone()
            if row and row[0] and row[0] == digest:
                await self.workers.call(
                    "signer", "commit", operation=pending, digest=digest
                )
            else:
                await self.workers.call("signer", "abort", operation=pending)
            status = await self.workers.call("signer", "status")
        require(status["digest"] == digest, CONFLICT)
        async with self.auth.store.gate:
            with self.auth.store.transaction():
                for r in self.db.execute(
                    "SELECT id,digest FROM hq_publications WHERE scope='instance' AND state IN ('pending','signing','committed','reconciling')"
                ).fetchall():
                    self.mark(r[0], "active" if digest and r[1] == digest else "failed")

    def resume(self, body, rev, verified):
        h = body.harness_id
        require(policy(self.db)["revision"] == rev, "REVISION_CONFLICT")
        require(
            verified
            and verified is self.programs.get(h)
            and self.decision(verified)[0] == body.execution_id
            and self.decision(verified)[2] == "resume_required"
            and self.one("SELECT enabled FROM harness_policy WHERE harness_id=?", h)[0],
            CONFLICT,
        )
        self.db.execute("DELETE FROM hq_holds WHERE harness_id=?", (h,))
        require(self.auth.can_enable(h), CONFLICT)
        self.db.execute("UPDATE system_policy SET revision=revision+1")
        return h
