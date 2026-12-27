"""Native POSIX host and private worker transport."""

from ..native import NativePlatform
from . import host, ipc, supervisor

PLATFORM = NativePlatform(host, supervisor, ipc.operations)
