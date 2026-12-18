"""dsh wheel installs share the version task, cancellation and rollback gates."""

from contextlib import asynccontextmanager

from db import Fault, require
from harness_versions import storage, tasks
from harness_versions.metadata import digest
from harness_versions.models import Installation
from harness_versions.plans import Observed, Plans

from .profiles import BUSY, HARNESS, MISSING, VERSION
from .programs import probe


class Versions(tasks.Tasks):
    def __init__(self, jobs, service, login):
        super().__init__(jobs)
        self.service = service
        self.login = login
        self._progress = Installation(target=HARNESS)
        self.checked = None

    @property
    def progress(self):
        return self._progress

    @progress.setter
    def progress(self, value):
        self._progress = value

    def plans(self):
        s = self.service
        p = s.program
        selection = s.settings.selection
        stored = s.settings.history.current.files.get(HARNESS)
        active = {}
        if p and p.current:
            active[HARNESS] = Observed(p.version, p.source, p.key, p.managed)
        elif (
            selection
            and selection.source == "app"
            and stored
            and (HARNESS, stored.package.version) in s.catalog.denied
        ):
            active[HARNESS] = Observed(
                stored.package.version, "app", selection.fingerprint, stored
            )
        elif not p:
            match = next(
                (x for x in s.candidates.values() if x.current and not x.electron), None
            )
            if match:
                active[HARNESS] = Observed(match.version, match.source, match.key, None)
        return Plans(
            s.catalog,
            HARNESS,
            s.root,
            active,
            s.settings.history,
            s.settings.download_source,
            digest(
                [
                    selection.model_dump() if selection else None,
                    s.settings.history.model_dump(),
                ]
            ),
        )

    def busy(self, *, locked=False):
        return bool(
            self.jobs.busy(HARNESS)
            or self.service.inflight
            or self.login.pending
            or (not locked and self.service.operation.locked())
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
            if s.program or any(not c.electron for c in s.candidates.values()):
                if initial:
                    s.changed()
                else:
                    raise Fault("PROGRAM_CHANGED")

    async def validate(self, history):
        s = self.service
        file = history.current.files[HARNESS]
        try:
            self.checked = await probe(
                storage.entry(s.root, HARNESS, file.directory),
                s.target.owner,
                s.catalog,
                file,
            )
        except Fault as exc:
            if exc.code in (MISSING, VERSION):
                raise Fault("INSTALL_INCOMPATIBLE", 503) from None
            raise

    async def commit(self, history):
        require(self.checked and self.checked.current, "PROGRAM_CHANGED")
        await self.service.choose(self.checked, history=history)
        self.checked = None

    async def reconcile(self):
        await self.service.drop_all()
        await self.service.scan()
        await self.service.reload()
