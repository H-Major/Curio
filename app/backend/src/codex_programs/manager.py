"""One immutable selection shared by login, ACP workers and credential refresh."""

import asyncio
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from db import Fault, require
from private_files import is_link, write_private

from . import artifacts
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

    @property
    def ready(self):
        return self.cli is not None and self.adapter is not None

    def valid(self):
        return bool(
            self.cli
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
    def __init__(self, data: Path):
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
        self.selection = Selection(cli.selected, adapter.selected)
        self.candidates = {uuid4().hex: option for option in cli.alternatives}
        if self.selection != previous:
            self.revision += 1
        if self.progress.task_id is None:
            self.restore_progress()

    async def detect(self, prefs: Preferences):
        require(not self.load_error, "PROGRAM_SETTINGS", 503)
        return await asyncio.gather(
            discover(self.root, prefs, "cli"), discover(self.root, prefs, "adapter")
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
                    pin = (await inspect(Path(value), target, "manual")).pin()
                except PROBE_ERRORS as exc:
                    raise Fault(failure(exc).error or "PROGRAM_MISSING", 422) from None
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
        # Recheck both the failed pin and the exact candidate before committing.
        if (
            not candidate.valid("cli")
            or (await discover(self.root, self.prefs, "cli")).selected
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
            "cli" if self.needs_cli and artifacts.cli_package() else "adapter"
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
        packages = self.needed(target)
        if packages:
            progress.downloaded = sum(
                artifacts.cached_bytes(self.root, item) for item in packages
            )
            progress.total = sum(item.size for item in packages)
        return progress

    def needed(self, target: Target):
        items = []
        if target == "cli":
            if not self.needs_cli:
                return []
            item = artifacts.cli_package()
            if item is None:
                raise Fault("INSTALL_UNSUPPORTED", 503)
            items.append(item)
        if not self.selection.adapter:
            items.append(artifacts.ADAPTER)
        return items

    async def publish(self, releases: dict[Target, str]):
        prefs = self.prefs.model_copy()
        for target, name in releases.items():
            setattr(prefs, target + "_release", name)
            setattr(prefs, target, None)
            setattr(prefs, "pending_" + target, "")
        cli, adapter = await self.detect(prefs)
        for target, result in (("cli", cli), ("adapter", adapter)):
            if target in releases:
                require(
                    result.selected and result.selected.source == "app",
                    "PROGRAM_CHANGED",
                )
        self.save(prefs)
        self.apply(cli, adapter)

    def state(self):
        item = artifacts.cli_package()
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
            installable=self.needs_cli and item is not None,
            cli_version=artifacts.CLI_VERSION,
            cli_size=item.size if item else None,
            adapter_size=artifacts.ADAPTER.size,
            installation=self.progress.model_copy(),
        )
