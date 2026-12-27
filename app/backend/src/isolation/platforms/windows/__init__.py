"""Native Windows x64 execution for qualified programs."""

from ..native import NativePlatform
from . import channel, host, supervisor

PLATFORM = NativePlatform(host, supervisor, channel.listen)
