"""One request-bound adapter. Resolve all opaque selections in the caller's current catalog."""

from dataclasses import asdict

from db import Fault, current_principal, require
from harness_plugins.registry import BUILTINS
from identity.common import revision
from maintenance import preferences
from opencode.efforts import valid_level
from personal_credentials import Model

from . import api_keys, login, profiles
from . import contracts as dto
from .catalog import key_for, scope
from .driver import Verification
from .key_inventory import key_tag, unpack
from .policy import bind, pending_approval, settings
from .profiles import valid
from .timing import InspectionExpired, inspection


def prior_connection(d, harness, model):
    # Only the routing ID is needed. Never recover a grant from a historical turn.
    return d.value(
        """SELECT json_extract(q.execution_json, '$.connection_id')
           FROM runs r JOIN requests q ON q.result_id = r.id
           WHERE r.harness_id = ? AND r.model = ?
             AND json_extract(q.execution_json, '$.connection_id') IS NOT NULL
           ORDER BY r.rowid DESC LIMIT 1""",
        harness,
        model,
    )


class Actions:
    def __init__(self, runtime, req, h):
        self.h = h
        self.runtime = runtime
        self.library = runtime.handle.library_id
        self.paged = req.scope.get("curio.paged", False)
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

    def page(self, login_id=None, *, query=None):
        return self.service.page(
            self.vault,
            self.who,
            self.h,
            login_id,
            reader_ready=self.jobs.broker.ready,
            library=self.library if self.paged or query else None,
            query=query,
        )

    async def query(self, body):
        h = self.h
        if body.view == "capabilities":
            from workspaces.personal import capabilities

            origin = None
            if body.recover:
                origin = await self.jobs.db.read(prior_connection, h, body.recover)
            data = capabilities(self.runtime, only=h, query=body, origin=origin)
            entry = next(
                (row for row in data["harnesses"] if row["harness_id"] == h),
                None,
            )
            if not entry:
                raise Fault("NOT_FOUND", 404)
            return {"models": entry["models"], "catalog": entry["catalog"]}
        item = next(
            (
                c
                for c in self.page(query=body).connections
                if c.id == body.connection_id
            ),
            None,
        )
        if not item:
            raise Fault(
                "CATALOG_CHANGED" if body.cursor else "NOT_FOUND",
                409 if body.cursor else 404,
            )
        return {"models": item.models, "catalog": item.catalog}

    def discover(self):
        self.service.refresh.offer(
            self.who.user_id,
            self.h,
            native=(
                self.who.role == "admin"
                and self.service.native.active(self.who.user_id)
            ),
        )

    async def prepare(self, key):
        # No prompt is held by the server here. Only an existing, visible
        # binding may be promoted ahead of queued background checks.
        owner, h = self.who.user_id, self.h
        provider = self.jobs.providers[h]
        before = provider.bind(key)
        index = self.service.directory(owner)
        cid = before.id
        if index.status(h, cid) != "ready":
            native = bool(getattr(before.item, "origin", None))
            self.service.refresh.offer(owner, h, native=native, retry=cid)
            await self.service.refresh.join(owner, h, None if native else cid)
        self.service.auth.check_live(self.who)
        require(self.library == self.runtime.handle.library_id, "LIBRARY_CHANGED")
        # A refused login can also remove the binding. Keep the specific
        # inspection failure for this connection instead of reporting a missing model.
        if error := index.errors.get((h, cid)):
            raise Fault(error, 503)
        current = provider.bind(key)
        require(
            current.id == cid
            and current.native.id == before.native.id
            and current.native.billing == before.native.billing
            and current.native.source == before.native.source
            and current.native.agent == before.native.agent
            and scope(
                current.item, current.program_fingerprint, current.endpoint_revision
            )
            == scope(before.item, before.program_fingerprint, before.endpoint_revision),
            "CATALOG_CHANGED",
            409,
        )
        require(index.status(h, cid) == "ready", "CATALOG_UNAVAILABLE", 503)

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
            if isinstance(body, dto.CallbackFinish)
            else None
        )
        await flow.complete(code)
        return self.page(flow.id)

    async def connect(self, body, match):
        profile, secret = profiles.connect(self.service.auth, self.h, body)
        grant = self.grant(match, body.replace_id, profile, execute=True, reauth=True)
        if BUILTINS.require(self.h).routes == "provider" and grant.cid:
            grant.profile = profiles.restore_custom(profile, grant.existing)
        if profile.purpose == "api_key" and not grant.cid and self.who.role == "admin":
            tag = key_tag(self, profile, unpack(self.h, secret))
            if await api_keys.duplicate(self, grant, tag):
                return self.page()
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
        require(len(manifest.connections) == 1, "REVISION_CONFLICT")
        return await self.disconnect(manifest.connections[0].connection_id, match)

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
        changes = getattr(body, "model_changes", None)
        if models or changes:
            valid(old.kind == "custom" and enabled is not True)
            if changes:
                by_id = {m.id: m for m in old.models}
                valid(set(changes.remove) <= by_id.keys())
                for name in changes.remove:
                    del by_id[name]
                for row in changes.upsert:
                    by_id[row.id] = Model.model_validate(row.model_dump())
                models = list(by_id.values())
                valid(models)
            else:
                assert models is not None
                models = profiles.models(models)
        if enabled is True and not old.enabled:
            await self.service.inspect(grant, alias=alias)
        elif (enabled is not None and enabled != old.enabled) or alias or models:
            index = self.service.directory(grant.owner)
            previous = (
                index.entries.get((self.h, cid))
                if index.status(self.h, cid) == "ready"
                else None
            )
            updated = await grant.commit(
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
            if previous and not models and updated.enabled:
                # Editing the label needs no execution grant. Reuse the exact
                # projection only while its original authority is unchanged.
                index.relabel(self.h, old, updated, previous)
                await index.save(self.h, cid)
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
            online = BUILTINS.require(self.h).oauth_check_seconds
            window = (
                inspection(self.service.auth.clock, online=online)
                if online
                and any(
                    c.enabled and c.purpose == "oauth" for c in manifest.connections
                )
                else inspection(self.service.auth.clock)
            )
            async with window as timing:
                for item in manifest.connections:
                    # A paused subscription must not prevent an independent
                    # provider on the same Harness from refreshing its catalog.
                    if (
                        item.enabled
                        and not item.needs_reauth
                        and not pending_approval(self.service.auth, self.h, item)
                        and self.service.driver.supports(self.h, program, item)
                    ):
                        if await self.service.refresh.join(
                            self.who.user_id, self.h, item.connection_id
                        ):
                            error = self.service.directory(self.who.user_id).errors.get(
                                (self.h, item.connection_id)
                            )
                            if error:
                                raise Fault(error, 503)
                            continue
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
            if resolve := getattr(adapter, "resolve", None):
                try:
                    _, row = resolve(selection)
                except Fault as exc:
                    if exc.code not in {"MODEL_UNAVAILABLE", "HARNESS_UNAVAILABLE"}:
                        raise
                    raise Fault("NOT_FOUND", 404) from None
                rows = [row]
            else:
                rows = adapter.caps.get("models", [])
            for m in rows:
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
            valid(
                levels
                and levels[0] == "default"
                and len(set(levels)) == len(levels)
                and all(valid_level(v) for v in levels)
            )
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
            index = self.service.directory(grant.owner)
            rows = index.rows(
                self.h, old, grant.program.fingerprint, grant.endpoint_version
            )
            require(index.status(self.h, cid) == "ready", "CATALOG_UNAVAILABLE", 503)
            prior = index.prior(
                self.h, old, grant.program.fingerprint, grant.endpoint_version
            )
            details = prior.details if prior else {}
            size = index.prepare(self.h, cid, rows, details)
            updated = grant.publish(
                "connection.efforts",
                lambda: self.vault.edit(
                    self.h,
                    cid,
                    expected_revision=grant.expected,
                    effort_overrides=overrides,
                ),
            )
            index.publish(
                self.h,
                updated,
                grant.program.fingerprint,
                grant.endpoint_version,
                rows,
                size,
                details,
            )
        await index.save(self.h, cid)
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
            index = self.service.directory(grant.owner)
            ctx = index.context(grant.operation(), grant.endpoint_version)
            item = next((m for m in ctx.profile.models if m.id == native), None)
            require(item, "MODEL_UNAVAILABLE", 503)
            order = next(index.sequence)
            try:
                result = await self.service.driver.verify(
                    ctx, secret, native, body.read, body.search
                )
            except Fault as exc:
                if exc.code == "AGENT_CHANGED":
                    grant.check()
                    index.agent_changed(
                        self.h,
                        old,
                        ctx.program.fingerprint,
                        grant.endpoint_version,
                        item,
                    )
                raise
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
            token = current_principal.set(self.who)
            try:
                latest = self.model(body.model)
                require(
                    latest["connection_id"] == cid and latest["native_id"] == native,
                    "REVISION_CONFLICT",
                )
            finally:
                current_principal.reset(token)
            key = key_for(
                self.h, old, item, grant.program.fingerprint, grant.endpoint_version
            )
            index.observe(
                key,
                observed=result.text,
                order=order,
                results={
                    name: "supported"
                    for name in ("read", "search", "read_search")
                    if getattr(result, name)
                },
            )
            return dto.Tools(**asdict(result))

        return await self.service.run(grant, work, timeout=180, require_idle=True)
