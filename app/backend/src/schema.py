"""Offline export, including the controls enforced by the ASGI boundary."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from api import build
from contracts import client_events, error_responses, server_events
from db import Settings
from identity.core import ACCESS, ANON, REFRESH, SessionCookies
from remote.projection import manifest
from route_access import REMOTE_BUSINESS, REMOTE_CONTROL, SYSTEM, WORKSPACE, Audience
from workspace import build as workspace_app


def describe_remote_errors(operation):
    boundary = {"$ref": "#/components/schemas/ApiErrorPayload"}
    relay = {
        "type": "object",
        "required": ["code", "request_id"],
        "properties": {"code": {"type": "string"}, "request_id": {"type": "string"}},
    }
    for status in error_responses(410, 507):
        operation["responses"].setdefault(
            str(status),
            {
                "description": "Boundary or remote request error",
                "content": {"application/json": {"schema": {"oneOf": [boundary, relay]}}},
            },
        )


def describe(schema: dict, cookies: SessionCookies):
    schemes = schema["components"].setdefault("securitySchemes", {})
    for name, cookie in (("access", ACCESS), ("refresh", REFRESH), ("anonymous", ANON)):
        schemes[name] = {"type": "apiKey", "in": "cookie", "name": cookies.name(cookie)}
    for (verb, path), rule in (SYSTEM | WORKSPACE).items():
        if verb == "WS":
            continue
        methods = schema["paths"].get(path, {})
        operation = methods[verb.lower()]
        if (verb, path) in REMOTE_CONTROL or (verb, path) in REMOTE_BUSINESS:
            describe_remote_errors(operation)
        operation["x-curio-audience"] = rule.audience.value
        operation["x-curio-remote"] = rule.remote
        operation["x-curio-demo"] = (
            rule.demo
            or rule.audience in (Audience.REFRESH, Audience.SHELL)
            and path.endswith(("/session", "/refresh", "/logout"))
        )
        operation["x-curio-reauth"] = rule.recent
        public = rule.audience in (Audience.SHELL, Audience.READY, Audience.SETUP)
        headers = {}
        if not public:
            operation["security"] = [{"access": []}]
            headers["X-Session-Id"] = True
            if rule.audience == Audience.DEMO_ENTRY:
                operation["security"] = [{"access": []}, {"anonymous": []}]
                headers["X-Session-Id"] = False
            if rule.audience == Audience.REFRESH:
                operation["security"] = [{"refresh": []}]
                if path.endswith("/logout"):
                    operation["security"] += [{"access": []}, {"anonymous": []}]
                    headers["X-Session-Id"] = False
        if verb != "GET":
            if public:
                operation["security"] = [{"anonymous": []}]
            headers.update({"Origin": True, "X-CSRF-Token": True})
        if rule.library:
            headers["X-Library-Id"] = True
        if (
            (rule.library and path.startswith("/api/v1/admin/demo/"))
            or path.startswith("/api/v1/admin/harness-qualifications/")
            or path
            in (
                "/api/v1/settings",
                "/api/v1/capabilities",
            )
        ):
            headers["X-Harness-Contract"] = True
        parameters = operation.setdefault("parameters", [])
        existing = {p["name"].lower(): p for p in parameters if p["in"] == "header"}
        if "if-match" in existing and (
            (verb, path) in SYSTEM
            or path == "/api/v1/settings"
            or path.startswith(
                ("/api/v1/connection/", "/api/v1/security/", "/api/v1/admin/demo/")
            )
        ):
            existing["if-match"].update(
                required=True,
                schema={
                    "type": "string",
                    "pattern": r'^"(0|[1-9][0-9]{0,18})"$'
                    if path.endswith("/harness-qualifications/publications")
                    else r'^"[1-9][0-9]{0,18}"$',
                },
            )
        for name, required in headers.items():
            if name.lower() in existing:
                existing[name.lower()]["required"] = required
            else:
                parameters.append(
                    {
                        "in": "header",
                        "name": name,
                        "required": required,
                        "schema": {"type": "string", "const": "2"}
                        if name == "X-Harness-Contract"
                        else {"type": "string"},
                    }
                )
    return schema


def http_schema(cfg: Settings):
    app = build(settings=cfg)
    # Offline schema assembly never mounts a real workspace on a listener.
    app.include_router(workspace_app().router)
    return describe(app.openapi(), app.state.identity.cookies)


if __name__ == "__main__":
    Path("projection.json").write_bytes(manifest())
    with TemporaryDirectory() as tmp:
        cfg = Settings(data=Path(tmp))
        for name, model in [
            ("openapi", http_schema(cfg)),
            ("ws-client", client_events.json_schema()),
            ("ws-server", server_events.json_schema()),
        ]:
            Path(name + ".json").write_text(
                json.dumps(model, ensure_ascii=False, indent=2) + "\n"
            )
