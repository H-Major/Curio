"""OpenCode version transitions reuse the profile lock and the active sandbox policy."""

import asyncio
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

from codex_programs.probe import native
from db import Fault, require
from harness_versions import metadata as md
from harness_versions import storage, tasks
from harness_versions.models import File, History, Installation
from harness_versions.plans import Observed, Plans
from sandbox.policy import Sandbox, Target, identity

from .client import Client
from .provider import OpenCodeAcpProvider
from .runtime import Manager, Runtime, configuration


async def verify_program(sandbox: Sandbox, binary: Path, package: md.Package):
    """Real local auth and ACP handshakes in a disposable home. No user profile."""
    target = Target(sandbox, "opencode")
    try:
        await asyncio.to_thread(native, binary)
        await target.select(binary)
        expected = target.plan.mode
        require(not target.incompatible, "INSTALL_INCOMPATIBLE", 503)
        with tempfile.TemporaryDirectory(prefix="curiotree-check-") as folder:
            runtime = Runtime(binary, Path(folder) / "probe", target=target)
            try:
                version = await runtime.version()
                require(version == package.version, "INSTALL_VERSION_MISMATCH", 503)
                runtime.write_config(configuration({}))
                async with asyncio.timeout(40):
                    async with Manager(runtime) as manager:
                        await manager.request("model")
                    client = Client(runtime)
                    try:
                        await client.start()
                    finally:
                        await client.close()
                require(
                    not target.changed and target.plan.mode == expected,
                    "SANDBOX_CHECK_FAILED",
                    503,
                )
            finally:
                if target.windows_profiles:
                    from sandbox.windows import remove_profile

                    for path in target.windows_profiles:
                        await asyncio.to_thread(remove_profile, path)
    except ValueError:
        raise Fault("INSTALL_INCOMPATIBLE", 503) from None
    except Fault as exc:
        if exc.code == "OPENCODE_VERSION":
            raise Fault("INSTALL_INCOMPATIBLE", 503) from None
        raise
    return target


class Versions(tasks.Tasks):
    def __init__(self, jobs, service: OpenCodeAcpProvider, drop):
        super().__init__(jobs)
        self.service = service
        self.drop = drop
        self._progress = Installation(target="opencode")
        self.checked: Target | None = None

    @property
    def progress(self):
        return self._progress

    @progress.setter
    def progress(self, value: Installation):
        self._progress = value

    def plans(self):
        s = self.service
        active: dict[md.Component, Observed] = {}
        binary = getattr(s, "binary", None)
        key = md.digest(identity(binary))
        if s.version:
            source = "app" if s.managed else "manual" if s.path else "path"
            active["opencode"] = Observed(s.version, source, key, s.managed)
        return Plans(
            s.catalog,
            "opencode",
            s.root,
            active,
            s.history,
            s.source,
            md.digest([s.path, s.history.model_dump(), key]),
        )

    def busy(self, *, locked=False):
        s = self.service
        return bool(
            self.jobs.busy("opencode")
            or (not locked and s.operation.locked())
            or (s.login and not s.login.done())
            or s.inflight
        )

    @asynccontextmanager
    async def gate(self):
        # Existing profile operations always acquire the operation lock first.
        async with self.service.operation, self.jobs.gate:
            yield

    async def recheck(self, initial: bool):
        s = self.service
        require(
            not self.jobs.busy("opencode") and not (s.login and not s.login.done()),
            "OPENCODE_BUSY",
        )
        if initial and s.revoked:
            raise Fault("VERSION_REVOKED", 503)
        if self.progress.operation != "install":
            return
        try:
            await s.detect()
        except Fault as exc:
            if exc.code not in ("OPENCODE_MISSING", "OPENCODE_VERSION"):
                raise
            s.version = None
            s.managed = None
            s.program_error = exc.code
            s.sync()
        else:
            if s.enabled and not s.program_error:
                await s.reload()
            s.sync()
            s.on_capabilities()

    async def validate(self, history: History):
        s = self.service
        file = history.current.files["opencode"]
        self.checked = await verify_program(
            s.target.owner,
            storage.entry(s.root, "opencode", file.directory),
            file.package,
        )
        if s.target.plan.mode == "sandbox":
            require(self.checked.plan.mode == "sandbox", "SANDBOX_CHECK_FAILED", 503)

    async def commit(self, history: History):
        s = self.service
        candidate = self.checked
        assert candidate and candidate.binary
        require(not candidate.changed, "PROGRAM_CHANGED")
        file: File = history.current.files["opencode"]
        require(
            ("opencode", file.package.version) not in s.catalog.denied,
            "VERSION_REVOKED",
            503,
        )
        old = (
            s.path,
            s.history,
            s.version,
            s.managed,
            s.program_error,
            getattr(s, "binary", Path("opencode")),
        )
        s.path = ""
        s.history = history
        s.binary = candidate.binary
        s.version = file.package.version
        s.managed = file
        s.program_error = None
        try:
            s.save()
        except BaseException:
            s.path, s.history, s.version, s.managed, s.program_error, s.binary = old
            s.sync()
            raise
        s.target.binary = candidate.binary
        s.target.program_id = candidate.program_id
        s.target.incompatible = candidate.incompatible
        s.target.invalidate()
        self.checked = None

    async def reconcile(self):
        s = self.service
        for c in list(s.connections.values()):
            await self.drop(c)
            c.retired = False
            c.runtime.binary = s.binary
            c.models.clear()
        if s.enabled:
            await s.reload()
        s.sync()
        s.on_capabilities()
