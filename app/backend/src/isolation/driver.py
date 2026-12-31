"""Cross-workspace admission and selection of native ACP launch profiles."""

from contextlib import asynccontextmanager, nullcontext
from dataclasses import replace

from acp_proxy import managed
from db import Fault, require
from harness_plugins import activity as clock
from harness_plugins.protocol import Answer
from harness_plugins.registry import BUILTINS

from . import operations, platforms, process, resources


class Driver:
    requires_agent = True

    def __init__(self, authority, programs):
        self.authority = authority
        self.programs = programs
        self.qualified = False

    @property
    def execution_ready(self):
        return self.qualified and resources.available()

    def start(self):
        if platform := platforms.current():
            platform.sweep()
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
            and self.programs.acceptance.allows(program)
            and managed.adapter(h).supports(program, profile)
        )

    def supports_login(self, h, program):
        return self.supports(h, program) and managed.adapter(h).supports_login(program)

    async def verify_program(self, ctx, *, personal=False):
        ctx.authorize()
        with ctx.timing.local("verify") if ctx.timing else nullcontext():
            # Personal answers launch the imported CLI just like project turns.
            program = await self.programs.verify(ctx.harness_id, development=personal)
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
                yield
                ctx.authorize()
        finally:
            pool.release(ctx.owner)

    async def inspect(self, ctx, secret):
        async with self.slot(ctx):
            return await managed.manage(
                ctx.harness_id, "inspect", ctx.authorize, ctx, secret
            )

    async def report(self, ctx, secret, publish):
        """Read the current subscription's limits. Never initiate login or a turn."""
        require(
            ctx.harness_id in BUILTINS.matching(lambda spec: spec.features.subscription)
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
        async with self.slot(ctx):
            return await managed.manage(
                ctx.harness_id, "report", ctx.authorize, ctx, secret, publish
            )

    async def login(self, ctx, present, get_code):
        require(self.supports_login(ctx.harness_id, ctx.program), "LOGIN_REQUIRED", 503)
        async with self.slot(ctx):
            return await managed.manage(
                ctx.harness_id, "login", ctx.authorize, ctx, present, get_code
            )

    async def verify(self, ctx, secret, model, read, search):
        require(
            ctx.harness_id
            in BUILTINS.matching(lambda spec: spec.features.verify_tools),
            "NOT_FOUND",
            404,
        )
        async with self.slot(ctx):
            return await managed.manage(
                ctx.harness_id,
                "verify",
                ctx.authorize,
                ctx,
                secret,
                model,
                read,
                search,
            )

    async def rotate(self, ctx, secret):
        # The answer, title or summary already holds an execution slot.
        require(
            ctx.profile.purpose == "oauth" and ctx.connection, "LOGIN_REQUIRED", 403
        )
        await self.verify_program(ctx)
        result = await managed.manage(
            ctx.harness_id, "rotate", ctx.authorize, ctx, secret
        )
        ctx.authorize()
        if result is not None:
            await self.verify_program(ctx)
        return result

    async def fork(self, ctx, model, effort, ref, state, ticket):
        await self.verify_program(ctx)
        return await managed.fork(ctx, model, effort, ref, state, ticket)

    async def generate(self, ctx, secret, turn):
        # The scheduler already owns one fair slot. Never take a second one.
        await self.verify_program(ctx, personal=turn.personal)
        async with clock.watch(
            clock.INITIALIZE, "HARNESS_INIT_TIMEOUT", dependent=True
        ) as run:
            answer = Answer(turn.delta, turn.replace, run=run)
            observed = replace(
                turn,
                delta=answer.delta,
                replace=answer.replace if turn.replace else None,
            )
            try:

                async def dispatch(child, check):
                    check()
                    await self.generate(replace(ctx, authorize=check), secret, child)

                spec = BUILTINS.require(ctx.harness_id)
                if observed.owner_native and spec.native_sdk:
                    await spec.native_sdk().generate(ctx, secret, observed)
                elif observed.personal:
                    from development import personal

                    await personal.generate(ctx, secret, observed)
                else:
                    async with operations.attach(ctx, observed, dispatch):
                        await managed.generate(ctx, secret, observed)
                ctx.authorize()
                if observed.feedback.error:
                    raise Fault(observed.feedback.error, 503)
                answer.check()
            except Fault as exc:
                # A specific model/tool refusal outranks a generic HTTP failure.
                # Neither can override revocation, cancellation or isolation.
                ctx.authorize()
                if exc.code in {
                    "INTERRUPTED",
                    "AGENT_CHANGED",
                    "HARNESS_CANCELLED",
                    "PERMISSION_DENIED",
                    "EXECUTION_RESOURCE_LIMIT",
                    "INPUT_TOO_LONG",
                    "UNSUPPORTED_EFFORT",
                } or exc.code.endswith(("_ISOLATION", "_POLICY_UNAVAILABLE")):
                    raise
                cause = (
                    observed.feedback.error
                    or run.generation_error
                    or run.transport_error
                )
                if cause and cause != exc.code:
                    raise Fault(cause, 503) from None
                raise
