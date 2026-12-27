"""Windows is available to native verification ahead of AC-47 release."""

from ..native import NativePlatform
from . import channel, host, supervisor

PLATFORM = NativePlatform(host, supervisor, channel.listen)
