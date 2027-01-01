"""Async maintenance retains an actor and origin generation, never request headers."""

import asyncio
import sqlite3
from contextlib import AsyncExitStack, asynccontextmanager, suppress

from db import Fault, file_io, require
from harness_versions import staging
from harness_versions.models import Attempt
from identity.common import audit

from . import selection
from .models import Selection


class LocalAcceptance(dict):
    """Server only. No web principal, download permission or deployment authority."""

    def __init__(self, auth, admin, program, key, guard, verify):
        from db import uid

        super().__init__({"curio.request_id": uid()})
        self.auth = auth
        self.admin = admin
        self.program = program
        self.key = key
        self.guard = guard
        self.verify = verify


def actor(scope):
    return {
        k: scope[k]
        for k in (
            "curio.generation",
            "curio.principal",
            "curio.site",
            "curio.request_id",
        )
        if k in scope
    }


def can_manage(scope):
    return "harness.manage" in scope["curio.principal"].permissions


def check(auth, scope):
    if isinstance(scope, LocalAcceptance):
        require(scope.auth is auth, "PERMISSION_DENIED", 403)
        scope.guard()
        return
    who = scope["curio.principal"]
    require(auth.live(who) and auth.same_entry(scope), "SESSION_INVALID", 401)
    require(who.role == "admin" and can_manage(scope), "PERMISSION_DENIED", 403)


@asynccontextmanager
async def commit(auth, scope):
    async with auth.store.gate:
        with auth.store.transaction() as db:
            check(auth, scope)
            yield db, auth.clock()


async def record(auth, scope, event, result, h=None):
    with suppress(sqlite3.Error, Fault):
        async with auth.store.gate:
            with auth.store.transaction() as db:
                audit(db, scope, auth.clock(), event, target=h, result=result)


async def attempts(plans, choices, progress, activate):
    revision = plans.catalog.revision
    for index, choice in enumerate(choices):
        plans.catalog.ensure(revision)
        total, cached = choice.sizes(plans.root, plans.source)
        progress.stage = "preparing"
        progress.attempt = index + 1
        progress.total = total
        progress.downloaded = cached
        progress.source = None
        progress.detail = None
        progress.restarted = False
        progress.attempts.append(
            Attempt(versions=choice.versions(), total=total - cached)
        )
        try:
            async with AsyncExitStack() as stack:
                files = {}
                if choice.release:
                    files = await stack.enter_async_context(
                        staging.staged(
                            plans.root,
                            plans.catalog,
                            choice.release,
                            choice.components,
                            plans.source,
                            progress,
                        )
                    )
                    await file_io(selection.seal, plans.root, files)
                progress.cancellable = False
                progress.stage = "checking"
                await activate(plans.after(choice, files), revision, stack)
            progress.stage = "completed"
            return
        except Fault as exc:
            if (
                progress.stage == "switching"
                or exc.code
                not in {
                    "INSTALL_MISSING",
                    "INSTALL_INCOMPATIBLE",
                    "PROGRAM_INCOMPATIBLE",
                }
                or choice.operation != "install"
                or index + 1 >= len(choices)
            ):
                raise
            progress.attempts[-1].error = exc.code
            progress.reason = exc.code


async def execute(
    service,
    scope,
    plans,
    choices,
    progress,
    expected_revision,
    *,
    repair=False,
    latest=False,
):
    h = plans.harness
    event = "program." + progress.operation

    async def activate(history, revision, stack):
        new = (
            Selection(source=plans.source)
            if repair
            else service.selection[h].model_copy(deep=True)
        )
        new.history = history
        await service.publish(
            scope, h, new, event, revision, progress, stack, repair=repair
        )

    try:
        check(service.auth, scope)
        plans.catalog.ensure(expected_revision)
        if latest:
            from .latest import install

            await install(service, scope, plans, progress, expected_revision)
        else:
            await attempts(plans, choices, progress, activate)
    except asyncio.CancelledError:
        progress.stage = "cancelled"
        await record(service.auth, scope, event, "cancelled", h)
    except Exception as exc:  # noqa: BLE001 - never disclose process output or machine paths
        progress.stage = "failed"
        progress.error = staging.failure_code(exc)
        if progress.attempts:
            progress.attempts[-1].error = progress.error
        await record(service.auth, scope, event, progress.error, h)
    finally:
        progress.detail = None
        progress.cancellable = False
        service.blocked.discard(h)
