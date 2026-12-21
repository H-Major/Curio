"""Pure selection rules for first install, explicit update and local restore."""

from dataclasses import dataclass
from pathlib import Path

from harness_plugins.registry import BUILTINS

from . import metadata as md
from . import staging, storage
from .catalog import Catalog
from .files import cached_bytes
from .models import (
    Action,
    Combination,
    Current,
    File,
    History,
    Installation,
    Operation,
    Snapshot,
    Source,
)


@dataclass(frozen=True)
class Observed:
    version: str
    source: str
    identity: str
    managed: File | None


@dataclass(frozen=True)
class Choice:
    operation: Operation
    release: md.Release | None
    components: list[md.Component]
    restore: Combination | None = None

    def versions(self) -> dict[md.Component, str]:
        if self.restore:
            return {k: f.package.version for k, f in self.restore.files.items()}
        assert self.release
        return {k: self.release.components()[k].version for k in self.components}

    def sizes(self, root: Path, source: Source) -> tuple[int, int]:
        if not self.release:
            return 0, 0
        items = [
            staging.packages(root, self.release, key, source)[0]
            for key in self.components
        ]
        return sum(item.size for item in items), sum(
            cached_bytes(root, item) for item in items
        )


@dataclass
class Plans:
    catalog: Catalog
    harness: md.Harness
    root: Path
    active: dict[md.Component, Observed]
    history: History
    source: Source
    # Includes manual selection even when the selected program has disappeared.
    selection: str

    def identity(self) -> str:
        return md.digest(
            [
                self.selection,
                self.harness,
                {
                    key: [p.identity, p.version, p.source]
                    for key, p in self.active.items()
                },
            ]
        )

    def installed(self) -> Combination:
        return Combination(
            files={key: p.managed for key, p in self.active.items() if p.managed},
            external={
                key: p.identity for key, p in self.active.items() if not p.managed
            },
        )

    def install_target(self):
        layout = BUILTINS.require(self.harness).program
        return (
            "adapter" if layout.paired and layout.entry in self.active else layout.entry
        )

    def candidates(self, target: md.Component) -> list[Choice]:
        if target in self.active:
            return []
        result: list[Choice] = []
        for release in self.catalog.match(self.harness):
            components = release.components()
            if target not in components:
                continue
            if target == "adapter":
                keys: list[md.Component] = ["adapter"]
            else:
                keys = [k for k in components if k not in self.active]
            if any(
                (key, current.version) in self.catalog.denied
                or (
                    current.managed
                    and current.managed.package.entry != components[key].entry
                )
                for key, current in self.active.items()
            ):
                continue
            choice = Choice("install", release, keys)
            if not any(other.versions() == choice.versions() for other in result):
                result.append(choice)
                if len(result) == 3:
                    break
        return result

    def update(self, rollback: Choice | None) -> tuple[Choice | None, str | None]:
        if not self.active:
            return None, None
        owned = self.installed().files
        if not owned:
            return None, "VERSION_EXTERNAL"
        layout = BUILTINS.require(self.harness).program
        if layout.paired and layout.entry in owned and "adapter" not in self.active:
            return None, "VERSION_INCOMPLETE"
        matches = self.catalog.match(self.harness)
        if not matches:
            return None, self.catalog.unavailable or "VERSION_UNSUPPORTED"
        release = matches[0]
        packages = release.components()
        changed: list[md.Component] = []
        for key, old in owned.items():
            target = packages[key]
            if (
                md.program_version(target.version)
                < md.program_version(old.package.version)
                and (key, old.package.version) not in self.catalog.denied
            ):
                return None, "VERSION_NEWER"
            if target.entry != old.package.entry:
                changed.append(key)
        if any(
            (k, p.version) in self.catalog.denied
            for k, p in self.active.items()
            if not p.managed
        ):
            return None, "VERSION_EXTERNAL"
        if not changed:
            return None, None
        if (
            rollback
            and rollback.restore
            and all(
                file.package.entry == packages[key].entry
                and file.data_format == release.data_format
                for key, file in rollback.restore.files.items()
            )
        ):
            # The last local combination already is the recommendation.
            # Reverify and reuse it without requiring another archive.
            if any(
                (k, p.version) in self.catalog.denied for k, p in self.active.items()
            ):
                return None, None
            return Choice("update", None, [], rollback.restore), None
        return Choice("update", release, changed), None

    def rollback(self) -> tuple[Choice | None, str | None]:
        old = self.history.previous
        if not old or not old.files:
            return None, self.history.previous_error or "VERSION_NO_PREVIOUS"
        if self.catalog.unavailable:
            return None, self.catalog.unavailable
        current = self.installed()
        if (
            current != self.history.current
            or old.external != current.external
            or old.files.keys() != current.files.keys()
        ):
            return None, "VERSION_INCOMPLETE"
        for key, f in old.files.items():
            if (key, f.package.version) in self.catalog.denied:
                return None, "VERSION_REVOKED"
            if f.data_format != current.files[key].data_format or not md.semver(
                f.app_from
            ) <= md.semver(self.catalog.app) < md.semver(f.app_until):
                return None, "VERSION_DATA"
            if not storage.entry(self.root, key, f.directory).is_file():
                return None, "VERSION_INCOMPLETE"
        if any(
            (k, p.version) in self.catalog.denied
            for k, p in self.active.items()
            if not p.managed
        ):
            return None, "VERSION_EXTERNAL"
        return Choice("rollback", None, [], old), None

    def switches(self):
        rollback, rollback_error = self.rollback()
        update, update_error = self.update(rollback)
        if update and update.restore:
            rollback = None
        return update, update_error, rollback, rollback_error

    def reversible(self, choice: Choice) -> bool:
        if not self.active or any(
            (k, p.version) in self.catalog.denied for k, p in self.active.items()
        ):
            return False
        if choice.release:
            return all(
                f.data_format == choice.release.data_format
                and md.semver(f.app_from)
                <= md.semver(self.catalog.app)
                < md.semver(f.app_until)
                for f in self.installed().files.values()
            )
        return True

    def after(self, choice: Choice, staged: dict[md.Component, File]) -> History:
        before = self.installed()
        current = choice.restore or Combination(
            files={**before.files, **staged}, external=before.external
        )
        previous = (
            before
            if choice.operation != "install" and self.reversible(choice)
            else None
        )
        result = History(current=current, previous=previous)
        if not previous and choice.operation != "install":
            result.previous_error = (
                "VERSION_REVOKED"
                if any(
                    (k, p.version) in self.catalog.denied
                    for k, p in self.active.items()
                )
                else "VERSION_DATA"
            )
        return result

    def describe(self, choice: Choice | None) -> Action | None:
        if not choice:
            return None
        total, cached = choice.sizes(self.root, self.source)
        token = md.digest(
            [
                self.catalog.nonce,
                self.identity(),
                self.catalog.revision,
                choice.operation,
                choice.restore.model_dump() if choice.restore else choice.versions(),
            ]
        )
        return Action(
            action_id=token,
            versions=choice.versions(),
            download_size=total - cached,
            reversible=self.reversible(choice),
        )

    def snapshot(self, progress: Installation) -> Snapshot:
        current: dict[md.Component, Current] = {
            k: Current(
                version=v.version,
                source=v.source,
                managed=v.managed is not None,
                revoked=self.catalog.denied.get((k, v.version)),
            )
            for k, v in self.active.items()
        }
        record = self.catalog.record
        previous = self.history.previous
        matches = self.catalog.match(self.harness)
        layout = BUILTINS.require(self.harness).program
        choices = self.candidates(self.install_target())
        update, update_error, rollback, rollback_error = self.switches()
        first = choices[0] if choices else update
        release = (
            first.release
            if first and first.release
            else matches[0]
            if matches
            else None
        )
        total, cached = first.sizes(self.root, self.source) if first else (0, 0)
        components = release.components() if release else {}
        return Snapshot(
            current=current,
            recommended={
                k: p.version
                for k, p in components.items()
                if k not in self.active or self.active[k].managed
            },
            previous={k: p.package.version for k, p in previous.files.items()}
            if previous
            else {},
            fallback_count=max(0, len(choices) - 1),
            download_size=total - cached,
            download_source=self.source,
            mirror=bool(
                release
                and (
                    all(
                        components[k].mirror
                        or (
                            k == layout.entry
                            and release.alternate
                            and release.alternate.mirror
                        )
                        for k in first.components
                    )
                    if first
                    else release.program.mirror
                )
            ),
            last_success=record.success if record else None,
            check_error=record.error if record else None,
            unavailable=self.catalog.unavailable
            or (None if matches else "VERSION_UNSUPPORTED"),
            update=self.describe(update),
            update_error=update_error,
            rollback=self.describe(rollback),
            rollback_error=rollback_error,
            installation=progress.model_copy(deep=True),
        )
