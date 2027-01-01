"""Account projections. Host programs and credential storage have no public DTO here."""

from fastapi import Request

import contracts as c
import project_choices
from chat_groups import GROUPS
from db import Fault, current_principal, now, remote_request, require
from development import bindings
from harness_plugins import preferences as settings_v2
from harness_plugins.contracts import Features
from harness_plugins.registry import BUILTINS
from identity.admin import Match
from identity.common import revision
from identity.contracts import Activation
from identity.policy import activate_harness
from maintenance import preferences
from personal_connections import paging
from personal_connections.actions import Actions
from personal_connections.contracts import ModelQuery, Page
from personal_connections.native import STARTUP_DELAYS
from personal_credentials import Manifest, VaultError
from personal_credentials.models import HARNESSES

from . import settings_preview, version_advice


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
    if runtime.demo:
        return runtime.demo.manifest(h)
    return runtime.gateway.tasks.vault(runtime.jobs).list(h)


def capabilities(runtime, *, only=None, query=None, origin=None, first_use=False, include_previews=False):
    jobs = runtime.jobs
    auth = runtime.gateway.auth
    result = []
    previews = {}
    for h, adapter in jobs.providers.items():
        if only and h != only:
            continue
        enabled = global_enabled(auth, h)
        personal = False
        manifest = None
        caps = {}
        labels = []
        directory = runtime.gateway.connections.directory(
            runtime.demo.vault.owner_id if runtime.demo else runtime.handle.owner
        )
        state = "ready" if runtime.demo else directory.summary(h)
        try:
            manifest = personal_state(runtime, h)
            if runtime.demo and manifest:
                # An unrelated administrator connection can be refreshing or require login.
                # Never surface its state on the shared account.
                states = {
                    directory.status(h, c.connection_id) for c in manifest.connections
                }
                if states and "ready" not in states:
                    state = next(
                        (s for s in ("refreshing", "loading", "stale") if s in states),
                        "failed",
                    )
            personal = bool(manifest and manifest.enabled)
            if first_use and not runtime.demo and h in HARNESSES and personal:
                # Include connections outside the first model page, never their credentials.
                projected = runtime.gateway.connections.native.project(manifest)
                labels = [
                    item.alias for item in projected.connections if item.enabled
                ]
            if not enabled or not personal:
                reason = "PERSONAL_DISABLED"
            elif not runtime.gateway.tasks.enabled(jobs, h):
                reason = "HARNESS_UNAVAILABLE"
            elif (
                caps := adapter.capabilities(query=query, origin=origin)
                if query and h != "fake"
                else adapter.caps
            ).get("auth_status") != "authenticated":
                errors = {
                    code
                    for (name, cid), code in directory.errors.items()
                    if name == h
                    and code
                    and (
                        not runtime.demo
                        or any(c.connection_id == cid for c in manifest.connections)
                    )
                }
                if state in ("refreshing", "loading"):
                    reason = "CATALOG_LOADING"
                elif errors == {"LOGIN_REQUIRED"} or any(
                    c.needs_reauth for c in manifest.connections
                ):
                    reason = "LOGIN_REQUIRED"
                elif errors:
                    reason = "CATALOG_UNAVAILABLE"
                else:
                    reason = "DISCONNECTED"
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
        if query and h != "fake":
            if not reason and "catalog" in caps:
                data["catalog"] = caps["catalog"]
            else:
                data.update(
                    paging.page(
                        data["models"],
                        (
                            runtime.handle.owner,
                            runtime.handle.library_id,
                            h,
                            "capabilities",
                        ),
                        query,
                    )
                )
        result.append(
            dict(
                data,
                catalog_state=state,
                connection_labels=labels,
                global_enabled=enabled,
                personal_enabled=enabled and personal,
                available=not reason,
                reason=reason,
            )
        )
        if include_previews and manifest and h in HARNESSES and reason != "VAULT_UNAVAILABLE":
            previews[h] = settings_preview.project(runtime, result[-1], manifest)
    for entry in result:
        h = entry["harness_id"]
        spec = BUILTINS.get(h)
        features = spec.features if spec else Features("single", "flat", ())
        entry.update(
            display_name=spec.display_name if spec else "Fake",
            icon_key=spec.icon_key if spec else "fake",
            features=features.public(),
        )
        if spec and not runtime.demo:
            from development.provider import available

            entry["development_available"] = available(runtime, spec)
            if entry["development_available"]:
                entry["development_files"] = jobs.tool_env.files_capability()
        if runtime.demo:
            entry["features"]["methods"] = []
            entry["supported_usage_fields"] = {
                "context": True,
                "week": False,
                "five_hour": False,
            }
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
    response = {"harnesses": result}
    if previews:
        response["settings_previews"] = previews
    return response


def register(router, runtime):

    def view(d, data):
        who = current_principal.get()
        assert who
        return settings_v2.public(
            dict(data, approval_mode=settings_v2.approval_mode(d, who, data)),
            runtime.jobs.providers,
        )

    @router.get("/settings", response_model=c.PersonalSettingsV2)
    async def settings():
        return await runtime.jobs.db.read(lambda d: view(d, preferences(d)))

    @router.patch("/settings", response_model=c.PersonalSettingsV2)
    async def patch(body: c.PersonalPatchV2, req: Request, match: Match = None):
        jobs = runtime.jobs
        require(len(req.headers.getlist("if-match")) <= 1, "VALIDATION_ERROR", 422)
        expected = revision(match)
        data = body.model_dump(exclude_unset=True)
        who = current_principal.get()
        assert who
        if "voice_input" in data:
            require(who.site.entry == "local" and not runtime.demo, "PERMISSION_DENIED", 403)
        mode = data.pop("approval_mode", None) if runtime.demo else None
        if runtime.demo:
            require(
                all(
                    "hidden_models" not in change
                    for change in data.get("harness_preferences", {}).values()
                ),
                "PERMISSION_DENIED",
                403,
            )
        if "configuration_model" in data:
            from account_programs.maintenance import check

            check(runtime.gateway.auth, req.scope)

        def update(d):
            current = preferences(d)
            require(current["settings_revision"] == expected, "REVISION_CONFLICT")
            if selection := data.pop("composer_choice", None):
                require(not data, "VALIDATION_ERROR", 422)
                pid = selection.pop("project_id")
                h = selection.pop("harness_id")
                require(h in jobs.providers, "VALIDATION_ERROR", 422)
                choice = selection if selection["model"] else None
                development = False
                if pid not in GROUPS:
                    d.get("projects", pid)
                    development = bool(bindings.read(d, pid))
                if choice:
                    provider = jobs.resolve(h, development=development)
                    jobs.check_visible(provider, current, choice["model"])
                    provider.validate(choice["model"], choice["effort"])
                    managed = provider.managed if development else provider
                    if bindings.is_native(choice["model"]) or (
                        hasattr(managed, "resolve")
                        and managed.resolve(choice["model"])[1].get("catalog_status")
                        == "unconfirmed"
                    ):
                        choice = None
                project_choices.remember_project(d, pid, h, choice, now())
                if development:
                    return view(d, current)
                patch = (
                    {"harness_preferences": {h: {"default": choice}}} if choice else {}
                )
                updated = settings_v2.merge(jobs, current, patch)
                updated.update(last_root_harness_id=h, last_root_combo=choice)
                return view(d, preferences(d, updated))
            updated = settings_v2.merge(jobs, current, data)
            if mode and mode != settings_v2.approval_mode(d, who):
                auth = runtime.gateway.auth
                session = auth.by_id(who.session_id)
                require(session is not None, "SESSION_INVALID", 401)
                settings_v2.set_demo_mode(
                    d, who, mode, auth.clock(), session["absolute_expires_at"]
                )
                updated["settings_revision"] = expected + 1
            return view(d, preferences(d, updated))

        saved = await jobs.db.call(update)
        if "approval_mode" in data and saved["settings_revision"] != expected:
            jobs.emit(
                {
                    "type": "approval_mode.changed",
                    "settings_revision": saved["settings_revision"],
                }
            )
        return saved

    @router.post("/admin/harness-qualifications/compare", response_model=bool)
    async def compare(body: version_advice.Comparison, req: Request):
        return await version_advice.compare(runtime, req.scope, body)

    @router.get("/capabilities", response_model=c.CapabilitiesV2)
    async def read_capabilities(req: Request, first_use: bool = False):
        paged = req.scope.get("curio.paged")
        who = req.scope["curio.principal"]
        gateway = runtime.gateway
        programs = gateway.programs
        automatic = programs.automatic if who.role == "admin" else None
        programs_pending = (
            automatic.batch | automatic.work.keys() if first_use and automatic else set()
        )
        refresh = gateway.connections.refresh
        booting = first_use and who.user_id in refresh.boot_queueing
        # Wait for program discovery before offering its connections. The queue
        # reuses finished checks for the same source and program revision.
        for h in () if runtime.demo else HARNESSES:
            if first_use and (booting or h in programs_pending):
                continue
            try:
                Actions(runtime, req, h).discover()
            except (VaultError, Fault):
                pass
        data = capabilities(
            runtime,
            include_previews=(
                paged and not first_use and not runtime.demo and "harness.manage" in who.permissions
            ),
            query=ModelQuery(view="capabilities") if paged else None,
            first_use=first_use and who.role == "admin",
        )
        for entry in data["harnesses"]:
            h = entry["harness_id"]
            if h == "fake":
                continue
            if not paged:
                paging.legacy(entry["models"])
        if who.role == "admin":
            if first_use:
                data["progressive_discovery"] = True
                pending = programs_pending | {
                    h for owner, h, _ in refresh.pending if owner == who.user_id
                }
                if gateway.connections.native.active(who.user_id):
                    pending.update(gateway.connections.native.refreshing)
                if booting:
                    pending.update(HARNESSES)
                for entry in data["harnesses"]:
                    h = entry["harness_id"]
                    if h in HARNESSES:
                        entry["discovery_pending"] = h in pending
                        if h in pending:
                            attempt = gateway.connections.native.attempts.get(h)
                            if attempt:
                                entry["discovery_attempt"] = attempt
                                entry["discovery_limit"] = len(STARTUP_DELAYS)
                        entry["program_detected"] = h in programs.current or bool(
                            automatic and h in automatic.detected
                        )
                        if (
                            h not in pending
                            and entry["personal_enabled"]
                            and not entry["available"]
                            and not entry.get("connection_labels")
                        ):
                            reason = gateway.connections.native.first_use_reason(
                                who.user_id, h, programs.current.get(h)
                            )
                            if reason:
                                entry["reason"] = reason
            data["activation_pending"] = bool(automatic and automatic.pending())
            if automatic:
                for entry in data["harnesses"]:
                    h = entry["harness_id"]
                    if h in HARNESSES and not entry["available"]:
                        entry["automatic_setup"] = bool(
                            h in automatic.batch or automatic.status(h)
                        )
                        if (
                            first_use
                            and entry["program_detected"]
                            and not entry["discovery_pending"]
                            and entry["automatic_setup"]
                            and h not in programs.current
                        ):
                            entry["reason"] = "PROGRAM_NOT_READY"
            data["native_enabled"] = runtime.gateway.connections.native.active(
                who.user_id
            )
        return data

    @router.get("/connection/fake", response_model=c.PersonalPage)
    async def fake_page():
        return page(personal_state(runtime, "fake"))

    @router.patch(
        "/connection/{harness_id}/activation", response_model=Page | c.PersonalPage
    )
    async def activate(
        harness_id: str, body: Activation, req: Request, match: Match = None
    ):
        gateway = runtime.gateway
        manifest = await activate_harness(
            gateway.auth, req.scope, harness_id, body.enabled, personal=revision(match)
        )
        if harness_id == "fake":
            return page(manifest)
        if body.enabled:
            gateway.connections.refresh.offer(runtime.handle.owner, harness_id, native=True)
        return Actions(runtime, req, harness_id).page()
