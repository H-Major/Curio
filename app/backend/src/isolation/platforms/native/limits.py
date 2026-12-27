"""Apply per-process resource limits before starting a parser or computation."""

import os
import resource
import signal
import subprocess
import sys


def cap(kind, value):
    current, maximum = resource.getrlimit(kind)
    limits = [n for n in (current, maximum) if n != resource.RLIM_INFINITY]
    bound = min([value, *limits])
    resource.setrlimit(kind, (bound, bound))


if __name__ == "__main__":
    # The supervisor stays in the child's process group. On an abrupt parent
    # exit, terminate this group even when the CLI has its own subprocesses.
    parent = int(sys.argv[1])
    if os.getppid() != parent:
        sys.exit(1)
    cap(resource.RLIMIT_CORE, 0)
    if sys.argv[2] == "bounded":
        cap(resource.RLIMIT_CPU, 90)
        cap(resource.RLIMIT_FSIZE, 256 * 1024**2)
        cap(resource.RLIMIT_NOFILE, 256)
        if sys.platform == "linux":
            cap(resource.RLIMIT_AS, 2 * 1024**3)
    proc = subprocess.Popen(sys.argv[3:])
    while os.getppid() == parent:
        try:
            status = proc.wait(timeout=0.5)
            sys.exit(status if status >= 0 else 128 - status)
        except subprocess.TimeoutExpired:
            continue
    os.killpg(os.getpgrp(), signal.SIGKILL)
