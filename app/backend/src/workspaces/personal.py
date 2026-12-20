"""Account projections. Host programs and credential storage have no public DTO here."""

from fastapi import Request

import contracts as c
import model_settings
from db import Fault, now, require
from identity.admin import Match
from identity.common import Revocation, audit, revision
from identity.contracts import Activation
from maintenance import preferences
from personal_credentials import Manifest, VaultError
from personal_credentials.models import HARNESSES
from providers import AgentProvider


class Unavailable(AgentProvider):
    """Inactive adapter. Opening a library cannot probe programs or host credentials."""

    def __init__(self, h: str):
        super().__init__()
        self.harness_id = h

    async def check(self, prefs):
        return self.caps

    async def open(self, search, *, mcp_servers=None):
        raise Fault("HARNESS_UNAVAILABLE", 503)

    async def generate(self, *args, **kwargs):
        raise Fault("HARNESS_UNAVAILABLE", 503)

    async def release(self, sid):
        pass

    async def close(self):
        pass


def view(data):
    return {
        key: value
        for key, value in data.items()
        if key in c.PersonalSettings.model_fields
    }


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
        try:
            personal = personal_state(runtime, h).enabled
            if not enabled:
                reason = "GLOBAL_DISABLED"
            elif not personal:
                reason = "PERSONAL_DISABLED"
            elif not runtime.gateway.tasks.enabled(jobs, h):
                reason = "HARNESS_UNAVAILABLE"
            elif adapter.caps.get("auth_status") != "authenticated":
                reason = "LOGIN_REQUIRED"
            elif adapter.caps.get("connection_status") != "connected":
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
                    for k, v in adapter.caps.items()
                    if k in c.HarnessFields.model_fields
                    and k not in {"harness_id", "auth_account", "connection_message"}
                }
            )
            data["models"] = [
                {k: v for k, v in model.items() if k in c.PersonalModel.model_fields}
                for model in adapter.caps["models"]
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
    return {**result[0], "harnesses": result}


def register(router, runtime):
    @router.get("/settings", response_model=c.PersonalSettings)
    async def settings():
        return view(await runtime.jobs.db.read(preferences))

    @router.patch("/settings", response_model=c.PersonalSettings)
    async def patch(body: c.PersonalPatch):
        jobs = runtime.jobs
        data = body.model_dump(exclude_unset=True)

        def update(d):
            if {
                "model",
                "effort",
                "hidden_models",
                "auxiliary_model",
                "auxiliary_effort",
            } & data.keys():
                jobs.resolve(jobs.provider.harness_id)
            model_settings.update_models(jobs, preferences(d), data)
            return view(preferences(d, data))

        return await jobs.db.call(update)

    @router.get("/capabilities", response_model=c.AccountCapabilities)
    async def read_capabilities():
        return capabilities(runtime)

    def reader(h):
        async def read_personal_page():
            return page(personal_state(runtime, h))

        return read_personal_page

    for h in (*HARNESSES, "fake"):
        router.add_api_route(
            "/connection/" + h,
            reader(h),
            methods=["GET"],
            response_model=c.PersonalPage,
            name=h + "_personal_page",
        )

    @router.patch("/connection/{harness_id}/activation", response_model=c.PersonalPage)
    async def activate(
        harness_id: str, body: Activation, req: Request, match: Match = None
    ):
        auth = runtime.gateway.auth
        expected = revision(match)
        vault = runtime.gateway.tasks.vault(runtime.jobs)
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
                    return page(previous)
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
        return page(changed)
