"""The only execution capabilities available to the account runtime."""

from __future__ import annotations

import asyncio
import ssl
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from pathlib import Path, PurePath
from typing import TYPE_CHECKING, Protocol

from db import require

if TYPE_CHECKING:
    import httpx

FAILURE = "SANDBOX_CHECK_FAILED"
type Check = Callable[[], None]
type Receive = Callable[[asyncio.StreamReader, asyncio.StreamWriter], None]


@dataclass(frozen=True, slots=True)
class Layout:
    """Invocation layout. Tool descriptions use relative paths."""

    home: PurePath
    data: PurePath
    work: str
    binaries: PurePath
    packages: PurePath
    reader: tuple[str, str, str]
    operations: tuple[str, ...]
    inputs: str  # Read-only parser result, separate from the original attachments.
    attachments: PurePath
    outputs: PurePath
    install: str
    suffix: str = ""
    command_work: str | None = None  # tool-facing working directory
    service_port: int | None = None

    def binary(self, name: str) -> str:
        return str(self.binaries / (name + self.suffix))

    def private(self, name: str) -> str:
        return str(self.home / name)


@dataclass(frozen=True, slots=True)
class Target:
    system: str
    device_model: str
    paths: Layout
    # Platforms where children cannot create stdio pipes can service MCP
    # requests over the existing ACP link and the same authorized endpoints.
    acp_exchange: Callable[[Path, bytes], Awaitable[bytes]] | None = None


@dataclass(slots=True, repr=False)
class Image:
    """A reviewed launch declaration with bindings to native program files."""

    command: list[str]
    mounts: dict[str, Path] = field(default_factory=dict)
    env: dict[str, str] = field(default_factory=dict)
    files: dict[str, bytes] = field(default_factory=dict)
    outputs: tuple[str, ...] = ()
    volatile: tuple[str, ...] = ()
    reader: Path | None = None
    operations: Path | None = None
    work: Path | None = None
    cli: str = ""
    allowed_env: frozenset[str] = frozenset()
    ca_variable: str | None = None
    # Some embedded Node runtimes create their store by walking every
    # ancestor. Platforms may bind that walk to the private profile instead.
    node_store: str | None = None
    # Only bounded status commands may opt in to classified diagnostics.
    merge_stderr: bool = False

    def validate(self):
        require(
            not self.volatile
            or (not self.outputs and not self.reader and len(self.volatile) <= 3),
            FAILURE,
            503,
        )
        # Only the reviewed adapter can declare additional variable names.
        # Network trust is supplied separately, after this check.
        require(self.command and self.env.keys() <= self.allowed_env, FAILURE, 503)


@dataclass(frozen=True, slots=True, repr=False)
class Binding:
    """Expose a policy-owned stream to this invocation. None means private loopback."""

    hostname: str | None
    port: int
    receive: Receive


class Session(Protocol):
    """One process tree. A late spawn must still be reachable for cleanup."""

    child: asyncio.subprocess.Process | None

    async def start(
        self, plan: Image, bindings: list[Binding], group: object | None
    ) -> asyncio.subprocess.Process: ...
    async def read_files(self) -> dict[str, bytes]: ...
    async def manager(
        self,
        port: int,
        method: str,
        path: str,
        headers: dict[str, str],
        body: str | None,
    ) -> tuple[int, bytes]: ...
    async def collect(self) -> dict[str, bytes]: ...
    def kill(self) -> None: ...
    async def close(self) -> None: ...


class Reader(Protocol):
    """Parse one verified copy in a short-lived process."""

    def launcher(self) -> str | None: ...
    def probe(self, launcher: str | None) -> bool: ...
    def listen(
        self,
        receive: Callable[
            [asyncio.StreamReader, asyncio.StreamWriter], Awaitable[None]
        ],
    ) -> AbstractAsyncContextManager[Path]: ...
    async def spawn(
        self,
        launcher: str,
        worker: Path,
        tools_dir: Path | None,
        tessdata_dir: Path | None,
        blob_path: Path,
        ext: str,
    ) -> tuple[asyncio.subprocess.Process, str]: ...
    def kill(self, proc: asyncio.subprocess.Process) -> None: ...


@dataclass(frozen=True, slots=True)
class LocalReview:
    keys: Path
    transport: Callable[[], httpx.AsyncBaseTransport]


class Supervisor(Protocol):
    """Private, parent-bound workers for independent program acceptance."""

    def local_review(self) -> LocalReview | None: ...
    async def spawn(
        self,
        entry: Path,
        args: tuple[str, ...],
        cwd: Path,
        home: Path,
        *,
        extra: dict[str, str] | None = None,
        persistent: bool = False,
    ) -> asyncio.subprocess.Process: ...
    async def connect(
        self, address: str
    ) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]: ...
    async def serve(
        self,
        address: str,
        receive: Callable[
            [asyncio.StreamReader, asyncio.StreamWriter], Awaitable[None]
        ],
    ) -> None: ...
    def begin_exercise(self, folder: Path, parent: int) -> None: ...
    def exercise_clean(self) -> bool: ...
    async def cleanup_exercise(self, folder: Path) -> None: ...


class Platform(Protocol):
    """Implement once per OS. No plugin ID, account, HTTP route or upstream."""

    @property
    def target(self) -> Target: ...

    @property
    def reader(self) -> Reader: ...

    @property
    def supervisor(self) -> Supervisor: ...

    def machine(self) -> str | None: ...
    def installed(self) -> bool: ...
    def trusted_file(self, path: Path | str) -> bool: ...
    def sweep(self) -> None: ...
    def new_session(self, check: Check, abort: Check, limit: Check) -> Session: ...
    def load_identity(self, context: ssl.SSLContext, pem: bytes) -> None: ...

    def groups_available(self) -> bool: ...
    def group(self) -> AbstractAsyncContextManager[object | None]: ...
    def operations(
        self, receive: Receive
    ) -> AbstractAsyncContextManager[Path | None]: ...
    def languages(self) -> list[str]: ...
    def compute(
        self, language: str, inputs: bytes, group: object, check: Check
    ) -> AbstractAsyncContextManager[asyncio.subprocess.Process]: ...
    def limit_exit(self, status: int) -> bool: ...
