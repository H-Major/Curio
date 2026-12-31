"""Common admission, lifetime and output limits for an isolated invocation."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import suppress
from pathlib import Path
from typing import TYPE_CHECKING

from db import Fault, finish_io, require
from harness_plugins import activity as clock
from harness_plugins.registry import BUILTINS

from . import platforms
from .platforms.catalog import BUILDS, Build, Runtime, runtime
from .platforms.contract import FAILURE, Image, Session, Target

if TYPE_CHECKING:
    from account_programs import Program


def machine() -> str | None:
    platform = platforms.current()
    return platform.machine() if platform else None


def build() -> Build | None:
    name = machine()
    return BUILDS.get(name) if name else None


def reviewed_node() -> Runtime | None:
    return runtime(machine())


def target() -> Target:
    return platforms.required().target


def installed() -> bool:
    platform = platforms.current()
    return bool(platform and machine() and platform.installed())


def trusted_file(path):
    platform = platforms.current()
    return bool(platform and platform.trusted_file(path))


def helper(command) -> Image:
    entry = target().paths.binary("helper")
    return Image([entry, *command[1:]], mounts={entry: Path(command[0])})


def image(program: Program, *, adapter=False) -> Image:
    """Translate a verified program layout without exposing its identity to the OS."""
    spec = BUILTINS.get(program.harness_id)
    if not spec:
        raise Fault(FAILURE, 503)
    paths = target().paths
    layout = spec.program
    name = layout.binary_name or spec.id
    cli = paths.binary(name)
    command = [cli]
    mounts = {cli: program.executable}
    env = {}
    node = paths.binary("node")
    if adapter:
        require(layout.paired and program.acp is not None, FAILURE, 503)
        assert program.acp is not None
        if program.acp.suffix in (".js", ".cjs", ".mjs"):
            require(program.node is not None, FAILURE, 503)
            assert program.node is not None
            # Never include an adjacent package.json or node_modules directory.
            entry = str(paths.packages / "acp.mjs")
            mounts.update({node: program.node, entry: program.acp})
            command = [node, entry]
        else:
            entry = paths.binary(name + "-acp")
            mounts[entry] = program.acp
            command = [entry]
    elif layout.script and program.electron:
        from account_programs import dsh_electron

        require(dsh_electron.valid(program), FAILURE, 503)
        for name, path in zip(dsh_electron.PARTS, program.dependencies, strict=True):
            mounts[str(paths.binaries / name)] = path
        command.extend(dsh_electron.launch(paths.binaries))
        env["ELECTRON_RUN_AS_NODE"] = "1"
    elif layout.script and program.script:
        require(
            program.node == program.executable and len(program.dependencies) == 1,
            FAILURE,
            503,
        )
        directory = program.dependencies[0]
        relative = program.script.relative_to(directory)
        require(relative.as_posix() == layout.script_entry, FAILURE, 503)
        package = paths.packages / name
        mounts = {node: program.executable, str(package): directory}
        command = [node, str(package.joinpath(*relative.parts))]
    elif layout.script:
        for path in program.dependencies:
            require(
                path.parent == program.executable.parent and path.is_file(),
                FAILURE,
                503,
            )
            mounts[str(paths.binaries / path.name)] = path
    return Image(
        command,
        mounts,
        env=env,
        cli=cli,
        allowed_env=layout.environment,
        ca_variable=layout.ca_variable,
    )


class Process:
    """Own one authorization lease, its egress policy and one platform session."""

    def __init__(self, authorize, network=None):
        self.authorize = authorize
        self.network = network
        self.session: Session | None = None
        self.lock = asyncio.Lock()
        self.launch = asyncio.Lock()
        self.done = False
        self.closing = None
        self.watch = None

    @property
    def process(self):
        return self.session.child if self.session else None

    def check(self):
        require(not self.done, FAILURE, 503)
        self.authorize()

    @staticmethod
    def _limit():
        clock.transport_error(clock.resource_limit("process_exit").code)

    async def start(self, plan: Image, *, timeout=None) -> asyncio.subprocess.Process:
        require(
            self.session is None and not self.launch.locked() and not self.done,
            FAILURE,
            503,
        )
        try:
            async with self.launch, clock.initialization(12):
                self.check()
                require(installed(), FAILURE, 503)
                platform = platforms.required()
                plan.validate()
                bindings = self.network.bindings(plan, platform) if self.network else []
                self.session = platform.new_session(self.check, self.kill, self._limit)
                active = clock.current()
                # Generation has an activity guard. Login and probes also need
                # a watchdog independent of caller progress.
                if timeout is not None or active is None:
                    self.watch = asyncio.create_task(
                        self._timeout(900 if timeout is None else timeout)
                    )
                child = await self.session.start(
                    plan, bindings, active.resources.execution_group if active else None
                )
                self.check()
                clock.progress()
                return child
        except BaseException as exc:
            await self.close()
            if isinstance(exc, Fault) or not isinstance(exc, Exception):
                raise
            raise Fault(FAILURE, 503) from None

    async def _timeout(self, timeout):
        await asyncio.sleep(min(1800, timeout))
        self.kill()

    def kill(self):
        self.done = True
        if self.network:
            self.network.stop()
        if self.session:
            self.session.kill()

    async def read_files(self) -> dict[str, bytes]:
        return await self._request(lambda session: session.read_files())

    async def manager(
        self, *, port, method, path, headers, body=None
    ) -> tuple[int, bytes]:
        """Only the private management endpoint of this particular child."""
        return await self._request(
            lambda session: session.manager(port, method, path, headers, body)
        )

    async def _request[T](self, invoke: Callable[[Session], Awaitable[T]]) -> T:
        async with self.lock:
            self.check()
            if not self.session:
                raise Fault(FAILURE, 503)
            try:
                async with asyncio.timeout(16):
                    value = await invoke(self.session)
                self.check()
                return value
            except BaseException:
                self.kill()
                raise

    async def collect(self) -> dict[str, bytes]:
        """Return only the declared private outputs after the child exits."""
        self.check()
        if not self.session:
            raise Fault(FAILURE, 503)
        files = await self.session.collect()
        self.check()
        return files

    async def close(self, *, acp=None):
        if self.closing is None:
            self.kill()
            self.closing = asyncio.create_task(self._close(acp))
        await finish_io(self.closing)

    async def _close(self, acp):
        # Wait for an in-flight launch to register any late child handle.
        if self.launch.locked():
            async with self.launch:
                pass
        if self.watch:
            self.watch.cancel()
            await asyncio.gather(self.watch, return_exceptions=True)
            self.watch = None
        self.kill()
        # The ACP client must release stdout before the platform drains it.
        if acp is not None:
            with suppress(Exception, asyncio.CancelledError):
                await asyncio.wait_for(acp.close(), 2)
        try:
            if self.session:
                await self.session.close()
        finally:
            if self.network:
                await self.network.close()
                self.network = None

    async def output(self, plan: Image, *, limit=65536, timeout=12):
        try:
            async with asyncio.timeout(timeout):
                proc = await self.start(plan, timeout=timeout)
                assert proc.stdout and proc.stdin
                proc.stdin.close()
                chunks = bytearray()
                while data := await proc.stdout.read(8192):
                    chunks.extend(data)
                    require(len(chunks) <= limit, FAILURE, 503)
                require(await proc.wait() == 0, FAILURE, 503)
                self.authorize()
                return bytes(chunks)
        finally:
            await self.close()
