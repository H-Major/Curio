"""Bubblewrap helpers. No shell or host credentials are mounted for the Harness."""

import shutil
import subprocess
import tempfile
from pathlib import Path

from .models import Component


def executable() -> str | None:
    return shutil.which("bwrap", path="/usr/bin:/bin")


def base_args(program: str, cwd: str) -> list[str]:
    args = [
        program,
        "--unshare-all",
        "--share-net",
        "--die-with-parent",
        "--new-session",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
        "--dir",
        "/home/ct",
        "--dir",
        cwd,
        "--chdir",
        cwd,
    ]
    for path in (
        "/usr/lib",
        "/usr/lib64",
        "/lib",
        "/lib64",
        "/etc/ssl/certs",
        "/etc/resolv.conf",
        "/etc/hosts",
        "/etc/nsswitch.conf",
        "/etc/ca-certificates",
    ):
        if Path(path).exists():
            args.extend(["--ro-bind", path, path])
    return args


def probe() -> Component:
    program = executable()
    if not program:
        from .packages import unavailable

        reason = unavailable()
        return Component(
            name="Bubblewrap", status="missing", installable=not reason, reason=reason
        )
    # Exercise the same namespaces and mount restrictions used by the adapter.
    # The small shell is ONLY present in this synthetic test, never in ACP.
    with tempfile.TemporaryDirectory(prefix="ct-probe-") as temp:
        path = Path(temp)
        (path / "private").touch()
        public = path / "public"
        public.write_text("curiotree\n")
        args = base_args(program, "/work")
        args.extend(
            [
                "--ro-bind",
                "/bin/sh",
                "/bin/sh",
                "--ro-bind",
                str(public),
                "/fixture",
                "/bin/sh",
                "-c",
                (
                    'read -r value < /fixture && [ "$value" = curiotree ] && '
                    '[ ! -e "$1" ] && [ ! -w /fixture ] && [ "$PWD" = /work ] && '
                    '( [ ! -e "$1" ] && printf verified )'
                ),
                "probe",
                str(path / "private"),
            ]
        )
        result = subprocess.run(
            args,
            cwd=temp,
            env={"PATH": "/bin", "LANG": "C"},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=5,
            check=False,
        )
        if result.returncode == 0 and result.stdout == b"verified":
            return Component(name="Bubblewrap", status="ready")
        # The synthetic command never touches a real program or profile. A denial
        # here is a system restriction. A malformed response is inconclusive.
        denied = result.returncode != 0 and (
            result.stderr.startswith(b"bwrap:") or b"Permission denied" in result.stderr
        )
        return Component(
            name="Bubblewrap",
            status="restricted" if denied else "error",
            reason="SYSTEM_RESTRICTED" if denied else "PROBE_FAILED",
        )
