"""Account projections. Host programs and credential storage have no public DTO here."""

from fastapi import Request
from pydantic import ValidationError

import contracts as c
from db import harness_v2, now, remote_request, require
from harness_plugins import compat
from harness_plugins import preferences as settings_v2
from harness_plugins.contracts import Features
from harness_plugins.registry import BUILTINS
from identity.admin import Match
from identity.common import Revocation, audit, revision
from identity.contracts import Activation
from maintenance import preferences
from personal_connections.contracts import Page
from personal_credentials import Manifest, VaultError
from personal_credentials.models import HARNESSES


def page(manifest: Manifest):
    return c.PersonalPage(
        harness_id=manifest.harness_id,
        enabled=manifest.enabled,
        revision=manifest.revision,
        connections=[
            c.PersonalConnection(
                id=item.connection_id,
                revision=item.revision,
                alias=item.alias,
                kind=item.kind,
                provider=item.provider,
                enabled=item.enabled,
                remote_allowed=item.remote_allowed,
                needs_reauth=item.needs_reauth,
                pending_approval=item.pending_approval,
                endpoint_id=item.endpoint_id,
            )
            for item in manifest.connections
        ],
    )


def global_enabled(auth, h):
    row = auth.db.execute(
        "SELECT enabled FROM harness_policy WHERE harness_id=?", (h,)
    ).fetchone()
    return bool(row and row[0])


def personal_state(runtime, h):
    auth = runtime.gateway.auth
    require(
        h in HARNESSES or (h == "fake" and auth.cfg.provider == "fake"),
        "NOT_FOUND",
        404,
    )
    return runtime.gateway.tasks.vault(runtime.jobs).list(h)


def capabilities(runtime):
    jobs = runtime.jobs
    auth = runtime.gateway.auth
    result = []
    for h, adapter in jobs.providers.items():
        enabled = global_enabled(auth, h)
        personal = False
        caps = {}
        try:
            personal = personal_state(runtime, h).enabled
            if not enabled:
                reason = "GLOBAL_DISABLED"
            elif not personal:
                reason = "PERSONAL_DISABLED"
            elif not runtime.gateway.tasks.enabled(jobs, h):
                reason = "HARNESS_UNAVAILABLE"
            elif (caps := adapter.caps).get("auth_status") != "authenticated":
                reason = "LOGIN_REQUIRED"
            elif caps.get("connection_status") != "connected":
                reason = "DISCONNECTED"
            else:
                reason = None
        except VaultError:
            reason = "VAULT_UNAVAILABLE"
        data = {
            "harness_id": h,
            "search_available": False,
            "supports_logout": False,
            "connection_status": "disconnected",
            "connection_message": None,
            "auth_status": "unknown",
            "auth_account": None,
            "default_model": None,
            "default_effort": None,
            "supported_usage_fields": {
                "context": False,
                "week": False,
                "five_hour": False,
            },
            "files": None,
            "models": [],
            "checked_at": now(),
        }
        if not reason:
            data.update(
                {
                    k: v
                    for k, v in caps.items()
                    if k in c.HarnessFields.model_fields
                    and k not in {"harness_id", "auth_account", "connection_message"}
                }
            )
            data["models"] = [
                {k: v for k, v in model.items() if k in c.PersonalModel.model_fields}
                for model in caps["models"]
                if model["available"]
            ]
        result.append(
            dict(
                data,
                global_enabled=enabled,
                personal_enabled=personal,
                available=not reason,
                reason=reason,
            )
        )
    if harness_v2.get():
        for entry in result:
            h = entry["harness_id"]
            spec = BUILTINS.get(h)
            features = spec.features if spec else Features("single", "flat", ())
            entry.update(
                display_name=spec.display_name if spec else "Fake",
                icon_key=spec.icon_key if spec else "fake",
                features=features.public(),
            )
            methods = entry["features"]["methods"]
            if "login" in methods:
                service = runtime.gateway.connections
                program = service.programs.get(h)
                if (
                    not program
                    or (features.local_login and remote_request.get())
                    or not service.driver.supports_login(h, program)
                ):
                    methods.remove("login")
            for model in entry["models"]:
                model.update(
                    supports_summary=features.supports_summary,
                    supports_title=features.supports_title,
                )
        return {"harnesses": result}
    primary = compat.legacy_id(jobs)
    old = next((entry for entry in result if entry["harness_id"] == primary), None)
    if old is None:
        old = {
            "harness_id": primary,
            "models": [],
            "available": False,
            "reason": "HARNESS_UNAVAILABLE",
            "global_enabled": False,
            "personal_enabled": False,
            "search_available": False,
            "supports_logout": False,
            "connection_status": "disconnected",
            "connection_message": None,
            "auth_status": "unknown",
            "auth_account": None,
            "default_model": None,
            "default_effort": None,
            "supported_usage_fields": {
                "context": False,
                "week": False,
                "five_hour": False,
            },
            "files": None,
            "checked_at": now(),
        }
    return {**old, "harnesses": result}


def register(router, runtime):

    def view(data):
        if harness_v2.get():
            return settings_v2.public(data, runtime.jobs.providers)
        return compat.old_settings(runtime.jobs, data)

    @router.get("/settings", response_model=c.PersonalSettingsV2 | c.PersonalSettings)
    async def settings():
        return await runtime.jobs.db.read(lambda d: view(preferences(d)))

    @router.patch("/settings", response_model=c.PersonalSettingsV2 | c.PersonalSettings)
    async def patch(
        body: c.PersonalPatchV2 | c.PersonalPatch, req: Request, match: Match = None
    ):
        jobs = runtime.jobs
        expected = None
        modern = harness_v2.get()
        data = body.model_dump(exclude_unset=True)
        try:
            (c.PersonalPatchV2 if modern else c.PersonalPatch).model_validate(data)
        except ValidationError:
            require(False, "VALIDATION_ERROR", 422)
        if modern:
            require(len(req.headers.getlist("if-match")) <= 1, "VALIDATION_ERROR", 422)
            expected = revision(match)

        def update(d):
            current = preferences(d)
            if modern:
                require(current["settings_revision"] == expected, "REVISION_CONFLICT")
                edits = data
            else:
                edits = compat.convert(jobs, current, data)
            updated = settings_v2.merge(jobs, current, edits, legacy=not modern)
            return view(preferences(d, updated))

        return await jobs.db.call(update)

    @router.get(
        "/capabilities", response_model=c.CapabilitiesV2 | c.AccountCapabilities
    )
    async def read_capabilities():
        return capabilities(runtime)

    @router.get("/connection/fake", response_model=c.PersonalPage)
    async def fake_page():
        return page(personal_state(runtime, "fake"))

    @router.patch(
        "/connection/{harness_id}/activation", response_model=Page | c.PersonalPage
    )
    async def activate(
        harness_id: str, body: Activation, req: Request, match: Match = None
    ):
        auth = runtime.gateway.auth
        expected = revision(match)
        vault = runtime.gateway.tasks.vault(runtime.jobs)

        def response(manifest):
            if harness_id == "fake":
                return page(manifest)
            return runtime.gateway.connections.page(
                vault,
                req.scope["curio.principal"],
                harness_id,
                reader_ready=runtime.jobs.broker.ready,
            )

        previous = changed = None
        try:
            async with auth.write(req.scope) as (db, when):
                previous = personal_state(runtime, harness_id)
                require(expected == previous.revision, "REVISION_CONFLICT")
                require(
                    not body.enabled or global_enabled(auth, harness_id),
                    "PERMISSION_DENIED",
                    403,
                )
                audit(
                    db,
                    req.scope,
                    when,
                    "personal.enable" if body.enabled else "personal.disable",
                    target=harness_id,
                )
                if previous.enabled == body.enabled:
                    return response(previous)
                changed = vault.set_enabled(
                    previous.harness_id, body.enabled, expected_revision=expected
                )
        except BaseException:
            if changed is not None and previous is not None:
                vault.rollback_activation(changed, previous)
            raise
        auth.on_revoke(
            Revocation(
                "connection",
                user_id=runtime.handle.owner,
                harness_id=harness_id,
                cancel_work=not body.enabled,
            )
        )
        return response(changed)
