"""Instance ledger shared by job, approval and project operations."""

import asyncio
import json
from contextlib import suppress
from pathlib import Path

from db import Fault, file_io, require
from harness_plugins.registry import BUILTINS
from harness_versions import metadata as md
from identity.common import policy

from . import helpers, inventory
from .compatibility import interval
from .execution import Combo, Resolver
from .receipts import REPORT_TTL, evidence
from .workers import binding

CONFLICT = "STATE_CONFLICT"


def machine():
    from isolation.process import machine

    return machine()


def owner(scope):
    user = scope["curio.principal"]
    return (
        user.user_id,
        user.session_id,
        user.site.entry,
        md.digest([user.site.origin, scope.get("curio.generation")]),
    )


class Ledger:
    def __init__(self, programs):
        self.programs = programs
        self.auth = programs.auth
        self.resolver = Resolver()
        self.workers = helpers.Workers(self.auth.store.root)
        self.instance: str
        self.work = {}
        self.downloaded = {}
        self.tested = {}
        self.comparisons = {}
        self.queue = asyncio.Lock()
        self.handles = {}
        self.choices = {}
        self.timer = None
        self.pending = set()
        self.preparing = None
        self.writing = asyncio.Lock()

    def bind(self):
        # A deployed component needs its receipt checked before program selection.
        self.instance = self.one("SELECT instance_uuid FROM hq_instance")[0]
        self.workers.trust = binding.load(self.workers.root, self.instance)

    def remember(self, data, created):
        key = md.digest(data)
        expires = created + REPORT_TTL
        if key not in self.tested or expires > self.tested[key][1]:
            self.tested[key] = (data, expires)

    @property
    def trust(self):
        return self.workers.trust

    @property
    def db(self):
        return self.auth.db

    @property
    def now(self):
        return self.auth.clock()

    def one(self, sql, *args):
        row = self.db.execute(sql, args).fetchone()
        require(row is not None, "NOT_FOUND", 404)
        return row

    def decision(self, p, *, holds=True):
        key, sources, reason = self.resolver.resolve(p, machine(), self.now)
        if key and reason == "unqualified":
            selection = self.programs.selection.get(p.harness_id)
            native = bool(
                p.source == "host"
                and selection
                and self.programs.current.get(p.harness_id) == p
                and selection.native_fingerprint
                == selection.fingerprint
                == p.fingerprint
                and p.fingerprint
            )
            # Independent component ranges cannot qualify an untested combination.
            bounds = (
                None
                if BUILTINS.require(p.harness_id).program.targets
                else interval(self, p.harness_id, machine(), p, confirmed=native)
            )
            if bounds and bounds.covered:
                sources, reason = ["range"], "qualified"
            elif native:
                sources, reason = ["native"], "qualified"
        if (
            holds
            and key
            and sources
            and self.resolver.snapshots
            and self.db.execute(
                "SELECT 1 FROM hq_holds WHERE harness_id=? AND execution_id=?",
                (p.harness_id, key),
            ).fetchone()
        ):
            reason = "resume_required"
        return key, sources, reason

    def allows(self, p):
        return self.decision(p)[2] == "qualified"

    def report(self, id):
        row = self.one("SELECT * FROM hq_reports WHERE id=?", id)
        data = json.loads(row["receipt"])
        expired = row["expires_at"] <= self.now
        if expired:
            combination = Combo.model_validate(
                data["summary"] if "summary" in data else data["signed"]["combo"]
            ).model_dump()
        else:
            if not self.trust:
                raise Fault("SERVICE_UNAVAILABLE", 503)
            result = evidence(data, self.trust.runner, machine(), self.now)
            combination = result.combo.model_dump()
        key = md.digest(combination)
        require(
            row["execution_id"] == key
            and (expired or md.digest(data["signed"]) == row["evidence_id"]),
            CONFLICT,
        )
        h = combination["harness_id"]
        match = self.decision(self.programs.current.get(h))[0] == key
        return {
            "id": id,
            "evidence_id": row["evidence_id"],
            "execution_id": key,
            "combo": combination,
            "labels": {
                key: t.label for key, t in BUILTINS.require(h).program.targets.items()
            },
            "downloaded": data.get("signed", {}).get("downloaded", []),
            "origin_match": data.get("signed", {}).get("release") is not None,
            "host_match": match,
            "checks": [] if expired else data["signed"]["checks"],
            "coverage": {
                "real_package": True,
                "native": True,
                "simulated_upstream": True,
                "real_account": False,
            },
            "created_at": row["created_at"],
            "expires_at": row["expires_at"],
            "reason": "expired" if expired else None,
            "actions": [] if expired else [self.action(key), "submit"],
        }

    def external_files(self, combination):
        """Verify the bytes of an unselected official entry, without launching it."""
        if combination["layout"] in ("wheel", "npm_tree"):
            return None
        h = combination["harness_id"]
        catalog = self.programs.catalog[h]
        entries = inventory.discover(h, self.programs.instance, catalog, "acceptance")
        files = []
        for part in combination["components"]:
            key = part["name"]
            if (key, part["version"]) in catalog.denied:
                return None
            if key == "node":
                candidates = [inventory.node()]
            else:
                candidates = [Path(x.path) for x in entries if x.component == key]
            for path in candidates:
                with suppress(*inventory.IGNORED):
                    resolved, sha, npm, _ = inventory.resolve(
                        path, key, self.programs.instance, catalog
                    )
                    if sha == part["sha256"] and not npm:
                        files.append(
                            (resolved, inventory.stamp(inventory.regular(resolved)))
                        )
                        break
            else:
                return None
        return tuple(files)

    async def verify_handle(self, scope, h, token, combination):
        entry = self.handle(scope, h, token)
        if entry[5] is None:
            p = await self.programs.verify(h)
            require(p and p == entry[3] and self.decision(p)[0] == entry[4], CONFLICT)
        else:
            require(
                await file_io(self.external_files, combination) == entry[5], CONFLICT
            )
        self.handle(scope, h, token)

    def handle(self, scope, h, token):
        entry = self.handles.get(token)
        require(
            entry
            and entry[0] > self.now
            and entry[1:4] == (owner(scope), h, self.programs.current.get(h)),
            CONFLICT,
        )
        assert entry is not None
        return entry

    def snapshot(self, scope="instance"):
        return next((s for s in self.resolver.snapshots if s.scope == scope), None)

    def revision(self, scope):
        head = self.snapshot(scope)
        return head.revision if head else 0

    def action(self, key):
        head = self.snapshot()
        if head:
            if any(
                d.execution_id == key and d.action == "disable" for d in head.decisions
            ):
                return "reinstate"
            if any(
                g.execution_id == key and g.valid_until > self.now for g in head.grants
            ):
                return "renew"
        return "grant"

    def preview(self, scope, id, *, consumed=False):

        row = self.one("SELECT * FROM hq_previews WHERE id=?", id)
        require(tuple(row)[1:5] == owner(scope), "PERMISSION_DENIED", 403)
        result = json.loads(row["payload"])
        require(
            (consumed or not row["consumed_at"])
            and self.now < row["expires_at"]
            and md.digest(result) == row["digest"]
            and policy(self.db)["revision"] == row["policy_revision"]
            and self.revision(result["scope"]) == result["base_revision"],
            "REVISION_CONFLICT",
        )
        return dict(**result, digest=row["digest"])

    def publication(self, id):
        row = self.one(
            "SELECT id,scope,action,state,revision,reason,updated_at FROM hq_publications WHERE id=?",
            id,
        )
        return dict(
            row,
            items=[
                dict(r)
                for r in self.db.execute(
                    "SELECT harness_id,execution_id,evidence_id,state,reason,application_id,revision FROM hq_publication_items WHERE publication_id=?",
                    (id,),
                )
            ],
        )

    def install_head(self, s, envelope):
        digest = md.digest(s.model_dump())
        self.db.execute(
            "INSERT INTO hq_snapshots VALUES(?,?,?,?)",
            (s.scope, s.revision, digest, json.dumps(envelope)),
        )
        self.db.execute(
            "INSERT OR REPLACE INTO hq_heads VALUES(?,?,?)",
            (s.scope, s.revision, self.now),
        )
        return digest

    async def activate(self, signed):
        self.resolver = Resolver(
            tuple(s for s in self.resolver.snapshots if s.scope != signed.scope)
            + (signed,)
        )
        await self.expire()

    async def expire(self):
        if self.timer:
            self.timer.cancel()
        now = self.now
        wake = [
            g.valid_until
            for s in self.resolver.snapshots
            for g in s.grants
            if g.valid_until > now
        ]
        self.tested = {k: v for k, v in self.tested.items() if v[1] > now}
        wake.extend(expiry for _, expiry in self.tested.values())
        if wake:
            self.timer = asyncio.get_running_loop().call_later(
                min(wake) - now, lambda: asyncio.create_task(self.expire())
            )
        affected = []
        async with self.auth.store.gate:
            with self.auth.store.transaction() as db:
                for h, p in self.programs.current.items():
                    key, _, why = self.decision(p)
                    if why not in ("revoked", "expired"):
                        continue
                    row = self.one(
                        "SELECT enabled,revision FROM harness_policy WHERE harness_id=?",
                        h,
                    )
                    if (
                        row["enabled"]
                        and db.execute(
                            "INSERT OR IGNORE INTO hq_holds VALUES(?,?,?,?,?)",
                            (h, key, why, row["revision"], now),
                        ).rowcount
                    ):
                        affected.append(h)
        for h in affected:
            self.programs._notify(h)
