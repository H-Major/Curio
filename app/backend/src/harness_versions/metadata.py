"""Signed, data-only release metadata. Source URLs and commands stay in the client."""

import base64
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Annotated, Literal, Self

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from pydantic import Field, model_validator

from codex_programs.paths import ARCH
from contracts import Contract
from db import ROOT, Fault, require
from harness_plugins.registry import BUILTINS

# Frozen wire identities: removing a plugin must not invalidate an existing
# signed shared catalog. Only active registrations participate in dispatch.
_PROFILES = {spec.id: spec.release.profile for spec in BUILTINS.all()}
_PROFILES.update(
    codex="npm_pair", opencode="github_cli", antigravity="google_cli", dsh="wheel"
)
_FORMATS = {
    name: spec.release.format
    for spec in BUILTINS.all()
    for name in (spec.id, *(c.id for c in spec.components if c.bundled))
}
_FORMATS.update(codex=1, cli=1, adapter=1, opencode=1, antigravity=2, dsh=3)
_COMPONENTS = dict.fromkeys(
    (
        "cli",
        "adapter",
        "opencode",
        "antigravity",
        "dsh",
        *(c.id for spec in BUILTINS.all() for c in spec.components if c.bundled),
    )
)
Harness = Annotated[str, Field(pattern="^(" + "|".join(_PROFILES) + ")$")]
Component = Annotated[str, Field(pattern="^(" + "|".join(_COMPONENTS) + ")$")]
Version = Annotated[
    str,
    Field(pattern=r"^(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})$"),
]
Platform = Annotated[
    str, Field(pattern=r"^((darwin|windows)-(x64|arm64)|linux-(x64|arm64)(-musl)?)$")
]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Signature = Annotated[str, Field(pattern=r"^[0-9a-f]{128}$")]
Number = Annotated[int, Field(gt=0, le=2**53 - 1)]
Size = Annotated[int, Field(gt=0, le=512 * 1024**2)]
EMBEDDED = Path(__file__).with_name("catalog.json")
ANTIGRAVITY = EMBEDDED.with_name("antigravity.json")
PUBLIC = Path(__file__).with_name("root.pub")
MAX_SIZE = 1024**2
CATALOG_URL = "https://raw.githubusercontent.com/H-Major/Curio/main/app/backend/src/harness_versions/catalog.json"
ANTIGRAVITY_URL = CATALOG_URL.removesuffix("catalog.json") + "antigravity.json"
# Frozen Ed25519 signature domain prefixes for already-signed release catalogs.
KEY_DOMAIN = b"curiotree.harness.signer.v1\x00"
LIST_DOMAIN = b"curiotree.harness.catalog.v1\x00"


def system() -> str:
    name = "windows" if sys.platform == "win32" else sys.platform
    suffix = (
        "-musl" if name == "linux" and any(Path("/lib").glob("ld-musl-*.so.1")) else ""
    )
    return f"{name}-{ARCH}{suffix}"


def application() -> str:
    # Same source as Vite's application version, not the backend package version.
    value = json.loads((ROOT.parent / "frontend/package.json").read_bytes())["version"]
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", value):
        raise ValueError("version")
    return value


def semver(value: str) -> tuple[int, ...]:
    return tuple(map(int, value.split(".")))


def program_version(value: str):
    from packaging.version import Version as Parsed

    return Parsed(value)


def canonical(data) -> bytes:
    return json.dumps(
        data, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode()


def digest(data) -> str:
    return hashlib.sha256(canonical(data)).hexdigest()


def strict_json(raw: bytes):
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError("duplicate field")
        return obj

    if len(raw) > MAX_SIZE:
        raise ValueError("oversized metadata")
    return json.loads(raw.decode(), object_pairs_hook=unique)


DshVersion = Annotated[
    str, Field(pattern=r"^0\.\d{1,6}\.\d{1,6}-(rc|beta|alpha)\.\d{1,6}$")
]


WHEEL_TAGS = {
    "linux-x64": "manylinux_2_28_x86_64",
    "linux-arm64": "manylinux_2_28_aarch64",
    "darwin-x64": "macosx_14_0_x86_64",
    "darwin-arm64": "macosx_14_0_arm64",
    "windows-x64": "win_amd64",
}


def wheel_runtime(platform: str) -> str:
    # The PyPI wheel uses win-x64, independently of npm's win32-x64.
    target = platform.replace("windows-", "win-")
    return f"deepseek-harness-sdk-runtime-{target}" + (
        ".exe" if platform.startswith("windows-") else ""
    )


class Wheel(Contract):
    version: str = Field(pattern=r"^\d{1,6}\.\d{1,6}\.\d{1,6}((rc|a|b)\d{1,6})?$")
    location: str = Field(pattern=r"^[a-f0-9]{2}/[a-f0-9]{2}/[a-f0-9]{60}$")
    tag: Literal[
        "manylinux_2_28_x86_64",
        "manylinux_2_28_aarch64",
        "win_amd64",
        "macosx_14_0_arm64",
        "macosx_14_0_x86_64",
    ]
    bridge: Literal[1]
    helpers: dict[str, Digest]

    @model_validator(mode="after")
    def safe_helpers(self):
        if not self.helpers or any(
            not re.fullmatch(
                r"deepseek-harness-sdk-runtime-(?:linux|darwin|win)-(?:x64|arm64)-(?:rg|sandbox|sandbox-helper)(?:\.exe)?",
                k,
            )
            for k in self.helpers
        ):
            raise ValueError("invalid dsh helper")
        return self

    @property
    def filename(self):
        return f"deepseek_harness_runtime_bin-{self.version}-py3-none-{self.tag}.whl"


class Package(Contract):
    version: Version | DshVersion
    wheel: Wheel | None = Field(default=None, exclude_if=lambda v: v is None)
    size: Size
    origin: Literal["npm", "github", "google", "pypi"]
    # Omit this field completely for v1 signatures, including cached receipts.
    build: str | None = Field(
        default=None, pattern=r"^[1-9][0-9]{8,19}$", exclude_if=lambda v: v is None
    )
    checksum: str
    entry: Digest
    mirror: bool

    @model_validator(mode="after")
    def valid(self) -> Self:
        if (self.origin == "pypi") != bool(self.wheel) or (
            "-" in self.version and not self.wheel
        ):
            raise ValueError("invalid package type")
        if (self.origin == "google") != bool(self.build):
            raise ValueError("invalid build")
        if self.origin == "npm":
            if len(base64.b64decode(self.checksum, validate=True)) != 64:
                raise ValueError("expected npm integrity")
        elif (self.mirror and not self.wheel) or not re.fullmatch(
            "[a-f0-9]{128}" if self.origin == "google" else "[a-f0-9]{64}",
            self.checksum,
        ):
            raise ValueError("expected release digest")
        return self

    @property
    def key(self) -> str:
        return (
            base64.b64decode(self.checksum).hex()
            if self.origin == "npm"
            else self.checksum
        )


class Release(Contract):
    platform: Platform
    harness: Harness
    app_from: Version
    app_until: Version
    data_format: Number
    capability: Literal[
        "codex-acp-v1", "opencode-tools-v1", "antigravity-acp-v1", "dsh-acp-v1"
    ]
    program: Package
    adapter: Package | None
    # A second archive may use a different format, never a different executable.
    alternate: Package | None = None

    @model_validator(mode="after")
    def valid(self) -> Self:
        if semver(self.app_from) >= semver(self.app_until):
            raise ValueError("empty app range")
        if _PROFILES[self.harness] == "npm_pair":
            if (
                self.adapter is None
                or self.adapter.origin != "npm"
                or self.program.origin != "npm"
                or self.alternate
                or self.capability != "codex-acp-v1"
            ):
                raise ValueError("incomplete pair")
        elif _PROFILES[self.harness] == "wheel":
            w = self.program.wheel
            if (
                self.adapter
                or self.alternate
                or not w
                or w.tag != WHEEL_TAGS.get(self.platform)
                or any(
                    not k.startswith(
                        wheel_runtime(self.platform).removesuffix(".exe") + "-"
                    )
                    or k.endswith(".exe") != self.platform.startswith("windows-")
                    for k in w.helpers
                )
                or self.capability != "dsh-acp-v1"
                or not w.helpers
            ):
                raise ValueError("unsupported dsh")
        elif _PROFILES[self.harness] == "google_cli":
            if (
                self.adapter
                or self.alternate
                or not (
                    self.program.origin == "google"
                    or (
                        self.program.origin == "github" and self.platform == "linux-x64"
                    )
                )
                or self.capability != "antigravity-acp-v1"
                or not (1, 5, 30) <= semver(self.program.version) < (2, 0, 0)
            ):
                raise ValueError("unsupported Antigravity")
        else:
            if (
                self.adapter
                or self.program.origin in ("google", "pypi")
                or (self.alternate and self.alternate.origin in ("google", "pypi"))
                or self.capability != "opencode-tools-v1"
                or not (2, 5, 1) <= semver(self.program.version) < (3, 0, 0)
            ):
                raise ValueError("unsupported OpenCode")
            if self.alternate and (
                self.alternate.origin == self.program.origin
                or self.alternate.version != self.program.version
                or self.alternate.entry != self.program.entry
            ):
                raise ValueError("different programs")
        return self

    def supports(self, version: str) -> bool:
        return semver(self.app_from) <= semver(version) < semver(self.app_until)

    def components(self) -> dict[Component, Package]:
        if self.adapter:
            return {"cli": self.program, "adapter": self.adapter}
        return {self.harness: self.program}


class Revocation(Contract):
    component: Component
    version: Version | DshVersion
    reason: str = Field(min_length=1, max_length=200, pattern=r"^[^\x00-\x1f\x7f]+$")


class Manifest(Contract):
    format: Literal[1, 2, 3]
    revision: Number
    issued: Number
    expires: Number
    releases: list[Release] = Field(max_length=256)
    revoked: list[Revocation] = Field(max_length=1024)

    @model_validator(mode="after")
    def valid(self) -> Self:
        if self.expires <= self.issued:
            raise ValueError("expiration")
        for item in [
            *(r.harness for r in self.releases),
            *(r.component for r in self.revoked),
        ]:
            if _FORMATS[item] != self.format:
                raise ValueError("mixed catalogs")
        if self.format != 3 and any("-" in r.version for r in self.revoked):
            raise ValueError("invalid revocation")
        entries = {}
        for release in self.releases:
            for component, package in release.components().items():
                key = (
                    component,
                    release.platform if component != "adapter" else "*",
                    package.version,
                )
                if entries.setdefault(key, package.entry) != package.entry:
                    raise ValueError("ambiguous executable")
        if len(self.denied()) != len(self.revoked):
            raise ValueError("duplicate revocation")
        return self

    def denied(self) -> dict[tuple[Component, str], str]:
        return {(r.component, r.version): r.reason for r in self.revoked}


class Signer(Contract):
    generation: Number
    public: Digest
    expires: Number


class Envelope(Contract):
    signer: Signer
    authorization: Signature
    signed: Manifest
    signature: Signature

    def verify(self, root: bytes):
        Ed25519PublicKey.from_public_bytes(root).verify(
            bytes.fromhex(self.authorization),
            KEY_DOMAIN + canonical(self.signer.model_dump()),
        )
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(self.signer.public)).verify(
            bytes.fromhex(self.signature),
            LIST_DOMAIN + canonical(self.signed.model_dump()),
        )
        if self.signed.expires > self.signer.expires:
            raise ValueError("certificate expires first")

    def current(self, now: int):
        return self.signed.issued <= now < self.signed.expires

    def successor(self, old: "Envelope"):
        require(
            self.signed.format == old.signed.format
            and self.signer.generation >= old.signer.generation
            and (
                self.signer.generation != old.signer.generation
                or self.signer.public == old.signer.public
            )
            and self.signed.revision >= old.signed.revision
            and (
                self.signed.revision != old.signed.revision or self.signed == old.signed
            )
            and old.signed.denied().keys() <= self.signed.denied().keys(),
            "VERSION_STALE",
            503,
        )


def verify(raw: bytes, root: bytes, *, antigravity=False, dsh=False) -> Envelope:
    try:
        parsed = strict_json(raw)
        envelope = Envelope.model_validate(parsed)
        if envelope.signed.format != (3 if dsh else 2 if antigravity else 1):
            raise ValueError("unexpected catalog")
        # Reject coercions, omitted fields or alternate encodings of typed values.
        if canonical(envelope.model_dump()) != canonical(parsed):
            raise ValueError
        envelope.verify(root)
        return envelope
    except (ValueError, InvalidSignature, RecursionError, TypeError):
        raise Fault("VERSION_INVALID", 503) from None
