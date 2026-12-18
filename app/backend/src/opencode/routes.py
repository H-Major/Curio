"""Fixed local management operations. No generic CLI or HTTP proxy is exposed."""

import asyncio
import json
import re
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import Depends, Request
from pydantic import Field, SecretStr

from codex_programs.models import Cancel, Candidate, Line
from contracts import Contract, LoginStatus, QuotaUsage
from db import Fault, execution_context, require, uid
from harness_versions import tasks
from harness_versions.models import Installation, Source
from maintenance import preferences

from . import local_providers
from .efforts import LEVEL_PATTERN, MAX_LEVELS
from .models import PROVIDERS, SAFE_ID, endpoint
from .provider import OpenCodeAcpProvider
from .runtime import UNAVAILABLE, Manager
from .versions import Versions

BASE = "/connection/opencode"


class Program(Contract):
    path: str | None = Field(default=None, max_length=1024)
    candidate_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    enabled: bool | None = None


class Connect(Contract):
    kind: Literal["free", "console", "provider", "custom"]
    provider: str = ""
    alias: str = Field(default="", max_length=64)
    base_url: str = Field(default="", max_length=512)
    model_id: str = Field(default="", max_length=256)
    replace_id: str | None = None
    key: SecretStr | None = Field(default=None, max_length=8192)


class Toggle(Contract):
    enabled: bool


class EffortSettings(Contract):
    model: str = Field(min_length=1, max_length=512)
    efforts: list[Annotated[str, Field(pattern=LEVEL_PATTERN)]] | None = Field(
        min_length=1, max_length=MAX_LEVELS
    )


class ImportProvider(Contract):
    id: str = Field(pattern=r"^[0-9a-f]{64}$")


class ConnectionInfo(Contract):
    id: str
    alias: str
    kind: str
    method: str
    provider: str
    enabled: bool
    base_url: str | None
    model_id: str | None
    lan_enabled: bool
    error: str | None
    checked_at: str | None
    last_success: dict[str, str]
    last_call_error: str | None
    go: str
    quota: QuotaUsage | None
    budgets: list[dict]
    nodes: int


class State(Contract):
    local: bool
    platform: str | None
    program_source: Literal["path", "app", "manual", "desktop"] | None
    program_path: str | None
    desktop_candidate: Candidate | None
    version: str | None
    install_version: str
    installing: bool
    downloaded: int
    download_size: int
    download_source: Source | None = None
    installation: Installation | None = None
    path: str
    enabled: bool
    error: str | None
    connections: list[ConnectionInfo]
    providers: dict[str, str]
    login: LoginStatus


def make_profile(
    data: Connect, oauth=False, *, source: local_providers.Source | None = None
):
    kind = data.kind
    key = data.key.get_secret_value().strip() if data.key else ""
    require(not any(ord(x) < 32 for x in key), "VALIDATION_ERROR", 422)
    if key:
        require(
            not any(
                key in value
                for value in (
                    data.base_url,
                    data.alias,
                    data.model_id,
                    *(source.models if source else []),
                )
            ),
            "VALIDATION_ERROR",
            422,
        )
    profile: dict = {
        "id": uid(),
        "kind": kind,
        "lan_enabled": False,
        "provider": "opencode",
        "method": "oauth" if oauth else "key" if key else "anonymous",
    }
    if kind == "custom":
        require(SAFE_ID.fullmatch(data.model_id), "VALIDATION_ERROR", 422)
        url = endpoint(data.base_url)
        label = urlsplit(url).netloc
        profile.update(base_url=url, model_id=data.model_id, provider="ct-custom")
        if source and len(source.models) > 1:
            profile["model_ids"] = source.models
    else:
        require(not data.base_url and not data.model_id, "VALIDATION_ERROR", 422)
        if kind == "provider":
            require(
                (source or data.provider in PROVIDERS) and (key or oauth),
                "VALIDATION_ERROR",
                422,
            )
            label = PROVIDERS.get(data.provider, data.provider)
            profile["provider"] = data.provider
        elif kind == "console":
            require(oauth or key, "VALIDATION_ERROR", 422)
            label = "OpenCode 工作区"
        else:
            require(not key, "VALIDATION_ERROR", 422)
            label = "OpenCode Free"
    alias = " ".join(data.alias.split())
    profile["alias"] = alias or label
    if source and source.efforts:
        # Variant names are visible in the model selector. Reject configurations
        # that would accidentally expose a credential as a name or setting.
        encoded = json.dumps(source.efforts)
        for secret in (key, source.value.get("access"), source.value.get("refresh")):
            require(not secret or secret not in encoded, "VALIDATION_ERROR", 422)
        profile["imported_efforts"] = source.efforts
    return profile, key


def register(router, jobs, service: OpenCodeAcpProvider, is_local):
    login = LoginStatus(state="idle", url=None)

    async def state(request):
        local = is_local(request)
        rows = await jobs.db.read(
            lambda d: d.rows(
                "select next_model,count(*) n from branches where harness_id='opencode' group by next_model"
            )
        )
        connections = []
        for c in service.connections.values():
            nodes = sum(
                r["n"]
                for r in rows
                if (r["next_model"] or "").startswith(f"oc:{c.id}:")
            )
            connections.append(
                ConnectionInfo.model_validate(
                    dict(c.describe(local, allow_remote=service.shared(c)), nodes=nodes)
                )
            )
        info = page.snapshot() if local else None
        current = info.installation if info else None
        if current and current.stage == "idle":
            choices = page.plans().candidates("opencode")
            if choices:
                current.total, current.downloaded = choices[0].sizes(
                    service.root, service.source
                )
                if 0 < current.downloaded < current.total:
                    current.stage = "cancelled"
                    current.source = "cache"
        candidate = service.desktop_candidate if local else None
        if candidate and ("opencode", candidate.version) in service.catalog.denied:
            candidate = None
        return State(
            local=local,
            platform=service.target.owner.platform if local else None,
            program_source=service.program_source
            if local and service.version
            else None,
            program_path=str(service.binary) if local and service.version else None,
            desktop_candidate=candidate,
            version=service.version if local else None,
            install_version=info.recommended.get("opencode", "") if info else "",
            installing=local and page.running,
            downloaded=current.downloaded if current else 0,
            download_size=current.total or 0 if current else 0,
            download_source=service.source if local else None,
            installation=current,
            path=service.path if local else "",
            enabled=service.enabled,
            error=service.program_error
            if local or not service.program_error
            else UNAVAILABLE,
            connections=connections,
            providers=PROVIDERS,
            login=login if local else LoginStatus(state="idle", url=None),
        )

    @router.get(BASE, response_model=State)
    async def status(request: Request):
        return await state(request)

    def authorize(request: Request):
        require(is_local(request), "PERMISSION_DENIED", 403)

    @asynccontextmanager
    async def operation(request, *, code=UNAVAILABLE):
        authorize(request)
        require(
            not service.operation.locked()
            and not (service.login and not service.login.done()),
            "OPENCODE_BUSY",
        )
        async with service.operation:
            try:
                yield
            except Fault:
                raise
            except Exception:  # noqa: BLE001 - never expose native authentication errors
                raise Fault(code, 503) from None

    def idle(c=None):
        busy = (
            jobs.busy("opencode")
            if c is None
            else jobs.using_model(lambda model: (model or "").startswith(f"oc:{c.id}:"))
        )
        require(not busy and not jobs.stopping, "OPENCODE_BUSY")

    async def drop(c):
        pool = jobs.pools["opencode"]
        for b, sid in list(pool.live.items()):
            entry = service.bindings.get(sid)
            if entry and entry.connection is c:
                await pool.drop(b, jobs.broker)
        await c.close()

    async def reload():
        await service.check_program()
        if service.enabled and not service.program_error:
            await service.reload()
        else:
            service.sync()
            service.on_capabilities()

    @router.post(BASE + "/check", response_model=State)
    async def check(request: Request):
        async with operation(request):
            await reload()
        return await state(request)

    page = Versions(jobs, service, drop)
    tasks.register(router, page, "opencode", is_local)

    @router.post(
        BASE + "/install", response_model=State, dependencies=[Depends(authorize)]
    )
    async def install_program(request: Request, body: Contract | None = None):
        page.start("opencode")
        return await state(request)

    @router.post(
        BASE + "/install/cancel",
        response_model=State,
        dependencies=[Depends(authorize)],
    )
    async def cancel_install(request: Request, body: Cancel):
        await page.request_cancel(body.task_id)
        return await state(request)

    @router.patch(
        BASE + "/download-source",
        response_model=State,
        dependencies=[Depends(authorize)],
    )
    async def download_source(request: Request, body: Line):
        async with operation(request):
            previous = service.source
            service.source = body.download_source
            try:
                service.save()
            except BaseException:
                service.source = previous
                raise
        return await state(request)

    @router.patch(BASE + "/program", response_model=State)
    async def program(request: Request, body: Program):
        async with operation(request):
            path = body.path
            if body.candidate_id:
                require(path is None, "VALIDATION_ERROR", 422)
                candidate = service.desktop_candidate
                if not candidate or candidate.candidate_id != body.candidate_id:
                    raise Fault("PROGRAM_CHANGED")
                require(
                    ("opencode", candidate.version) not in service.catalog.denied,
                    "VERSION_REVOKED",
                    422,
                )
                path = candidate.path
            if path:
                require(
                    Path(path).is_absolute() and "\x00" not in path,
                    "VALIDATION_ERROR",
                    422,
                )
            idle()
            previous = (
                service.path,
                service.desktop_identity,
                service.desktop_candidate,
                service.enabled,
                service.version,
                service.program_error,
                service.target.binary,
                service.target.program_id,
                service.target.incompatible,
                service.managed,
            )
            binary = getattr(service, "binary", Path("opencode"))
            if body.candidate_id:
                await service.detect(path, candidate_id=body.candidate_id)
            elif path is not None or body.enabled:
                try:
                    await service.detect(path)
                except Fault as exc:
                    if (
                        path != ""
                        or body.enabled
                        or exc.code not in ("OPENCODE_MISSING", "OPENCODE_VERSION")
                    ):
                        raise
                    # Explicitly clearing a pin is also valid without a standalone CLI.
                    service.program_error = exc.code
                    service.version = service.managed = None
                    service.desktop_identity = ""
                    await service.offer_desktop()
            async with jobs.gate:
                try:
                    idle()
                    if body.enabled or path is not None:
                        require(not service.revoked, "VERSION_REVOKED", 503)
                    if path is not None:
                        service.path = path
                        if not service.version:
                            # An automatic search with no match must also release
                            # the previous desktop program from sandbox monitoring.
                            service.binary = Path("opencode")
                            service.target.binary = None
                            service.target.program_id = None
                            service.target.incompatible = None
                            service.target.invalidate()
                    if body.enabled is not None:
                        service.enabled = body.enabled
                    service.save()
                except BaseException:
                    (
                        service.path,
                        service.desktop_identity,
                        service.desktop_candidate,
                        service.enabled,
                        service.version,
                        service.program_error,
                        service.target.binary,
                        service.target.program_id,
                        service.target.incompatible,
                        service.managed,
                    ) = previous
                    service.binary = binary
                    service.target.invalidate()
                    service.sync()
                    raise
                for c in list(service.connections.values()):
                    await drop(c)
                    c.retired = False
                    c.runtime.binary = service.binary
            if service.enabled and not service.program_error:
                await service.reload()
        return await state(request)

    def replacement(profile, replace_id):
        old = service.connections.get(replace_id)
        if replace_id:
            require(old and profile["kind"] == old.profile["kind"], "OPENCODE_CHANGED")
            idle(old)
        for c in service.connections.values():
            if c is old:
                continue
            saved = c.profile
            if (
                saved["kind"] == profile["kind"]
                and saved["provider"] == profile["provider"]
            ):
                require(
                    profile["kind"] == "custom"
                    and profile["base_url"] != saved["base_url"],
                    "OPENCODE_CHANGED",
                )
        return old

    async def device_login(c):
        # Keep this native server alive only for this OAuth attempt.
        nonlocal login
        async with asyncio.timeout(600), Manager(c.runtime) as api:
            await api.ready("opencode")
            path = "integration/opencode/connect/oauth"
            attempt = await api.request(path, {"methodID": "device"}) or {}
            require(
                isinstance(attempt, dict) and attempt["mode"] == "auto",
                "OPENCODE_CONNECT",
                503,
            )
            url = urlsplit(attempt["url"])
            token = attempt["attemptID"]
            require(
                url.scheme == "https"
                and url.netloc == "opencode.ai"
                and re.fullmatch(r"con_[a-zA-Z0-9]+", token),
                "OPENCODE_CONNECT",
                503,
            )
            code = re.search(r"Enter code: ([A-Za-z0-9-]+)", attempt["instructions"])
            login = LoginStatus(
                state="pending", url=attempt["url"], code=code[1] if code else None
            )
            while True:
                await asyncio.sleep(1.5)
                status = await api.request(path + "/" + token) or {}
                if status["status"] == "complete":
                    return
                if status["status"] == "expired":
                    raise TimeoutError
                require(status["status"] == "pending", "OPENCODE_CONNECT", 503)

    async def add(data, oauth=False, *, source: local_providers.Source | None = None):
        profile, key = make_profile(data, oauth, source=source)
        # A credential operation cannot silently reactivate other disabled profiles.
        require(service.enabled or not service.connections, UNAVAILABLE, 409)
        old = replacement(profile, data.replace_id)
        if old:
            profile["enabled"] = old.enabled
            if old.profile.get("model_ids") and all(
                old.profile.get(k) == profile.get(k) for k in ("model_id", "base_url")
            ):
                profile["model_ids"] = old.profile["model_ids"]
            if all(
                old.profile.get(k) == profile.get(k)
                for k in ("provider", "model_id", "base_url")
            ):
                for field in ("imported_efforts", "effort_overrides"):
                    if field in old.profile and field not in profile:
                        profile[field] = old.profile[field]
        await service.detect()
        require(not service.revoked, "VERSION_REVOKED", 503)
        c = service.connection(profile)
        try:
            c.configure()
            if oauth and source:
                await c.import_oauth(local_providers.oauth_value(source))
            elif oauth:
                await device_login(c)
            elif key:
                await c.connect_key(key)
            await c.check()
            async with jobs.gate:
                require(not jobs.stopping, "OPENCODE_BUSY")
                if old:
                    idle(old)
                    service.connections.pop(old.id)
                service.connections[c.id] = c
                enabled = service.enabled
                service.enabled = True
                try:
                    service.save()
                except BaseException:
                    service.connections.pop(c.id)
                    if old:
                        service.connections[old.id] = old
                    service.enabled = enabled
                    raise
        except BaseException:
            await c.dispose()
            raise
        if old:
            await drop(old)
            await old.dispose()
        service.on_usage()

    @router.post(BASE + "/connect", response_model=State)
    async def connect(request: Request, body: Connect):
        async with operation(request, code="OPENCODE_CONNECT"):
            await add(body)
        return await state(request)

    @router.post(
        BASE + "/local-providers", response_model=list[local_providers.LocalProvider]
    )
    async def local_list(request: Request):
        # POST requires an explicit local Origin, even for this read-only operation.
        authorize(request)
        sources = await asyncio.to_thread(local_providers.discover)
        for source in sources:
            if any(source.matches(c.profile) for c in service.connections.values()):
                source.info.status = "configured"
        return [source.info for source in sources]

    @router.post(BASE + "/import", response_model=State)
    async def import_provider(request: Request, body: ImportProvider):
        async with operation(request, code="OPENCODE_CONNECT"):
            source = await asyncio.to_thread(local_providers.resolve, body.id)
            info = source.info
            key = None
            if info.method == "key":
                raw = source.value.get("key")
                if not isinstance(raw, str) or not raw.strip():
                    raise Fault("OPENCODE_AUTH", 422)
                key = SecretStr(raw)
            data = Connect(
                kind=info.kind,
                provider=info.provider,
                alias=info.name,
                base_url=source.url,
                model_id=source.models[0] if source.models else "",
                key=key,
            )
            await add(data, info.method == "oauth", source=source)
        return await state(request)

    async def login_task(data):
        nonlocal login
        try:
            await add(data, True)
            login = LoginStatus(state="complete", url=None)
        except TimeoutError:
            login = LoginStatus(state="expired", url=None)
        except asyncio.CancelledError:
            login = LoginStatus(state="idle", url=None)
        except Exception:  # noqa: BLE001 - never expose native authentication errors
            login = LoginStatus(state="failed", url=None)

    @router.post(BASE + "/login", response_model=State)
    async def start_login(request: Request, body: Connect):
        nonlocal login
        async with operation(request):
            require(
                body.kind == "console" and body.key is None, "VALIDATION_ERROR", 422
            )
            require(not service.revoked, "VERSION_REVOKED", 503)
            replacement(make_profile(body, True)[0], body.replace_id)
            login = LoginStatus(state="pending", url=None)
            service.login = asyncio.create_task(
                login_task(body), context=execution_context()
            )
        return await state(request)

    @router.delete(BASE + "/login", response_model=State)
    async def cancel_login(request: Request):
        nonlocal login
        authorize(request)
        if service.login and not service.login.done():
            service.login.cancel()
            with suppress(asyncio.CancelledError):
                await service.login
        login = LoginStatus(state="idle", url=None)
        return await state(request)

    @router.patch(BASE + "/connections/{id}/efforts", response_model=State)
    async def edit_efforts(request: Request, id: str, body: EffortSettings):
        async with operation(request), jobs.gate:
            c, model = service.resolve(body.model)
            require(c.id == id, "OPENCODE_CHANGED", 409)
            idle(c)
            native = model["native_id"]
            overrides = c.profile.get("effort_overrides", {}).copy()
            if body.efforts is None:
                overrides.pop(native, None)
                selected = [e["value"] for e in c.models[body.model]["efforts"]]
            else:
                selected = body.efforts
                require(
                    selected[0] == "default" and len(set(selected)) == len(selected),
                    "VALIDATION_ERROR",
                    422,
                )
                overrides[native] = selected
            # A concurrent /settings write must validate against the new list
            # or be included in this check. Do not hold the DB lock during ACP I/O.
            async with jobs.db.lock:
                prefs = await jobs.db.transact(preferences, write=False)
                for use in (
                    prefs["harness_preferences"].get("opencode"),
                    prefs["title_config"],
                    prefs["branch_summary"],
                ):
                    if use and use.get("model") == body.model:
                        require(
                            (use.get("effort") or "default") in selected,
                            "OPENCODE_EFFORT_IN_USE",
                            409,
                        )
                old = c.profile
                c.profile = dict(old, effort_overrides=overrides)
                try:
                    service.save()
                except BaseException:
                    c.profile = old
                    service.sync()
                    raise
            # ACP processes mount immutable configs. Only restart this connection.
            try:
                await drop(c)
            finally:
                c.retired = False
        return await state(request)

    @router.patch(BASE + "/connections/{id}/activation", response_model=State)
    async def activate(request: Request, id: str, body: Toggle):
        # This switch must never grant LAN access, including for older clients.
        async with operation(request):
            require(id in service.connections, "NOT_FOUND", 404)
            c = service.connections[id]
            if c.enabled != body.enabled:
                if body.enabled:
                    require(
                        service.enabled
                        and service.version
                        and not service.program_error,
                        UNAVAILABLE,
                        503,
                    )
                    # Keep the old identity unpublished until its own probe succeeds.
                    await service.probe(c)
                async with jobs.gate:
                    idle(c)
                    previous = c.enabled
                    c.profile["enabled"] = body.enabled
                    try:
                        service.save()
                    except BaseException:
                        c.profile["enabled"] = previous
                        service.sync()
                        raise
                    if not body.enabled:
                        await drop(c)
                        c.retired = False
                service.on_usage()
        return await state(request)

    @router.patch(BASE + "/connections/{id}", response_model=State)
    async def share(request: Request, id: str, body: Toggle):
        async with operation(request):
            require(id in service.connections, "NOT_FOUND", 404)
            c = service.connections[id]
            previous = c.profile["lan_enabled"]
            c.profile["lan_enabled"] = body.enabled
            try:
                service.save()
            except BaseException:
                c.profile["lan_enabled"] = previous
                raise
            service.on_usage()
        return await state(request)

    @router.delete(BASE + "/connections/{id}", response_model=State)
    async def disconnect(request: Request, id: str):
        async with operation(request), jobs.gate:
            require(id in service.connections, "NOT_FOUND", 404)
            c = service.connections[id]
            idle(c)
            service.connections.pop(id)
            try:
                service.save()
            except BaseException:
                service.connections[id] = c
                raise
            await drop(c)
            await c.dispose()
            service.on_usage()
        return await state(request)

    return page
