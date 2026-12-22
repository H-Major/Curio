"""Trusted host-side entry point. Run with -IS inside an already limited user scope."""

import os
import resource
import sys
from pathlib import Path


def enter():
    name = Path("/proc/self/cgroup").read_text().split("0::", 1)[1].strip()
    group = Path("/sys/fs/cgroup") / name.lstrip("/")
    if group.name != sys.argv[1] or not group.name.startswith("curio-"):
        raise ValueError
    parent = sys.argv[3]
    if parent != "-" and (
        not parent.startswith("curiorun")
        or not parent.endswith(".slice")
        or group.parent.name != parent
    ):
        raise ValueError
    for entry, ceiling in (
        ("pids.max", 192),
        ("memory.max", 2048 * 1024**2),
        ("memory.swap.max", 0),
    ):
        for current in (group, group.parent) if parent != "-" else (group,):
            if not 0 <= int((current / entry).read_text()) <= ceiling:
                raise ValueError
    # The cpu controller is not delegated by every user manager. Affinity
    # cannot be widened once the inner bootstrap has installed its filter.
    cpus = sorted(os.sched_getaffinity(0))
    first = (2 * int(sys.argv[2])) % len(cpus)
    os.sched_setaffinity(0, (cpus + cpus)[first : first + 2])
    for kind, maximum in (
        (resource.RLIMIT_CORE, 0),
        (resource.RLIMIT_NOFILE, 512),
        (resource.RLIMIT_FSIZE, 128 * 1024**2),
        (resource.RLIMIT_CPU, 180),
    ):
        resource.setrlimit(kind, (maximum, maximum))
    os.umask(0o077)
    os.execve(sys.argv[4], sys.argv[4:], {"LANG": "C.UTF-8", "PATH": "/bin"})


if __name__ == "__main__":
    try:
        enter()
    except (ValueError, IndexError, OSError):
        sys.exit(126)
