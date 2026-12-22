"""All operations are SYSTEM/ADMIN. Mutation keys are scoped to a verified actor."""

import asyncio
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from itsdangerous import BadData
from pydantic import Field, model_validator

from contracts import Contract
from db import Fault, require, uid
from harness_plugins.registry import BUILTINS
from harness_versions import metadata as md
from identity.admin import Cursor, Limit, Match
from identity.common import audit, revision

from . import acceptance_parts, maintenance
from .models import HARNESSES
from .receipts import Action

ROOT = "/admin/harness-qualifications"
ID = Annotated[
    str,
    Field(pattern=r"^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$"),
]


class Command(Contract):
    request_id: ID


class Environment(Command):
    action: Literal["prepare", "cleanup", "cancel"]
    operation_id: ID | None = None


class ComponentCheck(Contract):
    harness_id: md.Harness
    component_id: str


class Target(Contract):
    versions: dict[str, str] | None = None
    harness_id: md.Harness
    candidate_id: md.Digest | None = None
    version: str | None = Field(default=None, max_length=128)
    adapter_version: str | None = Field(default=None, max_length=128)

    @model_validator(mode="after")
    def validate_version(self):
        spec = BUILTINS.require(self.harness_id)
        plugin = spec.release.acceptance
        if not plugin or (self.candidate_id and self.version is not None):
            raise ValueError("invalid version target")
        if self.versions is not None:
            targets = spec.program.targets
            if (
                not targets
                or self.candidate_id
                or self.version is not None
                or self.adapter_version is not None
                or not self.versions.keys() <= targets.keys()
            ):
                raise ValueError("invalid component selection")
            self.versions = {
                k: targets[k].normalize(v) for k, v in self.versions.items()
            }
            return self
        if (
            self.adapter_version is not None
            and self.version is None
            and "adapter" in spec.program.targets
            and not self.candidate_id
        ):
            self.versions = {
                "adapter": spec.program.targets["adapter"].normalize(
                    self.adapter_version
                )
            }
            self.adapter_version = None
            return self
        self.version, self.adapter_version = plugin.select(
            self.version, self.adapter_version, spec.program.paired
        )
        return self


class Create(Command):
    targets: (
        Literal["all"]
        | Annotated[list[Target], Field(min_length=1, max_length=len(HARNESSES))]
    )
    force: bool = False


class Cancel(Command):
    item_id: ID | None = None


class Choose(Command):
    action: Literal["confirm", "download", "recheck"] = "confirm"
    item_id: ID
    candidate_id: md.Digest


class MatchFiles(Command):
    candidate_id: md.Digest | None = None


class Change(Contract):
    report_id: ID | None = None
    candidate_id: md.Digest | None = None
    execution_id: md.Digest | None = None


class Preview(Command):
    action: Action
    deploy: bool = False
    items: list[Change] = Field(min_length=1, max_length=len(HARNESSES))
    reason: Literal["security", "incompatible", "withdrawn"] | None = None

    @model_validator(mode="after")
    def exact(self):
        keys = {"disable": {"execution_id"}, "submit": {"report_id"}}.get(
            self.action, {"report_id", "candidate_id"}
        )
        if self.deploy:
            if self.action not in ("grant", "reinstate"):
                raise ValueError("invalid deployment action")
            keys = {"report_id"}
        if (self.action == "disable") != bool(self.reason) or any(
            i.model_fields_set != keys or not all(getattr(i, k) for k in keys)
            for i in self.items
        ):
            raise ValueError("wrong fields")
        return self


class Publish(Command):
    preview_id: ID
    preview_digest: md.Digest


class Resume(Command):
    harness_id: md.Harness
    execution_id: md.Digest


async def authorize(request: Request):
    require(
        request.headers.getlist("x-harness-contract") == ["2"],
        "CLIENT_REFRESH_REQUIRED",
    )
    require(maintenance.can_manage(request.scope), "PERMISSION_DENIED", 403)


def register(api, programs):
    router = APIRouter(prefix=ROOT, dependencies=[Depends(authorize)])
    service = programs.acceptance
    auth = service.auth

    def lookup(request, key):
        return auth.db.execute(
            "SELECT * FROM hq_requests WHERE actor_id=? AND request_id=?",
            (request.scope["curio.principal"].user_id, key),
        ).fetchone()

    async def read(scope, kind, id):
        match kind:
            case "jobs":
                return service.job(id)
            case "publications":
                return service.publication(id)
            case "previews":
                return service.preview(scope, id)
            case "environment":
                return await service.environment()
            case "resumptions":
                return programs.versions(scope, id)
            case "match":
                return await service.match(scope, id, None)
        raise Fault("NOT_FOUND", 404)

    async def write(request, body, kind, id=None, match=None, status=202):
        scope = request.scope
        target = request.url.path
        digest = md.digest([target, body.model_dump(), match])
        result = None
        verified = None
        before = {}
        async with service.writing:
            prior = lookup(request, body.request_id)
            if prior:
                require(prior["body_digest"] == digest, "STATE_CONFLICT")
                return await read(scope, prior["kind"], prior["resource_id"])
            rev = None
            if isinstance(body, (Cancel, Choose, Publish, Resume)):
                rev = (
                    0
                    if isinstance(body, Publish) and match == '"0"'
                    else revision(match)
                )
            if isinstance(body, MatchFiles):
                result = await service.match(scope, id, body.candidate_id)
            if isinstance(body, Resume):
                verified = await programs.verify(body.harness_id)
            if isinstance(body, Preview) and body.action == "disable":
                # Built-in combinations can be disabled before the first local run.
                await service.ensure_identity()
            if isinstance(body, Environment):
                before = await service.environment()
                require(body.action in before["actions"], "STATE_CONFLICT")
                if body.action == "cancel":
                    require(
                        body.operation_id
                        and body.operation_id == before["operation_id"],
                        "STATE_CONFLICT",
                    )
                id = uid()
                if service.trust and body.action == "cleanup":
                    await service.workers.call("runner", "cleanup")
                if body.action == "prepare" and "sandbox" in before["missing"]:
                    await programs.security.check(scope)
            async with auth.write(scope) as (db, now):
                if isinstance(body, Create):
                    id = service.create(scope, body)
                elif isinstance(body, Cancel):
                    service.cancel(id, body, rev)
                elif isinstance(body, Choose):
                    service.choose(scope, id, body, rev)
                elif isinstance(body, Preview):
                    id = service.make_preview(scope, body)
                elif isinstance(body, Publish):
                    id = service.reserve(scope, body, rev)
                elif isinstance(body, Resume):
                    id = service.resume(body, rev, verified)
                elif isinstance(body, Environment):
                    if body.action == "cancel" and service.preparing:
                        service.preparing.cancel()
                    if body.action == "prepare":
                        require(
                            not service.pending and not service.work, "STATE_CONFLICT"
                        )
                        asyncio.get_running_loop().call_soon(
                            service.begin_prepare, maintenance.actor(scope), id
                        )
                    db.execute(
                        "UPDATE hq_instance SET operation_id=?,state=?,updated_at=?",
                        (None if body.action == "cancel" else id, before["state"], now),
                    )
                db.execute(
                    "INSERT INTO hq_requests VALUES(?,?,?,?,?,?,?,?)",
                    (
                        scope["curio.principal"].user_id,
                        body.request_id,
                        target,
                        digest,
                        kind,
                        id,
                        status,
                        now,
                    ),
                )
                audit(db, scope, now, "hq." + type(body).__name__.lower(), target=id)
            return result or await read(scope, kind, id)

    def page(kind, limit, cursor, h, dest=None):
        filt = []
        args = []
        tag = [kind, h, dest]
        if cursor:
            try:
                previous, at, key = auth.sign.loads(cursor)
                require(previous == tag, "VALIDATION_ERROR", 422)
            except (BadData, TypeError, ValueError):
                raise Fault("VALIDATION_ERROR", 422) from None
            filt.append("(created_at,id)<(?,?)")
            args.extend([at, key])
        if dest:
            filt.append("scope=?")
            args.append(dest)
        if h:
            sub = (
                "SELECT job_id FROM hq_items"
                if kind == "jobs"
                else "SELECT publication_id FROM hq_publication_items"
            )
            filt.append("id IN (" + sub + " WHERE harness_id=?)")
            args.append(h)
        where = " WHERE " + " AND ".join(filt) if filt else ""
        rows = auth.db.execute(
            "SELECT id,created_at FROM hq_"
            + kind
            + where
            + " ORDER BY created_at DESC,id DESC LIMIT ?",
            (*args, limit + 1),
        ).fetchall()
        present = service.job if kind == "jobs" else service.publication
        return {
            "items": [present(x[0]) for x in rows[:limit]],
            "next_cursor": auth.sign.dumps([tag, rows[-2][1], rows[-2][0]])
            if len(rows) > limit
            else None,
        }

    @router.get("/environment")
    async def environment():
        return await service.environment()

    @router.post("/environment/actions", status_code=202)
    async def prepare(request: Request, body: Environment):
        return await write(request, body, "environment")

    @router.post("/components/check")
    async def check_component(request: Request, body: ComponentCheck):
        return await acceptance_parts.check(
            service, request.scope, body.harness_id, body.component_id
        )

    @router.post("/jobs", status_code=202)
    async def create(request: Request, body: Create):
        return await write(request, body, "jobs")

    @router.get("/jobs")
    async def jobs(
        limit: Limit = 20, cursor: Cursor = None, harness_id: md.Harness | None = None
    ):
        return page("jobs", limit, cursor, harness_id)

    @router.get("/jobs/{id}")
    async def job(id: ID):
        return service.job(id)

    @router.post("/jobs/{id}/cancel", status_code=202)
    async def cancel(request: Request, id: ID, body: Cancel, match: Match = None):
        return await write(request, body, "jobs", id, match)

    @router.post("/jobs/{id}/choose", status_code=202)
    async def choose(request: Request, id: ID, body: Choose, match: Match = None):
        return await write(request, body, "jobs", id, match)

    @router.get("/reports/{id}")
    async def report(id: ID):
        return service.report(id)

    @router.post("/reports/{id}/match")
    async def match_files(request: Request, id: ID, body: MatchFiles):
        return await write(request, body, "match", id, status=200)

    @router.get("/catalogs")
    async def catalogs(harness_id: md.Harness | None = None):
        return service.catalogs(harness_id)

    @router.post("/previews", status_code=201)
    async def preview(request: Request, body: Preview):
        return await write(request, body, "previews", status=201)

    @router.get("/previews/{id}")
    async def get_preview(request: Request, id: ID):
        return service.preview(request.scope, id)

    @router.post("/publications", status_code=202)
    async def publish(request: Request, body: Publish, match: Match = None):
        return await write(request, body, "publications", match=match)

    @router.get("/publications")
    async def publications(
        limit: Limit = 20,
        cursor: Cursor = None,
        harness_id: md.Harness | None = None,
        scope: Literal["instance", "project"] | None = None,
    ):
        return page("publications", limit, cursor, harness_id, scope)

    @router.get("/publications/{id}")
    async def publication(id: ID):
        return await service.read_publication(id)

    @router.post("/resumptions")
    async def resume(request: Request, body: Resume, match: Match = None):
        return await write(request, body, "resumptions", match=match, status=200)

    @router.get("/requests/{request_id}")
    async def result(request: Request, request_id: ID):
        row = lookup(request, request_id)
        require(row, "NOT_FOUND", 404)
        return {"kind": row["kind"], "id": row["resource_id"], "status": row["status"]}

    api.include_router(router)
