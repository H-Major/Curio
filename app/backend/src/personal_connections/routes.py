"""Account operations, including separately protected local admin imports."""

from fastapi import Request

from db import Fault
from harness_plugins.registry import BUILTINS
from identity.admin import Match
from identity.contracts import Activation

from . import api_keys, local, native
from . import contracts as dto
from .actions import Actions
from .profiles import valid


def register(router, runtime, registry=BUILTINS):
    # Path constants are bound in closures, not injectable default FastAPI parameters.
    def adapter(spec):
        h = spec.id
        path = "/connection/" + h

        def actions(req):
            return Actions(runtime, req, h)

        @router.get(path, response_model=dto.Page, name=h + "_personal_page")
        async def page(req: Request, login_id: dto.LoginId | None = None):
            current = actions(req)
            snapshot = current.page(login_id)
            if not snapshot.reason:
                current.discover()
            return snapshot

        @router.post(
            path + "/check",
            response_model=dto.Page,
            name=h + "_personal_check",
        )
        async def check(req: Request, body: dto.Empty):
            return await actions(req).check()

        @router.post(
            path + "/models/query",
            response_model=dto.ModelResults,
            name=h + "_models_query",
        )
        async def query(req: Request, body: dto.ModelQuery):
            current = actions(req)
            if req.scope["curio.principal"].role == "demo":
                if body.view != "capabilities":
                    raise Fault("PERMISSION_DENIED", 403)
                return await current.query(body)
            if body.prepare and body.ids:
                await current.prepare(body.ids[0])
            return await current.query(body)

        if spec.features.verify_tools:

            @router.post(
                path + "/models/verify",
                response_model=dto.Tools,
                name=h + "_personal_verify",
            )
            async def verify(req: Request, body: dto.Verify, match: Match = None):
                return await actions(req).verify(body, match)

        if spec.routes == "device":

            @router.post(path + "/login/{action}", response_model=dto.Page)
            async def codex_login(
                req: Request, action: str, body: dto.Codex, match: Match = None
            ):
                account = actions(req)
                if action == "start":
                    valid("login_id" not in body.model_fields_set)
                    return await account.login(body, match)
                if action not in ("status", "cancel"):
                    raise Fault("NOT_FOUND", 404)
                valid(body.login_id and body.model_fields_set == {"login_id"})
                if action == "status":
                    return account.page(body.login_id)
                return await account.cancel(body.login_id)

            @router.post(path + "/logout", response_model=dto.Page)
            async def codex_logout(req: Request, body: dto.Empty, match: Match = None):
                return await actions(req).logout(match)

            @router.post(path + "/connections", response_model=dto.Page)
            async def codex_key(
                req: Request, body: dto.OfficialKey, match: Match = None
            ):
                return await actions(req).connect(body, match)

            return

        @router.delete(
            path + "/login", response_model=dto.Page, name=h + "_personal_cancel"
        )
        async def cancel(req: Request, login_id: dto.LoginId):
            return await actions(req).cancel(login_id)

        @router.delete(
            path + "/connections/{id}",
            response_model=dto.Page,
            name=h + "_personal_remove",
        )
        async def delete(req: Request, id: str, match: Match = None):
            return await actions(req).disconnect(id, match)

        if spec.routes == "provider":

            @router.post(path + "/login", response_model=dto.Page)
            async def console_login(
                req: Request, body: dto.Console, match: Match = None
            ):
                return await actions(req).login(body, match)

            @router.post(path + "/connect", response_model=dto.Page)
            async def connect(req: Request, body: dto.OpenCode, match: Match = None):
                return await actions(req).connect(body, match)

            @router.patch(
                path + "/connections/{id}/activation", response_model=dto.Page
            )
            async def activation(
                req: Request, id: str, body: Activation, match: Match = None
            ):
                return await actions(req).update(id, body, match)

            if spec.features.edit_efforts:

                @router.patch(
                    path + "/connections/{id}/efforts", response_model=dto.Page
                )
                async def efforts(
                    req: Request, id: str, body: dto.Efforts, match: Match = None
                ):
                    return await actions(req).efforts(id, body, match)

            return

        @router.post(
            path + "/login/start", response_model=dto.Page, name=h + "_personal_start"
        )
        async def start(req: Request, body: dto.Named, match: Match = None):
            return await actions(req).login(body, match)

        if spec.routes == "key":

            @router.post(path + "/login/complete", response_model=dto.Page)
            async def callback_grant(req: Request, body: dto.CallbackFinish):
                return await actions(req).complete(body)

            @router.post(path + "/connections", response_model=dto.Page)
            async def official_key(
                req: Request, body: dto.OfficialKey, match: Match = None
            ):
                return await actions(req).connect(body, match)

            @router.patch(path + "/connections/{id}", response_model=dto.Page)
            async def edit_connection(
                req: Request, id: str, body: dto.Rename, match: Match = None
            ):
                return await actions(req).update(id, body, match)

        else:

            @router.post(path + "/login/complete", response_model=dto.Page)
            async def dsh_grant(req: Request, body: dto.LoginIdBody):
                return await actions(req).complete(body)

            @router.post(path + "/connections", response_model=dto.Page)
            async def deepseek(req: Request, body: dto.Dsh, match: Match = None):
                return await actions(req).connect(body, match)

            @router.patch(path + "/connections/{id}", response_model=dto.Page)
            async def edit_deepseek(
                req: Request, id: str, body: dto.Edit, match: Match = None
            ):
                return await actions(req).update(id, body, match)

    @router.get("/connection/api-keys", response_model=api_keys.Page)
    async def keys(req: Request):
        return await api_keys.page(lambda h: Actions(runtime, req, h))

    @router.post("/connection/{harness_id}/api-key", response_model=api_keys.State)
    async def key_change(
        req: Request, harness_id: str, body: api_keys.Change, match: Match = None
    ):
        return await api_keys.change(
            lambda h: Actions(runtime, req, h), harness_id, body, match
        )

    for spec in registry.all():
        adapter(spec)

    @router.post("/connection/{harness_id}/local/preview", response_model=dto.LocalList)
    async def preview(req: Request, harness_id: str, body: dto.Empty):
        return await local.preview(Actions(runtime, req, harness_id))

    @router.post(
        "/connection/{harness_id}/local/target", response_model=dto.LocalTarget
    )
    async def target(
        req: Request, harness_id: str, body: dto.LocalChoice, match: Match = None
    ):
        return await local.target(
            Actions(runtime, req, harness_id), body.candidate_id, match
        )

    @router.post("/connection/{harness_id}/local/confirm", response_model=dto.Page)
    async def confirm(
        req: Request, harness_id: str, body: dto.LocalConfirm, match: Match = None
    ):
        return await local.confirm(Actions(runtime, req, harness_id), body, match)

    @router.get("/connection/native", response_model=native.Mode)
    async def native_mode(req: Request):
        return runtime.gateway.connections.native.admin(req.scope["curio.principal"])

    @router.patch("/connection/native", response_model=native.Mode)
    async def change_native(req: Request, body: Activation, match: Match = None):
        return await runtime.gateway.connections.native.change(
            req.scope, body.enabled, match
        )

    @router.get("/connection/{harness_id}/native", response_model=native.Snapshot)
    async def native_snapshot(req: Request, harness_id: str):
        current = Actions(runtime, req, harness_id)
        return current.service.native.snapshot(current)

    @router.post(
        "/connection/{harness_id}/native/refresh", response_model=native.Listing
    )
    async def refresh_native(
        req: Request, harness_id: str, body: native.Refresh, match: Match = None
    ):
        return await runtime.gateway.connections.native.refresh(
            Actions(runtime, req, harness_id), body, req.scope, match
        )
