"""Translate a reviewed execution plan to a private Bubblewrap namespace."""

import base64
import sys
from pathlib import Path

from db import Fault, require
from sandbox.linux import executable

from ..contract import FAILURE, Image
from .host import HERE, HOME, MCP, PYTHON, SYSTEMD, WORK, installed, target
from .resources import Slice, slots

LIBRARIES = (
    "libc.so.6",
    "libm.so.6",
    "libpthread.so.0",
    "libdl.so.2",
    "libutil.so.1",
    "libresolv.so.2",
    "libnss_files.so.2",
    "librt.so.1",
    "libz.so.1",
    "libgcc_s.so.1",
    "libstdc++.so.6",
    "libffi.so.7",
    "libffi.so.8",
    "libseccomp.so.2",
    "libuuid.so.1",
    "libssl.so.3",
    "libcrypto.so.3",
    "libbz2.so.1.0",
    "liblzma.so.5",
    "libexpat.so.1",
    "libcrypt.so.1",
    "libzstd.so.1",
)


def packet_data(plan: Image, services):
    env = {
        "PATH": "/bin",
        "HOME": HOME,
        "USER": "ct",
        "LOGNAME": "ct",
        "USERPROFILE": HOME,
        "XDG_CACHE_HOME": HOME + "/.cache",
        "XDG_CONFIG_HOME": HOME + "/.config",
        "XDG_DATA_HOME": HOME + "/.local/share",
        "XDG_STATE_HOME": HOME + "/.local/state",
        "XDG_RUNTIME_DIR": HOME + "/.runtime",
        "TMPDIR": "/tmp",
        "TMP": "/tmp",
        "TEMP": "/tmp",
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "NO_PROXY": "*",
        "no_proxy": "*",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1",
    }
    for path in (*plan.files.keys(), *plan.outputs, *plan.volatile):
        require(
            path.startswith(HOME + "/") and ".." not in Path(path).parts,
            FAILURE,
            503,
        )
    require(
        plan.command
        and plan.command[0].startswith(("/bin/", "/opt/"))
        and ".." not in Path(plan.command[0]).parts,
        FAILURE,
        503,
    )
    return {
        "command": plan.command,
        "services": services,
        "env": {**env, **plan.env},
        "files": {
            path: base64.b64encode(data).decode() for path, data in plan.files.items()
        },
        "outputs": plan.outputs,
        "volatile": plan.volatile,
    }


def command(
    plan: Image,
    files,
    unit: str,
    tls: bool,
    group: object | None,
    *,
    compute=None,
    workspace=None,
    web=None,
):
    tool = executable()
    if not tool or not installed():
        raise Fault(FAILURE, 503)
    if group is not None and not isinstance(group, Slice):
        raise Fault(FAILURE, 503)
    shared = group
    if compute:
        require(
            shared
            and not tls
            and not (
                files
                or plan.reader
                or plan.operations
                or plan.env
                or plan.files
                or plan.outputs
                or plan.volatile
            ),
            FAILURE,
            503,
        )
    # systemd-run --scope retains the caller's stdio and execs in place.
    args = [
        SYSTEMD,
        "--user",
        "--scope",
        "--quiet",
        "--unit=" + unit,
        *(["--slice=" + shared.name] if shared and shared.name else []),
        "-p",
        "MemoryMax=2048M",
        "-p",
        "MemorySwapMax=0",
        "-p",
        "TasksMax=192",
        "-p",
        "CPUQuota=200%",
        sys.executable,
        "-ISB",
        str(HERE / "scope.py"),
        unit,
        str(shared.cpu_slot if shared else next(slots)),
        shared.name if shared else "-",
        tool,
        "--unshare-all",
        "--unshare-user",
        "--unshare-pid",
        "--unshare-ipc",
        "--unshare-net",
        "--unshare-uts",
        "--die-with-parent",
        "--new-session",
        "--hostname",
        "curio",
        "--cap-drop",
        "ALL",
    ]
    if tls:
        # This is root only in the newly created UID namespace. The bootstrap
        # drops its sole capability before starting the executable.
        args.extend(["--uid", "0", "--gid", "0", "--cap-add", "CAP_NET_BIND_SERVICE"])
    args.extend(
        [
            "--proc",
            "/proc",
            "--dev",
            "/dev",
            "--tmpfs",
            "/tmp",
            "--dir",
            HOME,
            "--dir",
            HOME + "/.runtime",
            "--dir",
            WORK,
            "--chdir",
            WORK,
        ]
    )
    interpreter = Path(sys.executable).resolve(strict=True)
    library = interpreter.parent.parent / "lib"
    stdlib = "python" + sys.version.split(".")[0] + "." + sys.version.split(".")[1]
    stdpath = "/opt/runtime/lib/" + stdlib
    sources = {
        "/lib64/ld-linux-x86-64.so.2": Path("/lib64/ld-linux-x86-64.so.2"),
        PYTHON: interpreter,
        stdpath: library / stdlib,
        "/opt/inside.py": HERE / "inside.py",
        **files,
    }
    soname = "lib" + stdlib + ".so.1.0"
    if (library / soname).exists():
        sources["/opt/runtime/lib/" + soname] = library / soname
    for name in LIBRARIES:
        source = Path("/lib/x86_64-linux-gnu") / name
        if not source.exists():
            source = Path("/usr/lib/x86_64-linux-gnu") / name
        if source.is_file():
            sources["/lib/x86_64-linux-gnu/" + name] = source
    if plan.operations:
        require(
            plan.operations.is_socket() and not plan.operations.is_symlink(),
            FAILURE,
            503,
        )
        sources[target.paths.operations[-1]] = HERE.parent / "agent_mcp.py"
        sources["/run/operations"] = plan.operations
    if plan.reader:
        require(plan.reader.is_socket() and not plan.reader.is_symlink(), FAILURE, 503)
        sources[MCP[1]] = HERE.parents[2] / "reader_mcp.py"
        sources[MCP[2]] = plan.reader
    for dest, path in plan.mounts.items():
        require(
            dest.startswith(("/bin/", "/opt/"))
            and ".." not in Path(dest).parts
            and dest not in sources
            and not path.is_symlink(),
            FAILURE,
            503,
        )
        sources[dest] = path
    for dest, path in sources.items():
        args.extend(["--ro-bind", str(path.resolve(strict=True)), dest])
    if (library / stdlib / "site-packages").is_dir():
        args.extend(["--tmpfs", stdpath + "/site-packages"])
    if compute:
        language, fd = compute
        require(language in ("python", "shell"), FAILURE, 503)
        args.extend(["--ro-bind-data", str(fd), target.paths.inputs])
    if plan.work is not None:
        require(
            not compute
            and plan.operations
            and not plan.outputs
            and plan.work.is_dir()
            and not plan.work.is_symlink(),
            FAILURE,
            503,
        )
        args.extend(["--bind", str(plan.work), WORK])
    if workspace:
        require(compute and web and web.is_socket(), FAILURE, 503)
        for flag, guest, directory in (
            ("--bind", WORK, workspace.work),
            ("--bind", "/packages", workspace.packages),
            ("--ro-bind", str(target.paths.attachments), workspace.inputs),
        ):
            require(directory.is_dir() and not directory.is_symlink(), FAILURE, 503)
            args.extend([flag, str(directory), guest])
        args.extend(
            [
                "--symlink",
                WORK + "/outputs",
                str(target.paths.outputs),
                "--ro-bind",
                str(web),
                "/run/public-web",
                "--symlink",
                PYTHON,
                "/bin/python3",
                "--symlink",
                PYTHON,
                "/bin/python",
            ]
        )
        # Bind individual runtime libraries, never the application's site-packages.
        import certifi

        args.extend(["--ro-bind", certifi.where(), "/etc/ca.pem"])
        deps = Path(sys.prefix) / "lib" / stdlib / "site-packages"
        for name in (
            "docx",
            "pptx",
            "openpyxl",
            "et_xmlfile",
            "lxml",
            "PIL",
            "pillow.libs",
            "xlsxwriter",
            "typing_extensions.py",
        ):
            path = deps / name
            if path.exists() and not path.is_symlink():
                args.extend(["--ro-bind", str(path), "/opt/libs/" + name])
        for wheel in (library / stdlib / "ensurepip/_bundled").glob("pip-*.whl"):
            args.extend(["--ro-bind", str(wheel), "/opt/pip.whl"])
            break
        from .host import trusted_file

        for name in (
            "dash",
            "ls",
            "mkdir",
            "cp",
            "mv",
            "rm",
            "cat",
            "chmod",
            "pwd",
            "env",
            "head",
            "tail",
            "wc",
            "sort",
            "cut",
            "tr",
            "printf",
            "uniq",
            "touch",
            "date",
            "sleep",
        ):
            path = Path("/usr/bin") / name
            dest = "/bin/" + ("sh" if name == "dash" else name)
            if dest not in sources and path.is_file() and trusted_file(path):
                args.extend(["--ro-bind", str(path.resolve()), dest])
    args.extend(["--", PYTHON, "-ISB", "/opt/inside.py"])
    if compute:
        args.append(compute[0])
    return args
