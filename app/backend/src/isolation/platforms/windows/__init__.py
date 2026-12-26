"""Windows 11 x64 implementation. Activation requires the joint AC-47 release."""

from . import host, reader, supervisor
from .channel import listen
from .offline import compute, languages
from .session import Session


class Windows:
    @property
    def target(self):
        return host.target()

    reader = reader
    supervisor = supervisor
    machine = staticmethod(host.machine)
    installed = staticmethod(host.installed)
    trusted_file = staticmethod(host.trusted_file)
    sweep = staticmethod(host.sweep)
    load_identity = staticmethod(host.load_identity)
    group = staticmethod(host.group)
    groups_available = staticmethod(host.installed)
    operations = staticmethod(listen)
    compute = staticmethod(compute)
    languages = staticmethod(languages)

    @staticmethod
    def new_session(check, abort, limit):
        return Session(check, abort, limit)

    @staticmethod
    def limit_exit(status):
        return status in (0xC0000017, 0xC0000044, 0xC000012D)


PLATFORM = Windows()
