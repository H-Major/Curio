"""Opt-in, whitelisted submissions. No project credentials in the Web API."""

import asyncio
import hashlib
import hmac
import os
import secrets
from pathlib import Path
from typing import Literal

import httpx
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from contracts import Contract
from db import require, uid
from harness_versions import metadata as md
from identity.common import audit

from . import helpers, maintenance
from .execution import checked, verify
from .ledger import Ledger

# Provisioned by a reviewed project release, never from a browser or server response.
CONFIG = md.EMBEDDED.with_name("execution-authority.json")
URL = md.CATALOG_URL.removesuffix("catalog.json") + "execution.json"


LOCAL = "local://curio-review"
LOCAL_KEYS = Path.home() / ".local/state/curio/harness-review/public.json"


def local_socket():
    return Path("/run/user") / str(os.getuid()) / "curio-review/control.sock"


def local_review():
    if CONFIG.exists() or not hasattr(os, "getuid") or not LOCAL_KEYS.is_file():
        return False
    directory = local_socket().parent
    return (
        directory.is_dir()
        and directory.stat().st_uid == os.getuid()
        and not directory.stat().st_mode & 0o077
        and local_socket().is_socket()
    )


class Receipt(Contract):
    application_id: str
    payload_digest: md.Digest
    state: Literal[
        "submitted",
        "retesting",
        "reviewing",
        "publishing",
        "published",
        "returned",
        "blocked",
    ]
    sequence: md.Number
    reason: (
        Literal[
            "unsupported",
            "source_unavailable",
            "test_failed",
            "file_mismatch",
            "withdrawn",
        ]
        | None
    )
    execution_id: md.Digest | None
    execution_revision: md.Number | None
    install_revision: md.Number | None
    issued_at: md.Number


def authority():
    data = md.strict_json(CONFIG.read_bytes())
    signed = data["signed"]
    Ed25519PublicKey.from_public_bytes(
        bytes.fromhex(md.PUBLIC.read_text().strip())
    ).verify(
        bytes.fromhex(data["signature"]),
        b"curio.execution.authority.v1\0" + md.canonical(signed),
    )
    if not signed["url"].startswith("https://"):
        raise ValueError("project service")
    return signed


async def exchange(method, url, token=None, payload=None):
    transport = None
    if url.startswith(LOCAL + "/"):
        require(local_review(), "SERVICE_UNAVAILABLE", 503)
        transport = httpx.AsyncHTTPTransport(uds=str(local_socket()), trust_env=False)
        url = "http://localhost" + url[len(LOCAL):]
    headers = {"Authorization": "Bearer " + token} if token else {}
    async with (
        httpx.AsyncClient(
            trust_env=False, timeout=12, follow_redirects=False, transport=transport
        ) as client,
        client.stream(method, url, json=payload, headers=headers) as response,
    ):
        response.raise_for_status()
        data = bytearray()
        async for chunk in response.aiter_bytes():
            data.extend(chunk)
            require(len(data) <= md.MAX_SIZE, "SERVICE_UNAVAILABLE", 503)
        return md.strict_json(bytes(data))


class ProjectReview(Ledger):
    last_fetch = 0
    fetching = False

    def submitted_to(self, publication_id):
        original = self.one(
            """SELECT payload FROM hq_previews JOIN hq_publications
            ON hq_publications.preview_id=hq_previews.id WHERE hq_publications.id=?""",
            publication_id,
        )
        return md.strict_json(original["payload"].encode())["recipient"]

    def publication(self, id):
        result = super().publication(id)
        if result["scope"] == "project":
            result["local"] = self.submitted_to(id) == LOCAL
        return result

    def project_key(self):
        return authority()["execution"]

    def project_available(self):
        try:
            return local_review() or (CONFIG.is_file() and authority()["expires"] > self.now)
        except (*helpers.FAILURES, httpx.HTTPError):
            return False

    def recipient(self):
        return LOCAL if local_review() else authority()["url"]

    @staticmethod
    def outbound(combination):
        return dict(
            schema=1,
            **{
                k: combination[k]
                for k in ("harness_id", "machine", "arch", "driver_abi", "sandbox_abi")
            },
            release=[
                {"component": c["name"], "version": c["version"]}
                for c in combination["components"]
                if c["role"] in ("cli", "adapter")
            ],
        )

    async def refresh_project(self, trigger):
        if (
            not CONFIG.is_file()
            or self.fetching
            or not self.project_available()
            or self.resolver.suspended
            or (trigger != "manual" and self.last_fetch + 86400 > self.now)
        ):
            return
        self.fetching = True
        self.last_fetch = self.now
        try:
            envelope = await exchange("GET", URL)
            signed = checked(
                envelope, self.project_key(), None, self.now, self.snapshot("project")
            )
            require(
                self.now < signed.expires_at <= authority()["expires"]
                and signed.generation == authority()["generation"],
                "STATE_CONFLICT",
            )
            async with self.auth.store.gate:
                with self.auth.store.transaction():
                    self.install_head(signed, envelope)
            await self.activate(signed)
        except (*helpers.FAILURES, httpx.HTTPError):
            # Keep the last verified head including all negative decisions.
            return
        finally:
            self.fetching = False

    async def submit(self, actor, id, preview):
        for change, payload in zip(
            preview["changes"], preview["outbound"], strict=True
        ):
            h = change["harness_id"]
            try:
                async with maintenance.commit(self.auth, actor) as (db, now):
                    self.preview(actor, preview["id"], consumed=True)
                    require(self.project_available() and self.recipient() == preview["recipient"], "SERVICE_UNAVAILABLE", 503)
                    app = uid()
                    db.execute(
                        """UPDATE hq_publication_items SET application_id=?,payload_digest=?,credential_ref=?,state='reconciling'
                        WHERE publication_id=? AND harness_id=?""",
                        (app, md.digest(payload), secrets.token_hex(32), id, h),
                    )
                    audit(db, actor, now, "hq.submit", target=app)
                await self.receive_status(app, payload)
            except (*helpers.FAILURES, httpx.HTTPError):
                async with self.auth.store.gate:
                    with self.auth.store.transaction() as db:
                        db.execute(
                            """UPDATE hq_publication_items SET reason='project_unavailable',
                            state=CASE WHEN application_id IS NULL THEN 'blocked' ELSE 'reconciling' END
                            WHERE publication_id=? AND harness_id=?""",
                            (id, h),
                        )
                        self.aggregate(id)

    def aggregate(self, id):
        states = {
            x[0]
            for x in self.db.execute(
                "SELECT state FROM hq_publication_items WHERE publication_id=?", (id,)
            )
        }
        self.db.execute(
            "UPDATE hq_publications SET state=?,updated_at=? WHERE id=?",
            (states.pop() if len(states) == 1 else "partial", self.now, id),
        )

    async def receive_status(self, app, payload=None):
        require(self.project_available(), "SERVICE_UNAVAILABLE", 503)
        row = self.one("SELECT * FROM hq_publication_items WHERE application_id=?", app)
        require(row["credential_ref"], "STATE_CONFLICT")
        token = hmac.new(
            self.auth.store.secret,
            b"curio.project.query.v1\0"
            + app.encode()
            + bytes.fromhex(row["credential_ref"]),
            hashlib.sha256,
        ).hexdigest()
        recipient = self.submitted_to(row["publication_id"])
        require(self.recipient() == recipient, "STATE_CONFLICT")
        local = recipient == LOCAL
        keys = md.strict_json(LOCAL_KEYS.read_bytes()) if local else authority()
        result = await exchange(
            "PUT" if payload else "GET",
            recipient + "/v1/requests/" + app,
            token,
            payload,
        )
        verify(keys["receipt"], result["signed"], result["signature"])
        r = Receipt.model_validate(result["signed"])
        require(
            r.application_id == app
            and r.payload_digest == row["payload_digest"]
            and r.issued_at <= self.now
            and r.sequence >= (row["sequence"] or 0),
            "STATE_CONFLICT",
        )
        if r.sequence == row["sequence"]:
            return
        if r.state == "published":
            if local:
                # A development review is never an installation-wide or public grant.
                s = checked(await exchange("GET", LOCAL + "/execution.json"), keys["execution"], None, self.now)
            else:
                await self.refresh_project("manual")
                s = self.snapshot("project")
            require(
                s
                and s.expires_at > self.now
                and r.execution_revision
                and s.revision >= r.execution_revision
                and r.execution_id == row["execution_id"]
                and any(
                    g.execution_id == r.execution_id and g.valid_until > self.now
                    for g in s.grants
                )
                and (
                    not r.install_revision
                    or self.programs.catalog[row["harness_id"]].revision
                    >= r.install_revision
                ),
                "STATE_CONFLICT",
            )
        async with self.auth.store.gate:
            with self.auth.store.transaction() as db:
                db.execute(
                    """UPDATE hq_publication_items SET state=?,sequence=?,revision=?,reason=?,credential_ref=?
                   WHERE application_id=? AND coalesce(sequence,0)<?""",
                    (
                        r.state,
                        r.sequence,
                        r.execution_revision,
                        r.reason,
                        None
                        if r.state in ("published", "blocked", "returned")
                        else row["credential_ref"],
                        app,
                        r.sequence,
                    ),
                )
                self.aggregate(row["publication_id"])

    async def read_publication(self, id):
        self.publication(id)
        pending = self.db.execute(
            """SELECT application_id FROM hq_publication_items
            WHERE publication_id=? AND application_id IS NOT NULL AND state NOT IN ('published','returned','blocked')""",
            (id,),
        )
        await asyncio.gather(
            *(self.receive_status(r[0]) for r in pending), return_exceptions=True
        )
        return self.publication(id)
