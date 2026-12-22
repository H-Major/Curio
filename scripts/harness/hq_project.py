"""Project intake, independent retest and offline review. Not part of Curio Web."""

import hashlib
import hmac
import secrets
import sqlite3
import time
from contextlib import aclosing, closing
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

import httpx
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import FastAPI, HTTPException, Request
from pydantic import Field, model_validator

from account_programs import helpers
from account_programs.execution import checked
from account_programs.project_review import URL, ProjectReview, Receipt, exchange
from account_programs.qualification import requirements
from account_programs.receipts import SUITE, evidence, proposal
from account_programs.workers.common import atomic, ensure, envelope
from account_programs.workers.runner import DownloadSource
from contracts import Contract
from harness_plugins.registry import BUILTINS
from harness_versions import metadata as md
from isolation.process import machine


class Part(Contract):
    component: md.Component
    version: md.Version | md.DshVersion


class Submission(Contract):
    schema_version: Literal[1] = Field(alias="schema")
    harness_id: md.Harness
    release: list[Part] = Field(min_length=1, max_length=2)
    machine: Literal["linux", "wsl2"]
    arch: Literal["x86_64"]
    driver_abi: md.Number
    sandbox_abi: md.Number

    @model_validator(mode="after")
    def components(self):
        spec = BUILTINS.require(self.harness_id)
        if (self.driver_abi, self.sandbox_abi) != requirements(self.harness_id):
            raise ValueError("incompatible requirements")
        required = ["adapter", "cli"] if spec.program.paired else [spec.program.entry]
        if [p.component for p in self.release] != required:
            raise ValueError("unexpected components")
        self.select()
        return self

    def select(self):
        spec = BUILTINS.require(self.harness_id)
        versions = {p.component: p.version for p in self.release}
        plugin = spec.release.acceptance
        if not plugin:
            raise ValueError("unsupported harness")
        return plugin.select(
            versions[spec.program.entry], versions.get("adapter"), spec.program.paired
        )


def connect(path):
    db = sqlite3.connect(path, timeout=3)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


def intake(path: Path, receipt_key: Ed25519PrivateKey, *, check_source=True):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    with closing(connect(path)) as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS submissions(
            digest TEXT PRIMARY KEY,payload TEXT NOT NULL,state TEXT NOT NULL,
            sequence INTEGER NOT NULL DEFAULT 1,updated INTEGER NOT NULL,
            reason TEXT,execution_id TEXT,revision INTEGER);
        CREATE TABLE IF NOT EXISTS tickets(
            id TEXT PRIMARY KEY,token TEXT NOT NULL,digest TEXT NOT NULL REFERENCES submissions,
            created INTEGER NOT NULL);
        CREATE INDEX IF NOT EXISTS ticket_time ON tickets(created);
        """)

    @app.api_route("/v1/requests/{application}", methods=["PUT", "GET"])
    async def handle(application: UUID, request: Request):
        token = request.headers.get("authorization", "")
        if not token.startswith("Bearer ") or len(token) != 71:
            raise HTTPException(401)
        secret = hashlib.sha256(token.encode()).hexdigest()
        key = str(application)
        with closing(connect(path)) as db:
            ticket = db.execute("SELECT * FROM tickets WHERE id=?", (key,)).fetchone()
            if ticket and not hmac.compare_digest(ticket["token"], secret):
                raise HTTPException(404)
            if request.method == "PUT":
                raw = bytearray()
                async for block in request.stream():
                    raw.extend(block)
                    if len(raw) > 4096:
                        raise HTTPException(413)
                try:
                    data = Submission.model_validate(md.strict_json(bytes(raw)))
                except ValueError:
                    raise HTTPException(422) from None
                payload = data.model_dump(by_alias=True)
                digest = md.digest(payload)
                if ticket and digest != ticket["digest"]:
                    raise HTTPException(409)
                if not ticket:
                    now = int(time.time())
                    if (
                        db.execute(
                            "SELECT count(*) FROM tickets WHERE created>?", (now - 60,)
                        ).fetchone()[0]
                        >= 60
                    ):
                        raise HTTPException(429, headers={"Retry-After": "60"})
                    if check_source:
                        try:
                            async with httpx.AsyncClient(
                                trust_env=False, timeout=10
                            ) as client:
                                spec = BUILTINS.require(data.harness_id)
                                assert spec.release.acceptance
                                source = DownloadSource(client, spec, None)
                                source.platform = "linux-x64"
                                versions, _ = await spec.release.acceptance.resolve(
                                    source, *data.select()
                                )
                        except (*helpers.FAILURES, httpx.HTTPError):
                            raise HTTPException(503) from None
                        if versions != {p.component: p.version for p in data.release}:
                            raise HTTPException(422)
                    with db:
                        db.execute(
                            "INSERT OR IGNORE INTO submissions(digest,payload,state,updated) VALUES(?,?,'submitted',?)",
                            (digest, md.canonical(payload).decode(), now),
                        )
                        db.execute(
                            "INSERT OR IGNORE INTO tickets VALUES(?,?,?,?)",
                            (key, secret, digest, now),
                        )
                        row = db.execute(
                            "SELECT * FROM tickets WHERE id=?", (key,)
                        ).fetchone()
                        if row["token"] != secret or row["digest"] != digest:
                            raise HTTPException(409)
            elif ticket:
                digest = ticket["digest"]
            else:
                raise HTTPException(404)
            row = db.execute(
                "SELECT * FROM submissions WHERE digest=?", (digest,)
            ).fetchone()
            result = Receipt(
                application_id=key,
                payload_digest=digest,
                state=row["state"],
                sequence=row["sequence"],
                reason=row["reason"],
                execution_id=row["execution_id"],
                execution_revision=row["revision"],
                install_revision=None,
                issued_at=row["updated"],
            )
            from fastapi.responses import JSONResponse

            return JSONResponse(
                envelope(receipt_key, result.model_dump()),
                status_code=202 if request.method == "PUT" else 200,
                headers={"Cache-Control": "no-store"},
            )

    return app


def advance(db, digest, old, state, *, reason=None, key=None, revision=None):
    with db:
        ensure(
            db.execute(
                """UPDATE submissions SET state=?,reason=?,execution_id=coalesce(?,execution_id),
            revision=coalesce(?,revision),updated=?,sequence=sequence+1 WHERE digest=? AND state=?""",
                (state, reason, key, revision, int(time.time()), digest, old),
            ).rowcount
            == 1
        )


async def retest(path, digest, out):
    """Run this only on a project-owned runner with an independent trust binding."""
    async with aclosing(helpers.Workers(path.parent)) as workers:
        await workers.initialize("project")
        await _retest(path, digest, out, workers)


async def _retest(path, digest, out, workers):
    with closing(connect(path)) as db:
        row = db.execute(
            "SELECT * FROM submissions WHERE digest=?", (digest,)
        ).fetchone()
        payload = md.strict_json(row["payload"].encode())
        ensure(md.digest(payload) == digest and payload["machine"] == machine())
        ensure(row["state"] in ("submitted", "blocked"))
        advance(db, digest, row["state"], "retesting")
        task = str(uuid4())
        nonce = secrets.token_hex(32)

        async def progress(n):
            print(n, flush=True)

        try:
            version, adapter = Submission.model_validate(payload).select()
            receipt = await workers.call(
                "runner",
                "run",
                task=task,
                nonce=nonce,
                deadline=int(time.time()) + 1800,
                harness=payload["harness_id"],
                version=version,
                adapter_version=adapter,
                expected=None,
                allow_download=True,
                confirmed=True,
                skip=None,
                suite=SUITE,
                progress=progress,
            )
            result = evidence(receipt, workers.trust.runner, machine(), time.time())
            ensure(result.task == task and result.nonce == nonce)
            ensure(ProjectReview.outbound(result.combo.model_dump()) == payload)
            atomic(out, receipt)
        except Exception:
            advance(db, digest, "retesting", "blocked", reason="test_failed")
            raise
        advance(
            db,
            digest,
            "retesting",
            "reviewing",
            key=md.digest(result.combo.model_dump()),
        )


def approve(receipt, runner_public, private, previous, *, reviewed_digest):
    """Offline only. A maintainer must supply the reviewed evidence digest."""
    ensure(md.digest(receipt["signed"]) == reviewed_digest)
    now = int(time.time())
    platform = receipt["signed"]["combo"]["machine"]
    result = evidence(receipt, runner_public, platform, now)
    ensure(result.release is not None)
    public = private.public_key().public_bytes_raw().hex()
    old = checked(previous, public, None, now) if previous else None
    key = md.digest(result.combo.model_dump())
    snap = proposal(
        old,
        None,
        public,
        "grant",
        [{"execution_id": key, "receipt": receipt}],
        runner_public,
        platform,
        now,
    )
    return envelope(private, snap.model_dump())


async def readback(path, digest, public, revision, *, url=URL):
    with closing(connect(path)) as db:
        row = db.execute(
            "SELECT * FROM submissions WHERE digest=?", (digest,)
        ).fetchone()
        if row["state"] == "reviewing":
            advance(db, digest, "reviewing", "publishing", revision=revision)
        else:
            ensure(row["revision"] == revision)
        now = time.time()
        published = checked(await exchange("GET", url), public, None, now)
        ensure(
            published.revision == revision
            and any(
                g.execution_id == row["execution_id"] and g.combo.current
                for g in published.grants
            )
        )
        ensure(
            not any(
                d.execution_id == row["execution_id"] and d.action == "disable"
                for d in published.decisions
            )
        )
        advance(db, digest, "publishing", "published")
