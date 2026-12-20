"""Only explicit account operations. Never register host import or URL overrides."""

from fastapi import Request

from db import Fault
from identity.admin import Match
from identity.contracts import Activation
from personal_credentials.models import HARNESSES

from . import contracts as dto
from .actions import Actions
from .profiles import valid


def register(router, runtime):
    # Path constants are bound in closures, not injectable default FastAPI parameters.
    def adapter(h):
        path = "/connection/" + h

        def action(req):
            return Actions(runtime, req, h)

        @router.get(path, response_model=dto.Page, name=h + "_personal_page")
        async def page(req: Request, login_id: dto.LoginId | None = None):
            return action(req).page(login_id)

        @router.post(
            ("/connection" if h == "codex" else path) + "/check",
            response_model=dto.Page,
            name=h + "_personal_check",
        )
        async def check(req: Request, body: dto.Empty):
            return await action(req).check()

        if h == "codex":
            return

        @router.delete(
            path + "/login", response_model=dto.Page, name=h + "_personal_cancel"
        )
        async def cancel(req: Request, login_id: dto.LoginId):
            return await action(req).cancel(login_id)

        @router.delete(
            path + "/connections/{id}",
            response_model=dto.Page,
            name=h + "_personal_remove",
        )
        async def delete(req: Request, id: str, match: Match = None):
            return await action(req).disconnect(id, match)

        if h == "opencode":
            return

        @router.post(
            path + "/login/start", response_model=dto.Page, name=h + "_personal_start"
        )
        async def start(req: Request, body: dto.Named, match: Match = None):
            return await action(req).login(body, match)

        @router.post(
            path + "/models/verify",
            response_model=dto.Tools,
            name=h + "_personal_verify",
        )
        async def verify(req: Request, body: dto.Verify, match: Match = None):
            return await action(req).verify(body, match)

    for h in HARNESSES:
        adapter(h)

    @router.post(
        "/connection/{harness_id}/connections/{id}/allow-remote",
        response_model=dto.Page,
    )
    async def allow_remote(
        req: Request, harness_id: str, id: str, body: dto.Empty, match: Match = None
    ):
        return await Actions(runtime, req, harness_id).allow_remote(id, match)

    @router.post("/connection/login/{action}", response_model=dto.Page)
    async def codex_login(
        req: Request, action: str, body: dto.Codex, match: Match = None
    ):
        account = Actions(runtime, req, "codex")
        if action == "start":
            valid("login_id" not in body.model_fields_set)
            return await account.login(body, match)
        if action not in ("status", "cancel"):
            raise Fault("NOT_FOUND", 404)
        valid(body.login_id and "replace_id" not in body.model_fields_set)
        if action == "status":
            return account.page(body.login_id)
        return await account.cancel(body.login_id)

    @router.post("/connection/logout", response_model=dto.Page)
    async def codex_logout(req: Request, body: dto.Empty, match: Match = None):
        return await Actions(runtime, req, "codex").logout(match)

    @router.post("/connection/opencode/login", response_model=dto.Page)
    async def console_login(req: Request, body: dto.Console, match: Match = None):
        return await Actions(runtime, req, "opencode").login(body, match)

    @router.post("/connection/opencode/connect", response_model=dto.Page)
    async def connect(req: Request, body: dto.OpenCode, match: Match = None):
        return await Actions(runtime, req, "opencode").connect(body, match)

    @router.patch(
        "/connection/opencode/connections/{id}/activation", response_model=dto.Page
    )
    async def activation(req: Request, id: str, body: Activation, match: Match = None):
        return await Actions(runtime, req, "opencode").update(id, body, match)

    @router.patch(
        "/connection/opencode/connections/{id}/efforts", response_model=dto.Page
    )
    async def efforts(req: Request, id: str, body: dto.Efforts, match: Match = None):
        return await Actions(runtime, req, "opencode").efforts(id, body, match)

    @router.post("/connection/antigravity/login/complete", response_model=dto.Page)
    async def google_grant(req: Request, body: dto.GoogleFinish):
        return await Actions(runtime, req, "antigravity").complete(body)

    @router.post("/connection/dsh/login/complete", response_model=dto.Page)
    async def dsh_grant(req: Request, body: dto.LoginIdBody):
        return await Actions(runtime, req, "dsh").complete(body)

    @router.post("/connection/codex/connections", response_model=dto.Page)
    async def codex_key(req: Request, body: dto.OfficialKey, match: Match = None):
        return await Actions(runtime, req, "codex").connect(body, match)

    @router.post("/connection/antigravity/connections", response_model=dto.Page)
    async def gemini(req: Request, body: dto.OfficialKey, match: Match = None):
        return await Actions(runtime, req, "antigravity").connect(body, match)

    @router.post("/connection/dsh/connections", response_model=dto.Page)
    async def deepseek(req: Request, body: dto.Dsh, match: Match = None):
        return await Actions(runtime, req, "dsh").connect(body, match)

    @router.patch("/connection/antigravity/connections/{id}", response_model=dto.Page)
    async def edit_google(req: Request, id: str, body: dto.Rename, match: Match = None):
        return await Actions(runtime, req, "antigravity").update(id, body, match)

    @router.patch("/connection/dsh/connections/{id}", response_model=dto.Page)
    async def edit_deepseek(req: Request, id: str, body: dto.Edit, match: Match = None):
        return await Actions(runtime, req, "dsh").update(id, body, match)
