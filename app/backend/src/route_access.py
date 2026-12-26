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
    Permission(Audience.OWNER, demo=True),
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
    Permission(Audience.OWNER, library=True, demo=True),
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
declare(WORKSPACE, Permission(Audience.OWNER), "GET /backups")
declare(
    WORKSPACE,
    Permission(Audience.OWNER, library=True),
    "POST /usage/quota",
    "POST /backups",
)
declare(
    WORKSPACE,
    Permission(Audience.OWNER, recent=True, library=True),
    "POST /backups/{id}/restore",
)
declare(WORKSPACE, Permission(Audience.ADMIN), "GET /security/sandbox")
declare(WORKSPACE, Permission(Audience.HOST), "GET /settings/public-domains")
declare(
    WORKSPACE,
    Permission(Audience.HOST),
    "PUT /settings/public-domains",
)
declare(
    WORKSPACE,
    Permission(Audience.ADMIN),
    "PATCH /security/sandbox",
    "POST /security/sandbox/check",
    "POST /security/sandbox/install",
    "POST /security/sandbox/install/cancel",
)


def plugin_permissions(registry):
    routes: Registry = {}
    for spec in registry.all():
        harness = spec.id
        prefix = "/connection/" + harness
        if spec.program.paired:
            declare(routes, Permission(Audience.ADMIN), f"POST {prefix}/select")
        if spec.routes == "device":
            declare(
                routes, Permission(Audience.OWNER), f"POST {prefix}/login/{{action}}"
            )
            declare(
                routes,
                Permission(Audience.OWNER, recent=True),
                f"POST {prefix}/logout",
                f"POST {prefix}/connections",
            )
        if spec.routes == "provider":
            declare(
                routes,
                Permission(Audience.OWNER, recent=True),
                f"POST {prefix}/connect",
                f"POST {prefix}/login",
                f"DELETE {prefix}/connections/{{id}}",
            )
            declare(
                routes,
                Permission(Audience.OWNER),
                f"DELETE {prefix}/login",
                f"PATCH {prefix}/connections/{{id}}/activation",
            )
        if spec.features.edit_efforts:
            declare(
                routes,
                Permission(Audience.OWNER),
                f"PATCH {prefix}/connections/{{id}}/efforts",
            )
        declare(
            routes,
            Permission(Audience.OWNER),
            f"GET {prefix}",
        )
        declare(
            routes, Permission(Audience.OWNER, demo=True), f"POST {prefix}/models/query"
        )
        declare(routes, Permission(Audience.ADMIN), f"GET {prefix}/versions")
        declare(
            routes,
            Permission(Audience.ADMIN),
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
            Permission(Audience.ADMIN),
            f"PATCH {prefix}/program",
            f"PATCH {prefix}/download-source",
        )
        declare(routes, Permission(Audience.OWNER), f"POST {prefix}/check")
        if spec.features.verify_tools:
            declare(routes, Permission(Audience.OWNER), f"POST {prefix}/models/verify")
        if spec.routes in ("key", "oauth_key"):
            declare(
                routes,
                Permission(Audience.OWNER, recent=True),
                f"POST {prefix}/connections",
                f"PATCH|DELETE {prefix}/connections/{{id}}",
                f"POST {prefix}/login/start",
            )
            declare(
                routes,
                Permission(Audience.OWNER),
                f"POST {prefix}/login/complete",
                f"DELETE {prefix}/login",
            )

    return routes


WORKSPACE.update(plugin_permissions(BUILTINS))
for _key, _permission in WORKSPACE.copy().items():
    if _permission.audience in (Audience.HOST, Audience.ADMIN):
        SYSTEM[_key] = WORKSPACE.pop(_key)
declare(SYSTEM, Permission(Audience.ADMIN), "GET /admin/harnesses/{harness_id}/program")
declare(
    SYSTEM,
    Permission(Audience.ADMIN),
    "POST /admin/harnesses/{harness_id}/program/check",
    "POST /admin/harnesses/activation-notices",
)
declare(
    SYSTEM,
    Permission(Audience.ADMIN),
    *(f"POST /connection/{h}/uninstall" for h in BUILTINS.ids),
)
declare(
    WORKSPACE,
    Permission(Audience.OWNER, recent=True),
)
declare(
    WORKSPACE,
    Permission(Audience.ADMIN),
    "POST /admin/harness-qualifications/compare",
    "GET /connection/native",
    "PATCH /connection/native",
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
    Permission(Audience.OWNER),
    "GET /connection/fake",
    "PATCH /connection/{harness_id}/activation",
)
declare(
    SYSTEM,
    Permission(Audience.SHELL),
    "POST /auth/login",
    "POST /auth/register",
    "POST /auth/recover",
)
declare(SYSTEM, Permission(Audience.SETUP), "POST /auth/setup")
declare(SYSTEM, Permission(Audience.REFRESH), "POST /auth/refresh", "POST /auth/logout")
declare(
    SYSTEM,
    Permission(Audience.SESSION),
    "POST /auth/reauth",
    "POST /auth/password",
    "GET /auth/sessions",
    "GET /connection/endpoints",
    "GET /speech/model",
    "POST /speech/transcribe",
)
declare(
    SYSTEM,
    Permission(Audience.SESSION, recent=True),
    "DELETE /auth/sessions/{id}",
    "POST /auth/logout-all",
)
declare(
    SYSTEM,
    Permission(Audience.ADMIN),
    "GET /admin/users",
    "GET /admin/invitations",
    "GET /admin/policy",
    "GET /admin/audit",
)
declare(
    SYSTEM,
    Permission(Audience.ADMIN),
    "POST /speech/model/download",
    "POST /speech/model/cancel",
    "DELETE /speech/model",
    "POST /admin/users/{id}/enable",
    "POST /admin/users/{id}/disable",
    "POST /admin/users/{id}/undo-delete",
    "DELETE /admin/users/{id}",
    "POST /admin/users/{id}/recovery-codes",
    "DELETE /admin/users/{id}/recovery-codes/{code_id}",
    "POST /admin/invitations",
    "DELETE /admin/invitations/{id}",
    "PATCH /admin/policy",
    "PATCH /admin/harnesses/{harness_id}",
)
declare(SYSTEM, Permission(Audience.HOST), "GET /admin/network", "GET /admin/endpoints")
declare(
    SYSTEM,
    Permission(Audience.HOST),
    "PATCH /admin/network",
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
    Permission(Audience.ADMIN, library=True),
    "POST /development/directories",
    "POST /development/directories/list",
    "PUT /projects/{id}/working-directory",
    "POST /development/files",
    "POST /development/terminals",
    "POST /development/terminals/{id}/io",
    "POST /development/runs/{id}/events",
    "POST /development/runs/{id}/reply",
)
