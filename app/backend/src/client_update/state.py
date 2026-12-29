"""Per-installation state, shared with the detached updater (stdlib only)."""

import json
import os
import sys
import tempfile
from pathlib import Path

ACTIVE = {"preparing", "installing", "starting", "rolling_back", "awaiting_reboot"}


def read(path, default=None):
    try:
        return json.loads(path.read_bytes())
    except FileNotFoundError:
        return default


def write(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as file:
        tmp = Path(file.name)
        try:
            file.write(json.dumps(data, ensure_ascii=False).encode())
            file.flush()
            os.fsync(file.fileno())
            file.close()
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)


def lock(path, *, shared=False, create=True):
    handle = path.open("a+b" if create else "rb")
    try:
        if sys.platform == "win32":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            mode = fcntl.LOCK_SH if shared else fcntl.LOCK_EX
            fcntl.flock(handle, mode | fcntl.LOCK_NB)
        return handle
    except OSError:
        handle.close()
        return None


def available(path, **options):
    handle = lock(path, **options)
    if not handle:
        return False
    handle.close()
    return True


def problem(code, message, **details):
    value = {"code": code, "message": message, "retryable": True}
    if details:
        value["details"] = details
    return value


def operation_view(record):
    return {
        key: record[key]
        for key in (
            "operation_id",
            "candidate_id",
            "from_version",
            "to_version",
            "status",
            "error",
        )
    }


def record_step(path, op, status, **fields):
    op.update(status=status, **fields)
    write(path, op)
