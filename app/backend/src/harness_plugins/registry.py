"""One reviewed, static registration point. Never import modules named by data."""

from __future__ import annotations

import re
from types import MappingProxyType

from .antigravity.spec import SPEC as ANTIGRAVITY
from .codex.spec import SPEC as CODEX
from .contracts import HarnessSpec
from .dsh.spec import SPEC as DSH
from .opencode.spec import SPEC as OPENCODE
from .workbuddy_code_cn.spec import SPEC as WORKBUDDY_CODE_CN

_ID = re.compile("[a-z][a-z0-9_-]{0,31}")
_RESERVED = {
    "login",
    "logout",
    "check",
    "fake",
    "program",
    "settings",
    "admin",
    "security",
    "versions",
    "endpoints",
    "cli",
    "adapter",
    "node",
    "install",
}


_FORMATS = {
    "npm_pair": 1,
    "github_cli": 1,
    "google_cli": 2,
    "wheel": 3,
    "desktop_sdk": 1,
}
_METHODS = {
    "native": set(),
    "device": {"login", "api_key"},
    "provider": {"free", "console", "provider_key", "custom"},
    "key": {"login", "api_key"},
    "oauth_key": {"login", "api_key", "custom"},
}


class Registry:
    def __init__(self, specs):
        by_id: dict[str, HarnessSpec] = {}
        catalogs = {}
        for spec in specs:
            name = spec.id
            if (
                not _ID.fullmatch(name)
                or name in _RESERVED
                or name in by_id
                or spec.contract_version != 1
                or not spec.display_name.strip()
                or not callable(spec.driver)
                or (spec.native_sdk is not None and not callable(spec.native_sdk))
                or not callable(spec.selection)
                or (spec.program.probe is not None and not callable(spec.program.probe))
                or (
                    spec.program.installations is not None
                    and not callable(spec.program.installations)
                )
                or (
                    spec.program.desktop is not None
                    and not (
                        callable(spec.program.desktop.locations)
                        and callable(spec.program.desktop.matches)
                        and callable(spec.program.desktop.verify)
                        and (
                            spec.program.desktop.relocated is None
                            or callable(spec.program.desktop.relocated)
                        )
                    )
                )
                or spec.routes not in _METHODS
                or (spec.routes == "native" and not callable(spec.native_sources))
                or bool(spec.program.sdk) != (spec.release.profile == "desktop_sdk")
                or (
                    spec.program.sdk
                    and (not callable(spec.program.sdk) or spec.release.published)
                )
                or set(spec.features.methods) != _METHODS[spec.routes]
                or len(spec.features.methods) != len(_METHODS[spec.routes])
                or (spec.features.connections == "single") != (spec.routes == "device")
                or (spec.key_profile is not None)
                != ("api_key" in spec.features.methods)
                or (
                    spec.key_profile is not None
                    and not callable(spec.key_profile.encode)
                )
                or (spec.routes == "key") != bool(spec.login_redirect)
                or (
                    spec.login_redirect
                    and not re.fullmatch(
                        r"https://[a-z0-9.-]+/[a-zA-Z0-9_/-]+", spec.login_redirect
                    )
                )
                or spec.features.meter not in {"none", "windows", "go"}
                or (
                    spec.quota_group is not None
                    and (
                        not callable(spec.quota_group)
                        or not spec.features.subscription
                        or spec.features.meter != "windows"
                    )
                )
                or spec.program.paired != (spec.release.profile == "npm_pair")
                or spec.program.script
                != (spec.release.profile in ("wheel", "desktop_sdk"))
                or spec.release.profile not in _FORMATS
                or spec.release.format != _FORMATS[spec.release.profile]
                or (
                    spec.program.binary_name is not None
                    and not _ID.fullmatch(spec.program.binary_name)
                )
                or (
                    spec.program.development_helper is not None
                    and (
                        not spec.development
                        or not _ID.fullmatch(spec.program.development_helper.name)
                        or spec.program.development_helper.name == spec.program.entry
                    )
                )
                or not _ID.fullmatch(spec.release.catalog_id)
                or catalogs.setdefault(spec.release.catalog_id, spec.release.format)
                != spec.release.format
                or spec.features.connections not in {"single", "multiple"}
                or spec.features.group_by not in {"flat", "provider", "connection"}
                or spec.features.custom_endpoint != ("custom" in spec.features.methods)
                or (spec.features.edit_efforts and spec.routes != "provider")
            ):
                raise ValueError(f"Invalid or duplicate harness: {name}")
            # Components are declared in installation order.
            seen = set()
            for component in spec.components:
                if (
                    not _ID.fullmatch(component.id)
                    or component.id in seen
                    or len(set(component.dependencies)) != len(component.dependencies)
                    or not seen.issuperset(component.dependencies)
                ):
                    raise ValueError(f"Invalid component graph: {name}")
                seen.add(component.id)
            bundled = {c.id for c in spec.components if c.bundled}
            if spec.program.entry != (
                "cli" if spec.program.paired else name
            ) or bundled != ({"cli", "adapter"} if spec.program.paired else {name}):
                raise ValueError(f"Invalid package layout: {name}")
            targets = spec.program.targets
            if targets and (
                not spec.release.acceptance
                or not callable(spec.release.acceptance.assemble)
                or not bundled <= targets.keys()
                or len({v.filename for v in targets.values()}) != len(targets)
                or any(
                    not v.label.strip()
                    or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,95}", v.filename)
                    or not all(
                        map(
                            callable,
                            (v.locations, v.observe, v.latest, v.download, v.normalize),
                        )
                    )
                    for v in targets.values()
                )
            ):
                raise ValueError(f"Invalid acceptance components: {name}")
            by_id[name] = spec
        self._entries = MappingProxyType(by_id)

    @property
    def ids(self) -> tuple[str, ...]:
        return tuple(self._entries)

    def all(self) -> tuple[HarnessSpec, ...]:
        return tuple(self._entries.values())

    def get(self, name: str) -> HarnessSpec | None:
        return self._entries.get(name)

    def require(self, name: str) -> HarnessSpec:
        return self._entries[name]

    def matching(self, predicate) -> tuple[str, ...]:
        return tuple(s.id for s in self.all() if predicate(s))


BUILTINS = Registry((CODEX, OPENCODE, ANTIGRAVITY, DSH, WORKBUDDY_CODE_CN))
