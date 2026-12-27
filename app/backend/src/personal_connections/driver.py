"""Only this boundary may hand an authorized operation to a registered driver.

Existing credentials are passed separately. Do not retain them in a driver's
result unless a refresh produced a new grant for the same external identity.
"""

from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass, field
from typing import Any

from personal_credentials import Connection, Harness, Model, Profile

from .incremental import Discovery
from .timing import Timing


@dataclass(frozen=True, slots=True, repr=False)
class Operation:
    owner: str
    harness_id: Harness
    program: Any
    profile: Profile
    connection: Connection | None
    remote: bool
    authorize: Callable[[], None]
    denied_hosts: Callable[[], frozenset[str]] = frozenset
    timing: Timing | None = None
    prefer_browser: bool = False
    discovery: Discovery = field(default_factory=Discovery, compare=False)

    def bootstrap(self):
        return self.timing.local("bootstrap") if self.timing else nullcontext()


@dataclass(frozen=True, slots=True)
class Result:
    identity: str | None = field(default=None, repr=False)
    secret: Any = field(default=None, repr=False)
    models: list[Model] | None = field(default=None, repr=False)
    masked_identity: str | None = field(default=None, repr=False)
    balance: dict | None = field(default=None, repr=False)


@dataclass(frozen=True, slots=True)
class Verification:
    text: bool
    read: bool
    search: bool
    read_search: bool
