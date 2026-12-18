"""One host preference and independent, revocable execution plans per Harness."""

import asyncio
import platform
import sys
from collections import Counter
from collections.abc import Awaitable, Callable
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from db import Fault, remote_request, require
from private_files import is_link, write_private

from . import linux
from .models import Component, Execution, Harness, Platform, Preferences


def host_platform() -> Platform:
    if sys.platform == "linux":
        return "wsl2" if "microsoft" in platform.release().lower() else "linux"
    if sys.platform == "win32":
        return "windows"
    return "macos" if sys.platform == "darwin" else "other"


def identity(path: Path | None):
    if path is None:
        return None
    try:
        info = path.stat()
        return (
            str(path),
            info.st_dev,
            info.st_ino,
            info.st_size,
            info.st_mtime_ns,
            info.st_ctime_ns,
        )
    except OSError:
        return (str(path),)


def component_name(system: Platform):
    if system in ("linux", "wsl2"):
        return "Bubblewrap"
    if system == "windows":
        return "AppContainer"
    if system == "macos":
        return "App Sandbox"
    return "unknown"


def inspect_host(system: Platform, root: Path) -> Component:
    if system in ("linux", "wsl2"):
        return linux.probe()
    if system == "windows":
        from . import windows

        return windows.probe(root)
    if system == "macos":
        from . import macos

        return macos.probe(root)
    return Component(name="unknown", status="incompatible", reason="UNSUPPORTED_SYSTEM")


@dataclass(frozen=True)
class Plan:
    mode: Execution
    generation: int


class LaunchFailure(Exception):
    """The isolation mechanism failed before executing the target program."""


class Target:
    def __init__(self, owner: "Sandbox", harness_id: str):
        self.owner = owner
        self.harness_id = harness_id
        self.binary: Path | None = None
        self.program_id = None
        self.incompatible: str | None = None
        self.generation = 0
        self.running: Counter[Execution] = Counter()
        self.processes: dict[int, tuple[Plan, asyncio.subprocess.Process]] = {}
        self.windows_profiles: set[Path] = set()
        self.on_change: Callable[[], None] = lambda: None
        self.recheck: Callable[[], Awaitable[None]] | None = None
        self.enabled: Callable[[], bool] = lambda: True

    @property
    def plan(self) -> Plan:
        component = self.owner.component
        mode: Execution
        if self.owner.read_error:
            mode = "blocked"
        elif self.owner.preferences.mode == "off":
            mode = "direct"
        elif component.status in ("checking", "error"):
            mode = "blocked"
        elif component.status != "ready" or self.incompatible:
            mode = "direct"
        else:
            mode = "sandbox"
        return Plan(mode, self.generation)

    @property
    def lan_allowed(self):
        return self.plan.mode == "sandbox" and not self.changed

    @property
    def changed(self) -> bool:
        return self.owner.changed or self.program_id != identity(self.binary)

    def invalidate(self):
        self.generation += 1
        self.on_change()

    async def select(self, binary: Path):
        await self.owner.ensure()
        async with self.owner.lock:
            program_id = identity(binary)
            if self.binary == binary and self.program_id == program_id:
                return
            incompatible = await self.compatibility(binary, self.owner.component)
            require(
                program_id == identity(binary) and not self.owner.changed,
                "PROGRAM_CHANGED"
                if self.harness_id in ("antigravity", "dsh")
                else "OPENCODE_CHANGED",
                409,
            )
            self.binary = binary
            self.program_id = program_id
            self.incompatible = incompatible
            self.invalidate()

    async def compatibility(
        self, binary: Path | None, component: Component
    ) -> str | None:
        if not binary or component.status not in ("ready", "missing"):
            return None
        if self.owner.platform == "macos":
            from . import macos

            if not await asyncio.to_thread(
                macos.compatible, self.owner.path.parent, binary
            ):
                return "PROGRAM_INCOMPATIBLE"
        return None

    def authorize(self) -> Plan:
        plan = self.plan
        if remote_request.get():
            require(self.lan_allowed, "PERMISSION_DENIED", 403)
        require(plan.mode != "blocked", "SANDBOX_CHECK_FAILED", 503)
        require(not self.changed, "SANDBOX_CHECK_FAILED", 503)
        return plan

    @contextmanager
    def active(self, plan: Plan):
        self.running[plan.mode] += 1
        try:
            yield
        finally:
            self.running[plan.mode] -= 1

    def snapshot(self) -> Harness:
        live = Counter(
            plan.mode
            for plan, proc in self.processes.values()
            if proc.returncode is None
        )
        return Harness(
            harness_id=self.harness_id,
            protection="system",
            next_run=self.plan.mode,
            sandbox_tasks=self.running["sandbox"],
            direct_tasks=self.running["direct"],
            sandbox_processes=live["sandbox"],
            direct_processes=live["direct"],
            lan_paused=not self.lan_allowed,
            reason="PREFERENCES_INVALID"
            if self.owner.read_error
            else self.incompatible,
        )


class Sandbox:
    def __init__(self, data: Path):
        self.path = data.absolute() / "sandbox.json"
        self.platform: Platform = host_platform()
        self.preferences = Preferences()
        self.component = Component(
            name=component_name(self.platform), status="checking"
        )
        self.targets: dict[str, Target] = {}
        self.lock = asyncio.Lock()
        self.probing = False
        self.signature = None
        self.on_change: Callable[[], None] = lambda: None
        self.read_error = False
        try:
            if is_link(self.path):
                raise OSError()
            if self.path.exists():
                self.preferences = Preferences.model_validate_json(
                    self.path.read_bytes()
                )
        except (OSError, ValueError):
            # Don't silently overwrite a damaged preference or assume "off".
            self.read_error = True

    def register(self, harness_id: str) -> Target:
        if harness_id not in self.targets:
            self.targets[harness_id] = Target(self, harness_id)
        return self.targets[harness_id]

    def fingerprint(self):
        if self.platform in ("linux", "wsl2"):
            return (identity(Path("/usr/bin/bwrap")), identity(Path("/bin/bwrap")))
        if self.platform == "macos":
            from . import bundled, macos

            return tuple(
                identity(directory / name)
                for directory in (macos.BUNDLE, macos.helper(self.path.parent))
                for name in (*macos.PROGRAMS, bundled.MANIFEST)
            )
        if self.platform == "windows" and sys.platform == "win32":
            from . import bundled, windows, windows_host

            return tuple(
                identity(path)
                for path in (
                    windows_host.host(),
                    *(
                        windows_host.system() / name
                        for name in (
                            "userenv.dll",
                            "kernel32.dll",
                            "icacls.exe",
                            "curl.exe",
                        )
                    ),
                    Path(__file__).with_name("AppContainer.cs"),
                    Path(__file__).with_name("LocalModel.cs"),
                    *(
                        directory / name
                        for directory in (
                            windows.BUNDLE,
                            windows.helper(self.path.parent),
                        )
                        for name in (*windows_host.PROGRAMS, bundled.MANIFEST)
                    ),
                )
            )
        return self.platform

    @property
    def changed(self) -> bool:
        return self.signature != self.fingerprint()

    async def ensure(self):
        if self.changed:
            await self.check(force=False)

    async def check(self, *, force: bool = True):
        async with self.lock:
            if force or self.changed:
                await self._check()

    async def _check(self):
        before = {t: (t.plan, t.incompatible) for t in self.targets.values()}
        old = self.component
        previous_signature = self.signature
        signature = self.fingerprint()
        self.probing = True
        try:
            try:
                result = await asyncio.to_thread(
                    inspect_host, self.platform, self.path.parent
                )
                # Publish only after all probes finish. While waiting, keep the
                # previous state (especially "off") in force for other requests.
                matches = {
                    target: await target.compatibility(target.binary, result)
                    for target in list(self.targets.values())
                    if target.enabled()
                }
                if signature != self.fingerprint():
                    raise OSError()
                self.component = result
                self.signature = signature
                for target, reason in matches.items():
                    target.incompatible = reason
            except Exception:  # noqa: BLE001 - diagnostics must never contain local paths
                self.component = Component(
                    name=component_name(self.platform),
                    status="error",
                    reason="PROBE_FAILED",
                )
                self.signature = signature
        finally:
            self.probing = False
        changed = False
        for target, previous in before.items():
            if (target.plan, target.incompatible) != previous or (
                target.plan.mode == "sandbox" and previous_signature != signature
            ):
                target.invalidate()
                changed = True
        if old != self.component or changed:
            self.on_change()

    async def update(self, changes: dict):
        async with self.lock:
            repairing = self.read_error
            require(not repairing or "mode" in changes, "SANDBOX_SAVE_FAILED", 503)
            value = Preferences.model_validate(
                {**self.preferences.model_dump(), **changes}
            )
            if self.preferences == value and not self.read_error:
                return
            if (repairing or self.preferences.mode == "off") and value.mode == "auto":
                await self._check()
            try:
                if is_link(self.path):
                    raise OSError()
                write_private(self.path, value.model_dump())
            except OSError:
                raise Fault("SANDBOX_SAVE_FAILED", 503) from None
            old = self.preferences
            self.read_error = False
            self.preferences = value
            if old.mode != value.mode or repairing:
                for target in self.targets.values():
                    target.invalidate()
                self.on_change()
