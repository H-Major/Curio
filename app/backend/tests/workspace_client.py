"""Pre-account regression harness, in-process only.

Existing workspace tests exercise the legacy fixture's device lifecycle. No test
authority or bootstrap cookie exists on either production listener. New entry and
identity tests always exercise api.build and the two real entry types.
"""

import secrets

import legacy_service as workspace
from starlette.datastructures import MutableHeaders
from starlette.requests import HTTPConnection


def build(*args, **kwargs):
    app = workspace.build(*args, **kwargs)
    token = secrets.token_urlsafe(32)

    class TestDevice:
        def __init__(self, app):
            self.next = app

        async def __call__(self, scope, receive, send):
            if scope["type"] == "lifespan":
                return await self.next(scope, receive, send)
            req = HTTPConnection(scope)
            open_device = scope.get("method") == "GET" and scope["path"] in {
                "/api/v1/projects",
                "/api/v1/settings",
                "/api/v1/trees",
                "/api/v1/capabilities",
            }
            if open_device or req.cookies.get("test_device") == token:
                scope["curio.lease"] = app.state.jobs

            async def reply(message):
                if (
                    open_device
                    and message["type"] == "http.response.start"
                    and message["status"] == 200
                ):
                    secure = "; Secure" if scope["scheme"] == "https" else ""
                    MutableHeaders(scope=message).append(
                        "set-cookie", f"test_device={token}; Path=/; HttpOnly{secure}"
                    )
                await send(message)

            await self.next(scope, receive, reply)

    app.add_middleware(TestDevice)
    return app
