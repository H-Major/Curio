"""One immutable selection shared by login, ACP workers and credential refresh."""

import asyncio
from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4

from db import Fault, require
from harness_versions import files as artifacts
from harness_versions import metadata as md
from harness_versions.catalog import Catalog
from harness_versions.models import History
from harness_versions.plans import Observed, Plans
from private_files import is_link, write_private

from . import probe
from .discovery import PROBE_ERRORS, Program, Result, discover, failure, inspect
from .models import (
    Candidate,
    Component,
    Installation,
    Paths,
    Preferences,
    Source,
    State,
    Target,
)
from .paths import PLATFORM, allowed, data_root


@dataclass(frozen=True)
class Selection:
    cli: Program | None = None
    adapter: Program | None = None

    catalog: Catalog | None = field(default=None, compare=False)

    @property
    def blocked(self):
        if not self.catalog:
            return False
        return bool(
            (self.cli and ("cli", self.cli.version) in self.catalog.denied)
            or (
                self.adapter
                and ("adapter", self.adapter.version) in self.catalog.denied
            )
        )

    @property
    def ready(self):
        return self.cli is not None and self.adapter is not None

    def valid(self):
        return bool(
            not self.blocked
            and self.cli
            and self.adapter
            and self.cli.valid("cli")
            and self.adapter.valid("adapter")
        )

    def command(self):
        if self.cli is None or not self.valid():
            raise Fault("CODEX_UNREACHABLE", 503)
        return self.cli.command()

    def adapter_command(self):
        if self.adapter is None or not self.valid():
            raise Fault("CODEX_UNREACHABLE", 503)
        return self.adapter.command()


class Programs:
    def __init__(self, data: Path, catalog: Catalog | None = None):
        self.catalog = catalog or Catalog(data)
        self.root = data_root(data)
        self.settings = self.root / "preferences.json"
        self.selection = Selection()
        self.prefs = Preferences()
        self.program = Component()
        self.adapter = Component()
        self.candidates: dict[str, Program] = {}
        self.progress = Installation()
        self.revision = 0
        self.load_error = False
        try:
            if (
                not allowed(self.settings)
                or is_link(self.settings)
                or is_link(self.root)
            ):
                raise ValueError
            if self.settings.exists():
                self.prefs = Preferences.model_validate_json(self.settings.read_bytes())
        except (OSError, ValueError):
            # Do not silently release a manual pin after a machine preference failure.
            self.block()

    def block(self):
        self.load_error = True
        self.program = self.adapter = Component(
            status="restricted", error="PROGRAM_SETTINGS"
        )

    def save(self, prefs: Preferences):
        require(not self.load_error, "PROGRAM_SETTINGS", 503)
        try:
            artifacts.private_dir(self.root)
            write_private(self.settings, prefs.model_dump())
        except (OSError, ValueError):
            raise Fault("PROGRAM_SETTINGS", 503) from None
        self.prefs = prefs

    def import_legacy(self, legacy: dict):
        # This is deliberately not a pin. Even an absolute old path must be confirmed.
        updated = self.prefs.model_copy()
        for target, key in (("cli", "codex_path"), ("adapter", "acp_adapter_path")):
            value = legacy.get(key)
            if (
                isinstance(value, str)
                and value
                and len(value) <= 4096
                and allowed(Path(value))
                and not getattr(updated, target)
                and not getattr(updated, "pending_" + target)
            ):
                setattr(updated, "pending_" + target, value)
        if updated != self.prefs:
            self.save(updated)

    def apply(self, cli: Result, adapter: Result):
        previous = self.selection
        self.program, self.adapter = cli.status, adapter.status
        self.selection = Selection(cli.selected, adapter.selected, self.catalog)
        self.candidates = {uuid4().hex: option for option in cli.alternatives}
        if self.selection != previous:
            self.revision += 1
        if self.progress.task_id is None:
            self.restore_progress()

    async def detect(self, prefs: Preferences):
        require(not self.load_error, "PROGRAM_SETTINGS", 503)
        return await asyncio.gather(
            discover(self.root, prefs, "cli", self.catalog),
            discover(self.root, prefs, "adapter", self.catalog),
        )

    async def check(self):
        if not self.load_error:
            self.apply(*await self.detect(self.prefs))

    def source(self, value: Source):
        self.save(self.prefs.model_copy(update={"download_source": value}))

    async def set_paths(self, body: Paths):
        require(not self.load_error, "PROGRAM_SETTINGS", 503)
        prefs = self.prefs.model_copy()
        changes: dict[Target, str] = {}
        if "codex_path" in body.model_fields_set:
            changes["cli"] = body.codex_path.strip()
        if "acp_adapter_path" in body.model_fields_set:
            changes["adapter"] = body.acp_adapter_path.strip()
        for target, value in changes.items():
            pin = None
            if value:
                try:
                    program = await inspect(
                        Path(value), target, "manual", catalog=self.catalog
                    )
                    pin = program.pin()
                except PROBE_ERRORS as exc:
                    raise Fault(failure(exc).error or "PROGRAM_MISSING", 422) from None
                require(
                    (target, program.version) not in self.catalog.denied,
                    "VERSION_REVOKED",
                    422,
                )
            setattr(prefs, target, pin)
            setattr(prefs, f"pending_{target}", "")
        cli, adapter = await self.detect(prefs)
        if (changes.get("cli") and not cli.selected) or (
            changes.get("adapter") and not adapter.selected
        ):
            raise Fault("PROGRAM_CHANGED")
        self.save(prefs)
        self.apply(cli, adapter)

    async def select(self, candidate_id: str):
        candidate = self.candidates.get(candidate_id)
        require(self.prefs.cli and candidate, "PROGRAM_CHANGED")
        assert candidate is not None
        require(
            ("cli", candidate.version) not in self.catalog.denied,
            "VERSION_REVOKED",
            422,
        )
        # Recheck both the failed pin and the exact candidate before committing.
        if (
            not candidate.valid("cli")
            or (await discover(self.root, self.prefs, "cli", self.catalog)).selected
        ):
            await self.check()
            raise Fault("PROGRAM_CHANGED")
        prefs = self.prefs.model_copy(
            update={"cli": candidate.pin(), "pending_cli": ""}
        )
        cli, adapter = await self.detect(prefs)
        if not cli.selected or cli.selected.identity != candidate.identity:
            await self.check()
            raise Fault("PROGRAM_CHANGED")
        self.save(prefs)
        self.apply(cli, adapter)

    @property
    def needs_cli(self):
        return (
            not self.load_error and self.selection.cli is None and not self.candidates
        )

    def restore_progress(self):
        # Wait for discovery before counting files. A combined install may have
        # a complete CLI archive and only part of the adapter after a restart.
        target: Target = (
            "cli" if self.needs_cli and self.plans().candidates("cli") else "adapter"
        )
        progress = self.prepare(target)
        self.progress = Installation()
        if progress.total and 0 < progress.downloaded < progress.total:
            progress.stage = "cancelled"
            progress.source = "cache"
            self.progress = progress

    def prepare(self, target: Target, task_id: str | None = None):
        require(not self.load_error, "PROGRAM_SETTINGS", 503)
        progress = Installation(task_id=task_id, stage="preparing", target=target)
        packages = self.needed(target, optional=True)
        if packages:
            progress.downloaded = sum(
                artifacts.cached_bytes(self.root, item) for item in packages
            )
            progress.total = sum(item.size for item in packages)
        return progress

    def plans(self):
        active: dict[md.Component, Observed] = {}
        for target in ("cli", "adapter"):
            program = getattr(self.selection, target)
            if program:
                active[target] = Observed(
                    program.version, program.source, program.identity, program.managed
                )
        state = self.prefs.model_dump(exclude={"download_source"})
        return Plans(
            self.catalog,
            "codex",
            self.root,
            active,
            self.prefs.history,
            self.prefs.download_source,
            md.digest([self.revision, state]),
        )

    def needed(self, target: Target, *, optional=False):
        if (target == "cli" and not self.needs_cli) or (
            target == "adapter" and self.selection.adapter
        ):
            return []
        choices = self.plans().candidates(target)
        if not choices:
            if optional:
                return []
            raise Fault(self.catalog.unavailable or "INSTALL_UNSUPPORTED", 503)
        choice = choices[0]
        assert choice.release
        return [
            artifacts.Artifact(
                k, choice.release.components()[k], choice.release.platform
            )
            for k in choice.components
        ]

    def proposed(self, history: History):
        prefs = self.prefs.model_copy(update={"history": history})
        for target, file in history.current.files.items():
            require(target in ("cli", "adapter"), "INSTALL_INTEGRITY", 503)
            setattr(prefs, target + "_release", file.directory)
            setattr(prefs, target, None)
            setattr(prefs, "pending_" + target, "")
        return prefs

    async def validate(self, history: History):
        """Test the actual pair without touching login, preferences or the scheduler."""
        prefs = self.proposed(history)
        cli, adapter = await self.detect(prefs)
        for key, result in (("cli", cli), ("adapter", adapter)):
            if key in history.current.files:
                if result.status.error in (
                    "INSTALL_INTEGRITY",
                    "INSTALL_VERSION_MISMATCH",
                ):
                    raise Fault(result.status.error, 503)
                if result.status.status == "timeout":
                    raise Fault("PROGRAM_TIMEOUT", 503)
                if result.status.status == "restricted":
                    raise Fault("INSTALL_PERMISSION", 503)
                if not result.selected:
                    raise Fault(
                        "INSTALL_INCOMPATIBLE"
                        if result.status.status == "incompatible"
                        else "INSTALL_CHECK_FAILED",
                        503,
                    )
                require(
                    result.selected.managed == history.current.files[key],
                    "PROGRAM_CHANGED",
                )
            elif key in history.current.external:
                require(
                    result.selected
                    and result.selected.identity == history.current.external[key],
                    "PROGRAM_CHANGED",
                )
        pair = Selection(cli.selected, adapter.selected, self.catalog)
        require(not pair.blocked, "VERSION_REVOKED", 503)
        if cli.selected and adapter.selected:
            try:
                await probe.check_pair(cli.selected.path, adapter.selected.command())
            except ValueError:
                raise Fault("INSTALL_INCOMPATIBLE", 503) from None
        return cli, adapter

    def publish(self, history: History, checked: tuple[Result, Result]):
        parts: tuple[tuple[Target, Result], ...] = (
            ("cli", checked[0]),
            ("adapter", checked[1]),
        )
        for key, result in parts:
            if result.selected:
                require(result.selected.valid(key), "PROGRAM_CHANGED")
                require(
                    (key, result.selected.version) not in self.catalog.denied,
                    "VERSION_REVOKED",
                    503,
                )
        self.save(self.proposed(history))
        self.apply(*checked)

    def state(self):
        matches = self.catalog.match("codex")
        plans = self.plans()
        choices = plans.candidates("cli")
        adapter_choices = plans.candidates("adapter")
        release = choices[0].release if choices else matches[0] if matches else None
        item = release.program if release else None
        adapter_release = (
            (adapter_choices[0].release if adapter_choices else None)
            if self.selection.cli and not self.selection.adapter
            else release
        )
        return State(
            platform=PLATFORM,
            mode="manual" if self.prefs.cli else "auto",
            program=self.program,
            adapter=self.adapter,
            candidates=[
                Candidate(
                    candidate_id=k, path=str(p.path), source=p.source, version=p.version
                )
                for k, p in self.candidates.items()
            ],
            download_source=self.prefs.download_source,
            installable=self.needs_cli and bool(choices),
            cli_version=item.version if item else "",
            cli_size=item.size if item else None,
            adapter_size=adapter_release.adapter.size
            if adapter_release and adapter_release.adapter
            else 0,
            installation=self.progress.model_copy(),
        )
