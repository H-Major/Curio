"""Account execution on Linux and WSL2. Only this package knows Bubblewrap."""

from . import reader as reader
from . import supervisor as supervisor
from .host import installed as installed
from .host import limit_exit as limit_exit
from .host import load_identity as load_identity
from .host import machine as machine
from .host import target as target
from .host import trusted_file as trusted_file
from .ipc import operations as operations
from .ipc import sweep as sweep
from .offline import compute as compute
from .offline import languages as languages
from .resources import group as group
from .resources import groups_available as groups_available
from .session import Session


def new_session(check, abort, limit):
    return Session(check, abort, limit)
