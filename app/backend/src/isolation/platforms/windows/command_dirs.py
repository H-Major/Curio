"""Directory creation in a disposable Windows AppContainer Python command.

Recent CPython versions translate 0700 into a new explicit DACL. In a lowbox this
can fail even under the command's private, writable directory, and tempfile
then retries every candidate name. Inherit the existing per-run ACL there.
"""

import os
import sys


def _install():
    mkdir = os.mkdir
    makedirs = os.makedirs
    packages = os.path.normcase(os.path.realpath(os.environ["PIP_TARGET"]))
    roots = tuple(
        os.path.normcase(os.path.realpath(path)) + os.sep
        for path in (
            os.environ["TMPDIR"],
            os.environ["PIP_TARGET"],
            os.path.join(os.path.dirname(os.environ["PIP_TARGET"]), "work"),
        )
    )

    def command_mkdir(path, mode=0o777, *, dir_fd=None):
        if mode == 0o700 and dir_fd is None:
            name = os.path.normcase(os.path.realpath(os.fsdecode(path)))
            if name.startswith(roots):
                return mkdir(path)
        return mkdir(path, mode, dir_fd=dir_fd)

    def command_makedirs(name, mode=0o777, exist_ok=False):
        # pip ensures its existing target with makedirs(). The parent of
        # this pinned directory is intentionally not visible to the guest.
        if os.path.normcase(
            os.path.realpath(os.fsdecode(name))
        ) == packages and os.path.isdir(name):
            if exist_ok:
                return
            return mkdir(name, mode)
        return makedirs(name, mode, exist_ok=exist_ok)

    os.mkdir = command_mkdir
    os.makedirs = command_makedirs


if (
    __name__ == "sitecustomize"
    and sys.platform == "win32"
    and sys.flags.isolated
    and os.environ.get("PIP_TARGET")
    and os.environ.get("TMPDIR")
    and os.environ.get("CURIO_INPUTS")
):
    _install()
