"""Bubblewrap sandbox for the attachment parser, separate from CLI sessions."""

import asyncio
import os
import sys
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

from sandbox.linux import executable

from .host import kill

__all__ = ["kill", "launcher", "listen", "probe", "spawn"]


def launcher():
    return executable()


def probe(launcher: str | None) -> bool:
    if not launcher or sys.platform != "linux":
        return False
    import subprocess

    try:
        res = subprocess.run(
            [
                launcher,
                "--unshare-all",
                "--ro-bind",
                "/",
                "/",
                "--",
                "/bin/echo",
                "curio-reader",
            ],
            capture_output=True,
            timeout=3,
            check=False,
        )
        return res.returncode == 0 and res.stdout.strip() == b"curio-reader"
    except (OSError, subprocess.SubprocessError):
        return False


@asynccontextmanager
async def listen(receive):
    with tempfile.TemporaryDirectory(prefix="curio-reader-") as root:
        os.chmod(root, 0o700)
        path = Path(root) / "broker.sock"
        server = await asyncio.start_unix_server(receive, path=str(path))
        async with server:
            os.chmod(path, 0o600)
            yield path


async def spawn(launcher, worker, tools_dir, tessdata_dir, blob_path, ext):
    safe_ext = "".join(ch for ch in ext.lower() if ch.isalnum()) or "bin"
    sandbox_input = f"/tmp/input_blob.{safe_ext}"
    cmd = [
        launcher,
        "--unshare-all",
        "--die-with-parent",
        "--new-session",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
    ]
    # Expose only read-only system dirs, python venv, worker script, tools, tessdata, and single blob
    for sys_dir in (
        "/usr",
        "/etc/fonts",
        "/etc/alternatives",
        "/etc/ld.so.cache",
    ):
        if Path(sys_dir).exists():
            cmd.extend(["--ro-bind", sys_dir, sys_dir])
    for sys_link in ("/lib", "/lib64", "/bin"):
        p = Path(sys_link)
        if p.is_symlink():
            cmd.extend(["--symlink", os.readlink(p), sys_link])
        elif p.exists():
            cmd.extend(["--ro-bind", sys_link, sys_link])

    py_roots: list[str] = [str(Path(sys.executable).parent.parent)]
    exe_path = Path(sys.executable)
    if exe_path.is_symlink():
        raw_target = Path(os.readlink(exe_path))
        if not raw_target.is_absolute():
            raw_target = exe_path.parent / raw_target
        # uv venvs often symlink to a minor-version symlink dir (e.g. cpython-3.12 -> cpython-3.12.16)
        target_root = raw_target.parent.parent
        if target_root.is_symlink():
            py_roots.append(str(target_root.parent))
        else:
            py_roots.append(str(target_root))
    py_roots.append(str(exe_path.resolve().parent.parent))
    for py_root in dict.fromkeys(py_roots):
        if Path(py_root).exists():
            cmd.extend(["--ro-bind", py_root, py_root])
    cmd.extend(["--ro-bind", str(worker), str(worker)])
    if tools_dir and tools_dir.is_dir():
        cmd.extend(["--ro-bind", str(tools_dir), str(tools_dir)])
    if tessdata_dir and tessdata_dir.is_dir():
        cmd.extend(["--ro-bind", str(tessdata_dir), str(tessdata_dir)])
    # Also bind local office library root if tools reference it
    office_dir = tools_dir.parent / "office" if tools_dir else None
    if office_dir and office_dir.is_dir():
        cmd.extend(["--ro-bind", str(office_dir), str(office_dir)])
    cmd.extend(["--ro-bind", str(blob_path), sandbox_input])
    cmd.extend(["--chdir", "/tmp", "--", sys.executable, "-I", str(worker)])
    safe_env = {
        "PATH": "/usr/bin:/bin",
        "LANG": os.environ.get("LANG", "C.UTF-8"),
        "PYTHONIOENCODING": "utf-8",
    }
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        env=safe_env,
        start_new_session=True,
    )
    return proc, sandbox_input
