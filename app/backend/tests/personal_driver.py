"""Test-only in-memory provider. Never opens a program, URL, credential file or socket."""

import asyncio
import hashlib
from types import SimpleNamespace
from urllib.parse import urlencode

from harness_plugins.codex.spec import BROWSER, SPEC
from identity.security import token
from personal_connections import Result, Verification
from personal_credentials import Model
from personal_credentials.models import HARNESSES


def fingerprint(value):
    return hashlib.sha256(value.encode()).hexdigest()


URLS = {
    "codex": "https://auth.openai.com/codex/device",
    "opencode": "https://opencode.ai/authorize",
    "antigravity": "https://accounts.google.com/o/oauth2/auth?state=synthetic&code_challenge_method=S256&code_challenge="
    + "x" * 43
    + "&redirect_uri=https%3A%2F%2Fantigravity.google%2Foauth-callback",
    "dsh": "https://platform.deepseek.com/dsh/authorize?state=synthetic",
}


class FakeDriver:
    requires_agent = False

    def __init__(self):
        self.urls = URLS.copy()
        self.browser_url = (
            "https://"
            + SPEC.login_host
            + BROWSER.path
            + "?"
            + urlencode(dict(BROWSER.parameters, state=token(), code_challenge=token()))
        )
        self.resume = asyncio.Event()
        self.proceed = asyncio.Event()
        self.proceed.set()
        self.inspecting = asyncio.Event()
        self.started = asyncio.Event()
        self.stopped = asyncio.Event()
        self.observed = []
        self.verifications = []
        self.available = True
        self.refresh = False
        self.mismatch = False
        self.ttl = 300
        self.error = None
        self.programs = {
            h: SimpleNamespace(harness_id=h, fingerprint=fingerprint(h))
            for h in HARNESSES
        }

    def supports(self, h, program, profile=None):
        return self.available and program == self.programs.get(h)

    def supports_login(self, h, program):
        return self.supports(h, program)

    async def login(self, ctx, present, get_code):
        try:
            ctx.authorize()
            h = ctx.harness_id
            self.started.set()
            if ctx.prefer_browser:
                assert h == "codex" and not ctx.remote
                present(self.browser_url, None, self.ttl)
            else:
                present(
                    self.urls[h],
                    "ABCD-1234" if h in ("codex", "opencode") else None,
                    self.ttl,
                )
            if h == "antigravity":
                await get_code()
            await self.resume.wait()
            ctx.authorize()
            return Result(
                identity=fingerprint(ctx.owner),
                secret={"access_token": token()},
                models=[Model(id="test", label="Test")],
                masked_identity="u***@example.invalid",
            )
        finally:
            self.stopped.set()

    async def inspect(self, ctx, secret):
        ctx.authorize()
        self.observed.append((ctx.owner, ctx.harness_id, ctx.profile.endpoint_id))
        self.inspecting.set()
        await self.proceed.wait()
        if self.error:
            raise self.error
        ctx.authorize()
        oauth = ctx.profile.purpose == "oauth"
        return Result(
            identity=fingerprint("wrong" if self.mismatch else ctx.owner)
            if oauth
            else None,
            secret={"access_token": token()} if self.refresh and oauth else None,
            models=ctx.profile.models
            or [Model(id="test", label="Test", efforts=["default", "high"])],
        )

    async def verify(self, ctx, secret, model, read, search):
        ctx.authorize()
        self.verifications.append((ctx.owner, ctx.harness_id, model, read, search))
        return Verification(True, read, search, read and search)


def enable_driver(app):
    """Called after lifespan startup, before creating isolated accounts."""
    gateway = app.state.gateway
    assert gateway.auth.cfg.provider == "fake"
    driver = FakeDriver()
    gateway.connections.programs = driver.programs
    gateway.connections.driver = driver
    with gateway.auth.store.transaction() as db:
        db.execute(
            "UPDATE harness_policy SET enabled=1,revision=revision+1 WHERE harness_id<>'fake'"
        )
    return driver
