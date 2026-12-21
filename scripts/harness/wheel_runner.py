"""Run the wheel protocol suite offline, then test the real account sandbox."""

import sys
from pathlib import Path

from harness_versions import metadata as md

from . import BACKEND, ROOT
from .reports import WheelEvidence, check, revision


def sandbox(folder: Path, work: Path):
    # Keep every parent on the distribution filesystem for WSL path checks.
    # Expose no host home, git config, service sockets or application data.
    root = folder / "empty"
    root.mkdir(mode=0o700)
    for name in ("dev", "proc", "tmp"):
        (root / name).mkdir()
    args = [
        "bwrap",
        "--unshare-all",
        "--die-with-parent",
        "--new-session",
        "--ro-bind",
        str(root),
        "/",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
    ]
    interpreter = Path(sys.executable)
    runtime = interpreter.resolve().parents[1]
    # The approval unit tests resolve HEAD. Expose only that public identifier.
    git = root / ROOT.relative_to("/") / ".git"
    for sub in ("objects", "refs"):
        (git / sub).mkdir(parents=True)
    (git / "HEAD").write_text(revision() + "\n", encoding="ascii")

    def bind(path: Path, writable=False):
        target = root / path.relative_to("/")
        if path.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.touch()
        args.extend(["--bind" if writable else "--ro-bind", str(path), str(path)])

    for path in (
        Path("/usr/bin"),
        Path("/usr/lib"),
        Path("/lib"),
        Path("/lib64"),
        Path("/bin"),
        Path("/etc/passwd"),
        Path("/etc/group"),
        Path("/etc/ld.so.cache"),
        runtime,
        Path(sys.prefix),
        ROOT / "scripts/harness",
        BACKEND.parent / "frontend/package.json",
        BACKEND / "src",
        BACKEND / "tests",
        BACKEND / "migrations",
        BACKEND / "system_migrations",
        BACKEND / "alembic.ini",
        BACKEND / "pyproject.toml",
    ):
        if path.exists():
            bind(path)
    if interpreter.is_symlink():
        target = interpreter.readlink()
        if target.is_absolute() and target.parents[1] != runtime:
            link = root / target.parents[1].relative_to("/")
            link.parent.mkdir(parents=True, exist_ok=True)
            link.symlink_to(runtime)
    for file in folder.iterdir():
        if file.suffix in {".json", ".files", ".official", ".domestic"}:
            bind(file)
    bind(work, writable=True)
    return args


def accounts(folder, release, run_suite):
    # systemd-run must see the runner's own user bus. Only the trusted Python
    # harness sees it. The candidate always runs inside isolation.process.
    from isolation.process import installed, machine

    check(installed(), "audit: account sandbox unavailable")
    root = folder / "accounts"
    root.mkdir(mode=0o700)
    env = {
        "HOME": str(root),
        "TMPDIR": str(root),
        "PATH": "/usr/bin:/bin",
        "LANG": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "CURIOTREE_MU_REQUIRE_NATIVE": "1",
        "CURIOTREE_CANDIDATE": str(folder),
    }
    cases = run_suite(["check_wheel_accounts.py"], root / "accounts.xml", env, [])
    check(cases is not None, "audit: skipped account isolation check")
    evidence = WheelEvidence.model_validate(
        {
            "machine": machine(),
            "release": md.digest(release.model_dump()),
            "cases": sorted(cases),
        }
    )
    evidence.verify(release)
    return evidence
