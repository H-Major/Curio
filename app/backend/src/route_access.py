"""Exhaustive method and path declarations shared by startup checks and dispatch."""

from dataclasses import dataclass
from enum import StrEnum
from functools import cache

from fastapi import FastAPI
from fastapi.routing import APIRoute, APIWebSocketRoute, iter_route_contexts
from starlette.routing import compile_path

from harness_plugins.registry import BUILTINS


class Audience(StrEnum):
    DEMO_ENTRY = "demo-entry"
    SHELL = "public"
    READY = "local-probe"
    SETUP = "local-setup"
    SESSION = "account"
    LOCAL_SESSION = "local-account"
    REFRESH = "refresh"
    OWNER = "workspace"
    ADMIN = "admin"
    HOST = "local-admin"


@dataclass(frozen=True, slots=True)
class Permission:
    audience: Audience
    recent: bool = False
    library: bool = False
    demo: bool = False
    remote: bool = False


Registry = dict[tuple[str, str], Permission]


def declare(registry: Registry, permission: Permission, *routes: str) -> None:
    for route in routes:
        methods, path = route.split(" ")
        for method in methods.split("|"):
            key = method, "/api/v1" + path
            if key in registry:
                raise RuntimeError(f"Duplicate permission {key}")
            registry[key] = permission


def validate(app: FastAPI, registry: Registry, *, exact: bool = False) -> None:
    """Include nested routers, aliases, unknown Starlette mounts and WebSockets."""
    seen = set()
    for context in iter_route_contexts(app.routes):
        route = context.original_route
        if isinstance(route, APIWebSocketRoute):
            methods = {"WS"}
        elif isinstance(route, APIRoute):
            methods = context.methods
        else:
            raise TypeError("Undeclared route or mount")
        if not methods:
            raise RuntimeError("Missing route method")
        for method in methods:
            key = method, context.path
            if key in seen or key not in registry:
                raise RuntimeError(f"Duplicate or undeclared route {key}")
            seen.add(key)
    if exact and seen != set(registry):
        raise RuntimeError(f"Missing routes {set(registry) - seen}")


@cache
def _pattern(template: str):
    return compile_path(template)[0]


def resolve(
    registry: Registry, method: str, path: str
) -> tuple[str, Permission] | None:
    for (verb, template), permission in registry.items():
        if verb == method and _pattern(template).fullmatch(path):
            return template, permission
    return None


SYSTEM: Registry = {}
declare(SYSTEM, Permission(Audience.READY), "GET /health/ready")
declare(SYSTEM, Permission(Audience.SHELL), "GET /auth/session")

WORKSPACE: Registry = {}
declare(
    WORKSPACE,
    Permission(Audience.OWNER, demo=True, remote=True),
    "GET /projects",
    "GET /trees",
    "GET /trees/{id}",
    "GET /trees/{id}/legacy-titles",
    "GET /trees/{id}/impact",
    "GET /projects/{id}/impact",
    "GET /branches/{id}",
    "GET /branches/{branch_id}/preview",
    "GET /versions/{id}",
    "GET /requests/{id}",
    "GET /runs/{id}",
    "GET /trees/{id}/child-drafts",
    "GET /branches/{id}/drafts",
    "GET /drafts/{draft_id}",
    "GET /branches/{id}/attachments",
    "GET /branches/{id}/attachments/{attachment_id}/content",
    "GET /branches/{id}/usage",
    "GET /projects/{id}/export",
    "GET /settings",
    "GET /capabilities",
)
declare(
    WORKSPACE,
    Permission(Audience.OWNER, library=True, demo=True, remote=True),
    "WS /ws",
    "GET /branches/{id}/sync",
    "GET /branches/{id}/switch-history",
    "PATCH /settings",
    "POST /projects",
    "POST /trees",
    "PUT /projects/order",
    "PATCH|DELETE /projects/{id}",
    "PATCH|DELETE /trees/{id}",
    "POST /trees/{id}/move",
    "POST /projects/{id}/restore",
    "POST /projects/{id}/archive",
    "POST /catalog-operations/{id}/undo",
    "PATCH /branches/{id}/preferences",
    "POST /branches/{id}/read",
    "PATCH /branches/{id}/todo",
    "PATCH|DELETE /branches/{id}",
    "POST /branches/{id}/children",
    "POST /requests/{id}/cancel",
    "POST /branches/{id}/questions",
    "POST /branches/{id}/receipt",
    "GET|POST /branches/{id}/question-queue",
    "POST /branches/{id}/question-queue/resume",
    "POST /branches/{id}/question-queue/{item_id}/withdraw",
    "POST /branches/{id}/question-queue/{item_id}/restore",
    "POST /branches/{id}/question-queue/{item_id}/resolve",
    "POST /branches/{id}/question-queue/{item_id}/steer",
    "POST /messages/{id}/regenerate",
    "POST /runs/{id}/retry",
    "POST /runs/{id}/cancel",
    "POST /approvals/{id}/reply",
    "POST /branches/{id}/drafts",
    "PATCH|DELETE /drafts/{draft_id}",
    "PUT|DELETE /drafts/{draft_id}/uploads/{upload_id}",
    "PUT /drafts/{draft_id}/uploads/{upload_id}/content",
)
declare(WORKSPACE, Permission(Audience.OWNER, remote=True), "GET /backups")
declare(
    WORKSPACE,
    Permission(Audience.OWNER, library=True, remote=True),
    "POST /branches/{id}/side-chats",
    "GET|PATCH|DELETE /side-chats/{id}",
    "POST /side-chats/{id}/turns",
    "GET /side-chats/{id}/turns/{turn}",
    "POST /side-chats/{id}/turns/{turn}/stop",
    "POST /side-chats/{id}/turns/{turn}/answers/{key}",
    "POST /side-chats/{id}/uploads",
    "DELETE /side-chats/{id}/uploads/{file}",
    "PUT /side-chats/{id}/uploads/{file}/content",
    "GET|POST /branches",
    "GET /branches/{id}/references",
    "DELETE /branches/{id}/references/{reference}",
    "POST /usage/quota",
    "POST /backups",
    "POST /backups/{id}/restore",
)
declare(
    WORKSPACE,
    Permission(Audience.HOST),
    "GET /settings/public-domains",
    "GET /settings/tunnel-port",
)
declare(
    WORKSPACE,
    Permission(Audience.HOST),
    "PUT /settings/public-domains",
    "PUT /settings/tunnel-port",
)


def plugin_permissions(registry):
    routes: Registry = {}
    for spec in registry.all():
        harness = spec.id
        prefix = "/connection/" + harness
        if spec.program.paired:
            declare(
                routes, Permission(Audience.ADMIN, remote=True), f"POST {prefix}/select"
            )
        if spec.routes == "device":
            declare(
                routes,
                Permission(Audience.OWNER, remote=True),
                f"POST {prefix}/login/{{action}}",
                f"POST {prefix}/logout",
                f"POST {prefix}/connections",
                f"PATCH|DELETE {prefix}/connections/{{id}}",
            )
        if spec.routes == "provider":
            declare(
                routes,
                Permission(Audience.OWNER, remote=True),
                f"POST {prefix}/connect",
                f"POST {prefix}/login",
                f"DELETE {prefix}/connections/{{id}}",
                f"DELETE {prefix}/login",
                f"PATCH {prefix}/connections/{{id}}/activation",
            )
        if spec.features.edit_efforts:
            declare(
                routes,
                Permission(Audience.OWNER, remote=True),
                f"PATCH {prefix}/connections/{{id}}/efforts",
            )
        declare(
            routes,
            Permission(Audience.OWNER, remote=True),
            f"GET {prefix}",
        )
        declare(
            routes,
            Permission(Audience.OWNER, demo=True, remote=True),
            f"POST {prefix}/models/query",
        )
        declare(
            routes, Permission(Audience.ADMIN, remote=True), f"GET {prefix}/versions"
        )
        declare(
            routes,
            Permission(Audience.ADMIN, remote=True),
            *(
                f"POST {prefix}/{action}"
                for action in (
                    "versions/check",
                    "versions/update",
                    "versions/rollback",
                    "install",
                    "install/cancel",
                )
            ),
        )
        declare(
            routes,
            Permission(Audience.ADMIN, remote=True),
            f"PATCH {prefix}/program",
            f"PATCH {prefix}/download-source",
        )
        declare(routes, Permission(Audience.OWNER, remote=True), f"POST {prefix}/check")
        if spec.features.verify_tools:
            declare(
                routes,
                Permission(Audience.OWNER, remote=True),
                f"POST {prefix}/models/verify",
            )
        if spec.routes in ("key", "oauth_key"):
            declare(
                routes,
                Permission(Audience.OWNER, remote=True),
                f"POST {prefix}/connections",
                f"PATCH|DELETE {prefix}/connections/{{id}}",
                f"POST {prefix}/login/start",
                f"POST {prefix}/login/complete",
                f"DELETE {prefix}/login",
            )

    return routes


WORKSPACE.update(plugin_permissions(BUILTINS))
for _key, _permission in WORKSPACE.copy().items():
    if _permission.audience in (Audience.HOST, Audience.ADMIN):
        SYSTEM[_key] = WORKSPACE.pop(_key)
declare(
    SYSTEM,
    Permission(Audience.ADMIN, remote=True),
    "GET /admin/harnesses/{harness_id}/program",
)
declare(
    SYSTEM,
    Permission(Audience.ADMIN, remote=True),
    "POST /admin/harnesses/{harness_id}/program/check",
    "POST /admin/harnesses/activation-notices",
)
declare(
    SYSTEM,
    Permission(Audience.ADMIN, remote=True),
    *(f"POST /connection/{h}/uninstall" for h in BUILTINS.ids),
)
declare(
    WORKSPACE,
    Permission(Audience.ADMIN),
    "POST /admin/harness-qualifications/compare",
)
declare(
    WORKSPACE,
    Permission(Audience.ADMIN, remote=True),
    "GET /connection/api-keys",
    "POST /connection/{harness_id}/api-key",
    "GET /connection/native",
    "PATCH /connection/native",
    "GET /connection/{harness_id}/native",
    "POST /connection/{harness_id}/native/refresh",
)
# Local discovery uses both host authority and the caller's leased workspace.
declare(
    WORKSPACE,
    Permission(Audience.HOST),
    "POST /connection/{harness_id}/local/preview",
    "POST /connection/{harness_id}/local/target",
    "POST /connection/{harness_id}/local/confirm",
)
declare(
    WORKSPACE,
    Permission(Audience.OWNER, remote=True),
    "GET /connection/fake",
    "PATCH /connection/{harness_id}/activation",
)
declare(
    SYSTEM,
    Permission(Audience.SHELL),
    "POST /auth/login",
)
declare(SYSTEM, Permission(Audience.SETUP), "POST /auth/setup", "POST /auth/local")
declare(SYSTEM, Permission(Audience.HOST), "POST /auth/local/register")
declare(SYSTEM, Permission(Audience.REFRESH), "POST /auth/refresh", "POST /auth/logout")
declare(
    SYSTEM,
    Permission(Audience.SESSION),
    "POST /auth/reauth",
    "POST /auth/password",
    "DELETE /auth/sessions/{id}",
    "POST /auth/logout-all",
)
declare(
    SYSTEM,
    Permission(Audience.SESSION, remote=True),
    "GET /auth/sessions",
    "GET /connection/endpoints",
)
declare(
    SYSTEM,
    Permission(Audience.LOCAL_SESSION),
    "GET /speech/model",
    "POST /speech/transcribe",
)
declare(
    SYSTEM,
    Permission(Audience.ADMIN, remote=True),
    "GET /admin/policy",
    "GET /admin/audit",
)
declare(
    SYSTEM,
    Permission(Audience.ADMIN, remote=True),
    "PATCH /admin/harnesses/{harness_id}",
)
declare(SYSTEM, Permission(Audience.HOST), "GET /admin/network", "GET /admin/endpoints")
declare(
    SYSTEM,
    Permission(Audience.HOST),
    "POST /speech/model/download",
    "POST /speech/model/cancel",
    "DELETE /speech/model",
    "PATCH /admin/network",
    "POST /admin/shutdown",
    "GET|PATCH /admin/client-update",
    "POST /admin/client-update/check",
    "POST /admin/client-update/download",
    "POST /admin/client-update/notice",
    "POST /admin/client-update/prepare",
    "POST /admin/client-update/prepare/cancel",
    "POST /admin/client-update/install",
    "GET /admin/client-update/operations/{operation_id}",
    "POST /admin/endpoints",
    "DELETE /admin/endpoints/{id}",
)

declare(
    SYSTEM,
    Permission(Audience.ADMIN),
    "POST /admin/harness-qualifications/components/check",
    "GET /admin/harness-qualifications/environment",
    "POST /admin/harness-qualifications/environment/actions",
    "POST /admin/harness-qualifications/jobs",
    "GET /admin/harness-qualifications/jobs",
    "GET /admin/harness-qualifications/jobs/{id}",
    "POST /admin/harness-qualifications/jobs/{id}/cancel",
    "POST /admin/harness-qualifications/jobs/{id}/choose",
    "GET /admin/harness-qualifications/reports/{id}",
    "POST /admin/harness-qualifications/reports/{id}/match",
    "GET /admin/harness-qualifications/catalogs",
    "POST /admin/harness-qualifications/previews",
    "GET /admin/harness-qualifications/previews/{id}",
    "POST /admin/harness-qualifications/publications",
    "GET /admin/harness-qualifications/publications",
    "GET /admin/harness-qualifications/publications/{id}",
    "POST /admin/harness-qualifications/resumptions",
    "GET /admin/harness-qualifications/requests/{request_id}",
)

declare(
    SYSTEM,
    Permission(Audience.DEMO_ENTRY, demo=True),
    "POST /auth/demo/prepare",
    "POST /auth/demo/enter",
)
declare(
    SYSTEM,
    Permission(Audience.ADMIN),
    "GET|PATCH /admin/demo",
    "POST /admin/demo/link",
    "POST /admin/demo/rotate",
    "PATCH /admin/demo/harnesses/{h}",
)
declare(
    WORKSPACE,
    Permission(Audience.ADMIN, library=True),
    "POST /admin/demo/harnesses/{h}/models/query",
    "PATCH /admin/demo/harnesses/{h}/models",
)

declare(
    WORKSPACE,
    Permission(Audience.ADMIN, library=True, remote=True),
    "GET /executions/{id}/timeline",
    "GET /executions/{id}/items/{item}/detail",
    "GET /executions/{id}/media/{media_id}",
    "GET /executions/{id}/interactions/{interaction_id}",
    "POST /executions/{id}/interactions/{interaction_id}/reply",
    "POST /executions/{id}/jobs/{job_id}/stop",
    "POST /executions/{id}/cancel",
    "POST /development/directories",
    "POST /development/directories/list",
    "POST /development/directories/imports",
    "POST /development/sessions/list",
    "POST /development/sessions/preview",
    "POST /development/sessions/import",
    "PUT /projects/{id}/working-directory",
    "POST /development/files",
    "POST /development/terminals",
    "POST /development/terminals/{id}/io",
)

# Only explicitly projected methods may cross the private relay boundary.
PROJECTED = {key: rule for key, rule in (SYSTEM | WORKSPACE).items() if rule.remote}
for (_, template), rule in PROJECTED.items():
    if rule.audience not in {
        Audience.OWNER,
        Audience.ADMIN,
        Audience.SESSION,
    } or template.startswith(
        (
            "/api/v1/admin/client-update",
            "/api/v1/admin/harness-qualifications",
            "/api/v1/admin/demo",
            "/api/v1/remote/",
        )
    ):
        raise RuntimeError("Invalid remote projection")

REMOTE_PREFIX = "/api/v1/remote"
REMOTE_CONTROL: Registry = {}
declare(
    REMOTE_CONTROL,
    Permission(Audience.HOST),
    "GET|PATCH /remote/state",
    "POST /remote/probe",
    "GET /remote/meta",
    "POST /remote/enroll",
    "POST /remote/login",
    "POST /remote/browser-code",
    "GET /remote/sessions",
    "DELETE /remote/sessions/{id}",
    "DELETE /remote/session",
    "DELETE /remote/inbound/{link_id}",
    "POST /remote/links/{link_id}/browser",
    "WS /remote/events",
    "GET /remote/machines",
    "POST /remote/links",
    "GET|DELETE /remote/links/{link_id}",
    "POST /remote/links/{link_id}/actions",
    "GET /remote/links/{link_id}/workspace",
    "PATCH /remote/links/{link_id}/host",
    "POST /remote/links/{link_id}/host/actions",
)
REMOTE_BUSINESS: Registry = {
    (method, REMOTE_PREFIX + "/links/{link_id}" + path): Permission(Audience.HOST)
    for method, path in PROJECTED
}
SYSTEM.update(REMOTE_CONTROL)
SYSTEM.update(REMOTE_BUSINESS)
