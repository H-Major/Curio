"""Qualify one pinned local candidate. Never fetch a primary, submit, or reinstate."""

import asyncio
from contextlib import suppress
from types import SimpleNamespace

from db import Fault, require, uid
from harness_plugins.registry import BUILTINS
from harness_versions import metadata as md

from . import helpers, maintenance
from .acceptance import Request
from .compatibility import interval
from .ledger import machine, owner
from .receipts import SUITE


def covered(service, program):
    """Check the actual dependency set. Only trusted single-component ranges apply."""
    key, _, reason = service.decision(program)
    require(
        key and reason not in ("revoked", "reconciling", "resume_required"),
        "PROGRAM_UNQUALIFIED",
        503,
    )
    if reason == "qualified":
        return True
    h = program.harness_id
    if reason == "retest_required" or BUILTINS.require(h).program.targets:
        return False
    bounds = interval(service, h, machine(), program, confirmed=True)
    return bool(bounds and bounds.covered)


async def report_for(service, actor):
    h, key = actor.program.harness_id, actor.key
    for row in service.db.execute(
        "SELECT id FROM hq_reports WHERE execution_id=? ORDER BY rowid DESC", (key,)
    ):
        with suppress(*helpers.FAILURES):
            if not service.report(row[0])["reason"]:
                return row[0]

    digest = md.digest(["automatic", SUITE, key, service.programs.catalog[h].revision])
    last = service.db.execute(
        "SELECT reason FROM hq_items WHERE work_key=? ORDER BY rowid DESC LIMIT 1",
        (digest,),
    ).fetchone()
    require(not last or last[0] != "test_failed", "PROGRAM_INCOMPATIBLE", 422)
    job = uid()
    async with maintenance.commit(service.auth, actor) as (db, now):
        db.execute(
            "INSERT INTO hq_jobs VALUES(?,?,?,?,?,'running',1,?,?)",
            (job, *owner(actor), now, now),
        )
        db.execute(
            "INSERT INTO hq_items(id,job_id,harness_id,stage,work_key,execution_id,progress) VALUES(?,?,?,'queued',?,?,0)",
            (uid(), job, h, digest, key),
        )
    task = asyncio.create_task(
        service.run(actor, digest, h, key, Request(True, None, None, None))
    )
    service.work[digest] = task
    try:
        await task
    finally:
        service.work.pop(digest, None)
    item = service.one(
        "SELECT stage,reason,report_id FROM hq_items WHERE job_id=?", job
    )
    if item["stage"] != "passed":
        if item["reason"] == "test_failed":
            raise Fault("PROGRAM_INCOMPATIBLE", 422)
        if item["stage"] == "cancelled":
            raise Fault("INSTALL_CANCELLED", 409)
        raise Fault("ACCEPTANCE_UNAVAILABLE", 503)
    return item["report_id"]


async def qualify(service, admin, program, guard, verify):
    key, _, _ = service.decision(program)
    if covered(service, program):
        return
    actor = maintenance.LocalAcceptance(
        service.auth, admin, program, key, guard, verify
    )
    report = await report_for(service, actor)
    await verify()
    if service.allows(program):
        return report, key
    # Bind the same signed report to the instance, without the manual deployment
    # path (which may fetch missing components or change the selection).
    async with maintenance.commit(service.auth, actor):
        preview_id = service.make_preview(
            actor,
            SimpleNamespace(
                action="grant", deploy=False, items=[SimpleNamespace(report_id=report)]
            ),
        )
        preview = service.preview(actor, preview_id)
        op = service.reserve(
            actor,
            SimpleNamespace(preview_id=preview_id, preview_digest=preview["digest"]),
            preview["base_revision"],
        )
    await service.publish(actor, op, preview)
    require(service.allows(program), "ACCEPTANCE_UNAVAILABLE", 503)
    return report, key
