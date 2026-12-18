"""Use the shared download, staged verification and rollback state machine."""

from contextlib import asynccontextmanager

from db import Fault, require
from harness_versions import metadata as md
from harness_versions import storage, tasks
from harness_versions.models import History, Installation
from harness_versions.plans import Observed, Plans

from .profiles import BUSY, HARNESS, MISSING, VERSION
from .programs import Candidate, probe
from .provider import AntigravityProvider


class Versions(tasks.Tasks):
    def __init__(self, jobs, service: AntigravityProvider, login):
        super().__init__(jobs)
        self.service = service
        self.login = login
        self._progress = Installation(target=HARNESS)
        self.checked: Candidate | None = None

    @property
    def progress(self):
        return self._progress

    @progress.setter
    def progress(self, value: Installation):
        self._progress = value

    def plans(self):
        s = self.service
        active: dict[md.Component, Observed] = {}
        p = s.program
        selected = s.settings.selection
        stored = s.settings.history.current.files.get(HARNESS)
        if p and p.current:
            active[HARNESS] = Observed(p.version, p.source, p.key, p.managed)
        elif (
            selected
            and selected.source == "app"
            and stored
            and (HARNESS, stored.package.version) in s.catalog.denied
        ):
            # Discovery never executes a revoked entry. Keep its version available
            # for recovery after restart, without making it a usable candidate.
            active[HARNESS] = Observed(
                stored.package.version, "app", selected.fingerprint, stored
            )
        elif not p and s.candidates:
            # Discovery suppresses duplicate downloads but does not confer consent.
            match = next((c for c in s.candidates.values() if c.current), None)
            if match and self.progress.operation == "install":
                active[HARNESS] = Observed(match.version, match.source, match.key, None)
        return Plans(
            s.catalog,
            HARNESS,
            s.root,
            active,
            s.settings.history,
            s.settings.download_source,
            md.digest(
                [
                    selected.model_dump() if selected else None,
                    s.settings.history.model_dump(),
                ]
            ),
        )

    def busy(self, *, locked=False):
        s = self.service
        return bool(
            self.jobs.busy(HARNESS)
            or s.inflight
            or s.refreshing
            or self.login.pending
            or (not locked and s.operation.locked())
        )

    @asynccontextmanager
    async def gate(self):
        async with self.service.operation, self.jobs.gate:
            yield

    async def recheck(self, initial):
        s = self.service
        require(not self.busy(locked=True), BUSY)
        if self.progress.operation == "install":
            await s.scan()
            if s.candidates:
                if initial:
                    s.changed()
                    return
                raise Fault("PROGRAM_CHANGED", 409)

    async def validate(self, history: History):
        s = self.service
        file = history.current.files[HARNESS]
        path = storage.entry(s.root, HARNESS, file.directory)
        try:
            self.checked = await probe(path, s.target.owner, s.catalog, "app", file)
        except Fault as exc:
            if exc.code in (MISSING, VERSION):
                raise Fault("INSTALL_INCOMPATIBLE", 503) from None
            raise

    async def commit(self, history: History):
        require(self.checked and self.checked.current, "PROGRAM_CHANGED")
        await self.service.choose(self.checked, history=history)
        self.checked = None

    async def reconcile(self):
        s = self.service
        await s.drop_all()
        await s.scan()
        await s.reload()
