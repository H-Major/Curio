"""Instance ledger shared by job, approval and project operations."""

import asyncio
import json
from contextlib import suppress
from pathlib import Path

from db import Fault, file_io, require
from harness_plugins.registry import BUILTINS
from harness_versions import metadata as md
from identity.common import policy

from . import helpers, inventory, repository
from .compatibility import interval
from .execution import Combo, Resolver
from .qualification import confirmation_current
from .receipts import signed_report
from .version_sync import VersionSync
from .workers import binding

CONFLICT = "STATE_CONFLICT"


def machine():
    from isolation.process import machine

    return machine()


def owner(scope):
    from .maintenance import LocalAcceptance

    if isinstance(scope, LocalAcceptance):
        return (scope.admin, "", "automatic", scope.key)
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
        self.version_sync = VersionSync(self)
        self.instance: str
        self.work = {}
        self.downloaded = {}
        self.tested = {}
        self.comparisons = {}
        self.queue = asyncio.Lock()
        self.handles = {}
        self.choices = {}
        self.pending = set()
        self.preparing = None
        self.writing = asyncio.Lock()

    def bind(self):
        # A deployed component needs its receipt checked before program selection.
        self.instance = self.one("SELECT instance_uuid FROM hq_instance")[0]
        self.workers.trust = binding.load(self.workers.root, self.instance)

    def remember(self, data):
        self.tested[md.digest(data)] = data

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
        if (
            key
            and "repository" in sources
            and any(
                (part.name, part.version) in self.programs.catalog[p.harness_id].denied
                for part in repository.bundled()[key].components
            )
        ):
            return key, [], "revoked"
        # Direct use is a runtime policy, never a signed grant or test result.
        # A valid execution identity, withdrawals and holds still apply.
        if (
            key
            and reason in ("unqualified", "retest_required")
            and not self.auth.cfg.require_harness_acceptance
        ):
            sources, reason = ["direct"], "qualified"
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
            if (
                native
                and selection
                and not confirmation_current(selection, p.harness_id)
            ):
                return key, [], "retest_required"
            adopted = bool(
                selection
                and p.source == "host"
                and p.fingerprint
                and selection.range_fingerprint
                == selection.fingerprint
                == p.fingerprint
                and self.programs.current.get(p.harness_id) == p
            )
            # Independent component ranges cannot qualify an untested combination.
            bounds = (
                None
                if BUILTINS.require(p.harness_id).program.targets
                else interval(
                    self, p.harness_id, machine(), p, confirmed=native or adopted
                )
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
        if "summary" in data:
            # Historic, compacted rows contain no signed evidence.
            combination = Combo.model_validate(data["summary"]).model_dump()
            reason = "retest_required"
        else:
            if not self.trust:
                raise Fault("SERVICE_UNAVAILABLE", 503)
            result = signed_report(data, self.trust.runner)
            combination = result.combo.model_dump()
            reason = (
                None
                if result.combo.current and result.combo.machine == machine()
                else "retest_required"
            )
            if not reason:
                result.validate_evidence(machine(), self.now)
            require(md.digest(data["signed"]) == row["evidence_id"], CONFLICT)
        key = md.digest(combination)
        require(row["execution_id"] == key, CONFLICT)
        h = combination["harness_id"]
        selected, sources, _ = self.decision(self.programs.current.get(h))
        match = selected == key
        head = self.snapshot()
        disabled_at = head.disabled_since(key) if head else None
        project = self.snapshot("project")
        if (disabled_at and row["created_at"] <= disabled_at) or (
            project and project.disabled_since(key)
        ):
            reason = "revoked"
        actions = ["submit"]
        if not (match and "instance" in sources):
            actions.insert(0, "reinstate" if disabled_at else "grant")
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
            "checks": data.get("signed", {}).get("checks", []),
            "coverage": {
                "real_package": True,
                "native": True,
                "simulated_upstream": True,
                "real_account": False,
            },
            "created_at": row["created_at"],
            "repository_status": self.version_sync.status(key),
            "reason": reason,
            "actions": [] if reason else actions,
        }

    def external_files(self, combination):
        """Verify the bytes of an unselected official entry, without launching it."""
        if combination["layout"] in ("wheel", "npm_tree", "electron"):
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
        await self.apply_disables()

    async def apply_disables(self):
        now = self.now
        affected = []
        async with self.auth.store.gate:
            with self.auth.store.transaction() as db:
                for h, p in self.programs.current.items():
                    key, _, why = self.decision(p)
                    if why != "revoked":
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
        # A new qualification can cover an already selected binary without
        # switching files. Route it through the normal readiness checks.
        automatic = self.programs.automatic
        if automatic:
            for h, program in self.programs.current.items():
                if self.allows(program) and not automatic.state(h)["enabled"]:
                    automatic.schedule(h)
