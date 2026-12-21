"""One request-bound adapter. Resolve all opaque selections in the caller's current catalog."""

from dataclasses import asdict

from db import Fault, current_principal, require
from harness_plugins.registry import BUILTINS
from identity.common import revision
from maintenance import preferences
from personal_credentials import Model

from . import contracts as dto
from . import login, profiles
from .driver import Verification
from .policy import bind, pending_approval, settings, target
from .profiles import valid
from .timing import InspectionExpired, inspection


class Actions:
    def __init__(self, runtime, req, h):
        self.h = h
        self.jobs = runtime.jobs
        self.service = runtime.gateway.connections
        self.who = req.scope["curio.principal"]
        self.request_id = req.scope["curio.request_id"]
        self.vault = runtime.gateway.tasks.vault(runtime.jobs)
        require(self.who.user_id == self.vault.owner_id, "NOT_FOUND", 404)
        settings(self.service.auth, h)

    def grant(self, match, cid=None, profile=None, *, execute=False, reauth=False):
        return bind(
            self.service,
            self.vault,
            self.who,
            self.request_id,
            self.h,
            revision(match),
            cid,
            profile,
            execute=execute,
            reauth=reauth,
        )

    def page(self, login_id=None):
        return self.service.page(
            self.vault, self.who, self.h, login_id, reader_ready=self.jobs.broker.ready
        )

    async def login(self, body, match):
        profile = profiles.login_profile(self.h, body)
        grant = self.grant(match, body.replace_id, profile, execute=True, reauth=True)
        profiles.check_duplicate(grant.check(), profile, grant.cid)
        flow = await login.begin(
            grant, prefer_browser=isinstance(body, dto.Codex) and body.prefer_browser
        )
        return self.page(flow.id)

    async def cancel(self, login_id):
        await login.cancel(login.find(self.service, self.who, self.h, login_id))
        return self.page()

    async def complete(self, body):
        flow = login.find(self.service, self.who, self.h, body.login_id)
        code = (
            profiles.require_key(body.code)
            if isinstance(body, dto.GoogleFinish)
            else None
        )
        await flow.complete(code)
        return self.page(flow.id)

    async def connect(self, body, match):
        profile, secret = profiles.connect(self.service.auth, self.h, body)
        grant = self.grant(match, body.replace_id, profile, execute=True, reauth=True)
        if BUILTINS.require(self.h).routes == "provider" and grant.cid:
            grant.profile = profiles.restore_custom(profile, grant.existing)
        await self.service.connect(grant, secret)
        return self.page()

    async def disconnect(self, cid, match):
        grant = self.grant(match, cid, reauth=True)
        await grant.commit(
            "connection.remove",
            lambda: self.vault.disconnect(
                self.h, cid, expected_revision=grant.expected
            ),
            interrupt=True,
        )
        return self.page()

    async def logout(self, match):
        manifest = self.vault.list(self.h)
        require(manifest.connections, "NOT_FOUND", 404)
        return await self.disconnect(manifest.connections[0].connection_id, match)

    async def allow_remote(self, cid, match):
        grant = self.grant(match, cid, reauth=True)
        item = grant.existing
        require(not item.intranet_pin, "PERMISSION_DENIED", 403)
        require(
            item and not item.remote_allowed and not item.needs_reauth, "STATE_CONFLICT"
        )
        target(self.service.auth, self.h, item, owner=self.who.user_id, remote=True)
        await grant.commit(
            "connection.allow-remote",
            lambda: self.vault.edit(
                self.h, cid, expected_revision=grant.expected, remote_allowed=True
            ),
        )
        return self.page()

    async def update(self, cid, body, match):
        enabled = body.enabled
        alias = getattr(body, "alias", None)
        models = getattr(body, "models", None)
        grant = self.grant(
            match,
            cid,
            execute=enabled is True,
            reauth=BUILTINS.require(self.h).routes != "provider",
        )
        old = grant.existing
        if models:
            valid(old.kind == "custom" and enabled is not True)
            models = profiles.models(models)
        if enabled is True and not old.enabled:
            await self.service.inspect(grant, alias=alias)
        elif enabled != old.enabled or alias or models:
            await grant.commit(
                "connection.disable" if enabled is False else "connection.edit",
                lambda: self.vault.edit(
                    self.h,
                    cid,
                    expected_revision=grant.expected,
                    enabled=enabled,
                    alias=alias,
                    models=models,
                ),
                interrupt=enabled is False,
            )
        return self.page()

    async def check(self):
        manifest = self.vault.list(self.h)
        require(
            manifest.enabled and settings(self.service.auth, self.h)[1],
            "PERMISSION_DENIED",
            403,
        )
        program = self.service.programs.get(self.h)
        require(
            program and self.service.driver.supports(self.h, program),
            "HARNESS_UNAVAILABLE",
            503,
        )
        timing = None
        try:
            async with inspection(self.service.auth.clock) as timing:
                for item in manifest.connections:
                    # A paused subscription must not prevent an independent
                    # provider on the same Harness from refreshing its catalog.
                    if (
                        item.enabled
                        and (item.remote_allowed or self.who.site.entry == "local")
                        and not item.needs_reauth
                        and not pending_approval(
                            self.service.auth, self.h, item, self.who
                        )
                        and self.service.driver.supports(self.h, program, item)
                    ):
                        grant = self.grant(
                            f'"{item.revision}"', item.connection_id, execute=True
                        )
                        await self.service.inspect(grant, timing=timing)
                        timing.check_stage = None
        except (TimeoutError, InspectionExpired):
            code = timing.timeout_code if timing else "CONNECTION_CHECK_TIMEOUT"
            raise Fault(code, 503) from None
        return self.page()

    def model(self, selection):
        adapter = self.jobs.providers.get(self.h)
        if adapter:
            for m in adapter.caps.get("models", []):
                if (
                    m.get("id") == selection
                    and m.get("connection_id")
                    and m.get("native_id")
                    and m.get("available")
                ):
                    return m
        raise Fault("NOT_FOUND", 404)

    async def efforts(self, cid, body, match):
        grant = self.grant(match, cid, execute=True)
        old = grant.existing
        require(old.enabled, "PERMISSION_DENIED", 403)
        levels = body.efforts
        if levels is not None:
            valid(levels and levels[0] == "default" and len(set(levels)) == len(levels))
        # AccessLock takes the system gate first and keeps settings CAS atomic
        # with this short metadata update. No driver call under either lock.
        async with self.jobs.db.lock:
            prefs = await self.jobs.db.transact(preferences, write=False)
            grant.check()
            model = self.model(body.model)
            require(model["connection_id"] == cid, "NOT_FOUND", 404)
            native = model["native_id"]
            overrides = old.effort_overrides.copy()
            if levels is None:
                overrides.pop(native, None)
                levels = model.get("original_efforts") or next(
                    (m.efforts for m in old.models if m.id == native), []
                )
            else:
                overrides[native] = levels
            for use in (
                prefs["harness_preferences"].get(self.h, {}).get("default"),
                prefs.get("title_config"),
                prefs.get("branch_summary"),
            ):
                if use and use.get("model") == body.model:
                    require(
                        (use.get("effort") or "default") in levels,
                        "OPENCODE_EFFORT_IN_USE",
                    )
            grant.publish(
                "connection.efforts",
                lambda: self.vault.edit(
                    self.h,
                    cid,
                    expected_revision=grant.expected,
                    effort_overrides=overrides,
                ),
            )
        return self.page()

    async def verify(self, body, match):
        valid(
            body.confirmed
            and (
                BUILTINS.require(self.h).routes == "oauth_key"
                or body.read
                or body.search
            )
        )
        model = self.model(body.model)
        cid, native = model["connection_id"], model["native_id"]
        grant = self.grant(match, cid, execute=True)
        old = grant.existing
        require(old.enabled, "PERMISSION_DENIED", 403)
        if body.read:
            require(
                self.jobs.broker and self.jobs.broker.ready,
                "FILE_READER_UNAVAILABLE",
                422,
            )
        if body.search:
            require(old.kind != "custom", "SEARCH_UNAVAILABLE", 422)
            require(
                (await self.jobs.db.read(preferences))["search_enabled"],
                "SEARCH_UNAVAILABLE",
            )

        async def work():
            secret = grant.reveal()
            result = await self.service.driver.verify(
                grant.operation(), secret, native, body.read, body.search
            )
            grant.check()
            require(
                isinstance(result, Verification)
                and all(type(v) is bool for v in asdict(result).values()),
                "MODEL_UNAVAILABLE",
                503,
            )
            require(
                result.text
                and (
                    BUILTINS.require(self.h).routes == "oauth_key"
                    or result.read
                    or result.search
                ),
                "ANTIGRAVITY_TOOLS"
                if BUILTINS.require(self.h).routes == "key"
                else "DSH_UNAVAILABLE",
                503,
            )
            require(
                (not result.read or body.read)
                and (not result.search or body.search)
                and (not result.read_search or result.read and result.search),
                "MODEL_UNAVAILABLE",
                503,
            )
            # This driver task has an empty Context. Project capabilities only
            # for the revalidated account, without leaking it to the worker.
            token = current_principal.set(grant.who)
            try:
                require(self.model(body.model) == model, "REVISION_CONFLICT")
            finally:
                current_principal.reset(token)
            models = list(old.models)
            item = next((m for m in models if m.id == native), None)
            if not item:
                raise Fault("MODEL_UNAVAILABLE", 503)
            fp = grant.program.fingerprint
            compatible = item.program_fingerprint == fp
            read = result.read if body.read else compatible and item.read_available
            search = (
                result.search if body.search else compatible and item.search_available
            )
            combined = (
                result.read_search
                if body.read and body.search
                else compatible and item.read_search_available and read and search
            )
            models[models.index(item)] = Model.model_validate(
                {
                    **item.model_dump(),
                    "program_fingerprint": fp,
                    "read_available": read,
                    "search_available": search,
                    "read_search_available": combined,
                    "verified": True,
                }
            )
            await grant.commit(
                "connection.verify",
                lambda: self.vault.edit(
                    self.h, cid, expected_revision=grant.expected, models=models
                ),
            )
            return dto.Tools(**asdict(result))

        return await self.service.run(grant, work, timeout=180, require_idle=True)
