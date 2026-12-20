"""Cross-workspace process admission, with no generic or unsandboxed fallback."""

from contextlib import asynccontextmanager, nullcontext

from account_programs import approved
from db import Fault, require
from identity.common import policy

from . import ipc, process


def adapter(h):
    # Keep the executable adapters off all service startup paths.
    if h == "dsh":
        from . import dsh

        return dsh
    if h == "antigravity":
        from . import antigravity

        return antigravity
    if h == "opencode":
        from . import opencode

        return opencode
    if h == "codex":
        from . import codex

        return codex
    raise Fault("HARNESS_UNAVAILABLE", 503)


class Driver:
    def __init__(self, authority, programs):
        self.authority = authority
        self.programs = programs
        self.qualified = False

    def start(self):
        ipc.sweep()
        self.qualified = process.installed()
        self.authority.auth.can_enable = self.can_enable
        self.authority.auth.prepare_enable = self.prepare_enable

    async def prepare_enable(self, h):
        program = await self.programs.verify_activation(h)

        def ready():
            return (
                program is not None
                and self.programs.get(h) is program
                and self.programs.readiness(h) == "ready"
                and process.installed()
            )

        return ready

    def can_enable(self, h):
        if h == "fake":
            return self.authority.auth.cfg.provider == "fake"
        # A local administrator may have completed installation since startup.
        if not self.qualified:
            self.qualified = process.installed()
        return self.supports(h, self.programs.get(h))

    def supports(self, h, program, profile=None):
        return bool(
            program
            and self.qualified
            and h == program.harness_id
            and program.fingerprint
            and approved(program, process.machine())
            and policy(self.authority.auth.db)["sandbox_mode"] == "auto"
            and adapter(h).supports(program, profile)
        )

    def supports_login(self, h, program):
        return self.supports(h, program) and adapter(h).supports_login(program)

    async def verify_program(self, ctx):
        ctx.authorize()
        with ctx.timing.local("verify") if ctx.timing else nullcontext():
            program = await self.programs.verify(ctx.harness_id)
        ctx.authorize()
        require(
            program
            and program == ctx.program
            and self.supports(ctx.harness_id, program, ctx.profile),
            "HARNESS_UNAVAILABLE",
            503,
        )

    @asynccontextmanager
    async def slot(self, ctx):
        ctx.authorize()
        pool = self.authority.pool(ctx.harness_id)
        pool.reserve(ctx.owner)
        try:
            async with pool.slot(ctx.owner):
                await self.verify_program(ctx)
                yield adapter(ctx.harness_id)
                ctx.authorize()
        finally:
            pool.release(ctx.owner)

    async def inspect(self, ctx, secret):
        async with self.slot(ctx) as module:
            return await module.inspect(ctx, secret)

    async def report(self, ctx, secret, publish):
        """Read the current subscription's limits. Never initiate login or a turn."""
        require(
            ctx.harness_id in {"codex", "opencode"}
            and ctx.connection
            and ctx.profile == ctx.connection
            and ctx.profile.purpose == "oauth"
            and ctx.profile.enabled,
            "PERMISSION_DENIED",
            403,
        )
        pool = self.authority.pool(ctx.harness_id)
        if pool.claims.total() >= pool.capacity:
            return
        async with self.slot(ctx) as module:
            report = getattr(module, "report", None)
            if not report:
                raise Fault("HARNESS_UNAVAILABLE", 503)
            await report(ctx, secret, publish)

    async def login(self, ctx, present, get_code):
        require(self.supports_login(ctx.harness_id, ctx.program), "LOGIN_REQUIRED", 503)
        async with self.slot(ctx) as module:
            return await module.login(ctx, present, get_code)

    async def verify(self, ctx, secret, model, read, search):
        require(ctx.harness_id in {"dsh", "antigravity"}, "NOT_FOUND", 404)
        async with self.slot(ctx) as module:
            verify = getattr(module, "verify", None)
            if not verify:
                raise Fault("HARNESS_UNAVAILABLE", 503)
            return await verify(ctx, secret, model, read, search)

    async def rotate(self, ctx, secret):
        # The answer, title or summary already holds an execution slot.
        require(
            ctx.profile.purpose == "oauth" and ctx.connection, "LOGIN_REQUIRED", 403
        )
        await self.verify_program(ctx)
        result = await adapter(ctx.harness_id).rotate(ctx, secret)
        ctx.authorize()
        if result is not None:
            await self.verify_program(ctx)
        return result

    async def generate(self, ctx, secret, turn):
        # The scheduler already owns one fair slot. Never take a second one.
        await self.verify_program(ctx)
        await adapter(ctx.harness_id).generate(ctx, secret, turn)
        ctx.authorize()
