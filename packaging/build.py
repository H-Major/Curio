# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = []
# ///
"""Build relocatable Curio release packages using only Python's standard library."""

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import zipfile
from datetime import UTC, datetime
from pathlib import Path

from macos.verify import verify_dmg
from package_formats import FORMATS, REQUIRED, make_package
from runtime_assets import (
    BuildError,
    build_environment,
    cached_download,
    extract_python,
    install_node,
    linked,
    load_manifest,
    node_download,
    regular,
)
from signing import APPLE_KEYS, WINDOWS_KEYS, AppleSigning, WindowsSigning, configuration
from smoke import run_smoke

PACKAGING = Path(__file__).resolve().parent
REPO = PACKAGING.parent
BACKEND = REPO / "app/backend"
FRONTEND = REPO / "app/frontend"
DESKTOP = REPO / "app/desktop"
VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")
INDEXES = ("https://pypi.org/simple", "https://mirrors.aliyun.com/pypi/simple/")
PYTHON_MINIMUM = (
    "import platform,sqlite3,sys; "
    "assert platform.python_version()==sys.argv[1], platform.python_version(); "
    "assert sqlite3.sqlite_version_info >= (3,51,3), sqlite3.sqlite_version"
)


def host_target(system, machine):
    arch = {"amd64": "x64", "x86_64": "x64", "arm64": "arm64", "aarch64": "arm64"}
    os_name = {"win32": "windows", "linux": "linux", "darwin": "macos"}
    return f"{os_name.get(system)}-{arch.get(machine.lower())}"


def arguments(argv=None):
    parser = argparse.ArgumentParser(description="构建 Curio 原生安装包", allow_abbrev=False)
    parser.add_argument("--target", choices=("current", *FORMATS), default="current")
    parser.add_argument("--formats", default="all")
    parser.add_argument("--frontend-dist", type=Path)
    parser.add_argument("--cache-dir", type=Path, default=REPO / ".local/packaging-cache")
    parser.add_argument("--cn", action="store_true")
    parser.add_argument("--skip-smoke", action="store_true")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--github-output", type=Path)
    args = parser.parse_args(argv)
    host = host_target(sys.platform, platform.machine())
    if host not in FORMATS or args.target not in ("current", host):
        parser.error("目标与本机系统或架构不匹配；请在目标机器上运行组包。")
    args.target = host
    requested = FORMATS[host] if args.formats == "all" else tuple(args.formats.split(","))
    if set(requested) - set(FORMATS[host]) or len(set(requested)) != len(requested):
        parser.error(f"{host} 支持的格式为：{', '.join(FORMATS[host])}。")
    args.formats = requested
    if args.skip_smoke and any(os.getenv(key, "").lower() not in ("", "0", "false")
                               for key in ("CI", "GITHUB_ACTIONS")):
        parser.error("CI 不允许跳过冒烟验证。")
    args.cn = args.cn or os.getenv("CURIO_CN_MIRROR") == "1"
    args.cache_dir = args.cache_dir.resolve()
    args.out = (args.out or REPO / "dist/packaging" / host).resolve()
    return args


def preflight(args):
    version = json.loads((FRONTEND / "package.json").read_bytes())["version"]
    if not VERSION.fullmatch(version):
        raise BuildError("前端版本须为三段数字。")
    names = {"go", "uv"}
    if args.frontend_dist is None:
        names.add("pnpm")
    for fmt in args.formats:
        names.update(REQUIRED.get(fmt, ()))
    tools = {}
    for name in sorted(names):
        path = shutil.which(name)
        if not path and name == "iscc":
            default = Path(os.getenv("ProgramFiles(x86)", "C:/Program Files (x86)"))
            candidate = default / "Inno Setup 6/ISCC.exe"
            path = str(candidate) if candidate.is_file() else None
        if not path:
            raise BuildError(f"缺少组包工具：{name}")
        tools[name] = path
    result = subprocess.check_output([tools["go"], "version"], text=True, timeout=60)
    match = re.search(r"\bgo([0-9]+)\.([0-9]+)", result)
    if match is None or tuple(map(int, match.groups())) < (1, 26):
        raise BuildError("组包需要 Go 1.26 或更高版本。")
    if not args.target.startswith("linux-"):
        help_text = subprocess.check_output([tools["uv"], "pip", "install", "--help"], timeout=30)
        if b"--require-build-hashes" not in help_text:
            raise BuildError("请升级 uv：桌面依赖的源码包构建需要 --require-build-hashes。")
    return version, tools


def prepare_frontend(source, version, stage, work, tools, env):
    from frontend_build import RECEIPT, load_build

    if source is None:
        source = work / "built-frontend"
        subprocess.run([tools["pnpm"], "build", "--outDir", str(source), "--emptyOutDir"],
                       cwd=FRONTEND, env=env | {"VITE_USE_MOCK": "false"}, check=True)
    receipt, assets = load_build(source.absolute(), version)
    out = stage / "app/frontend/dist"
    out.mkdir(parents=True)
    (out / RECEIPT).write_bytes(receipt)
    for name, data in assets.items():
        path = out / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(data)


def prepare_remote(args, stage, env, tools):
    remote = REPO / "app/remote"
    sys.path.insert(0, str(remote))
    try:
        from build_remote import check_projection, compile_go, stage_mount
    finally:
        sys.path.pop(0)
    check_projection(executable(stage, args.target))
    if args.frontend_dist is None:
        subprocess.run([tools["pnpm"], "build:mount"], cwd=FRONTEND,
                       env=env | {"VITE_USE_MOCK": "false"}, check=True)
        source = FRONTEND / "portal-mount"
    else:
        source = args.frontend_dist.absolute().parent / "portal-mount"
    stage_mount(source, stage / "app/frontend/portal-mount")
    name = "curio-link.exe" if args.target.startswith("windows-") else "curio-link"
    binary = stage / "runtime/remote" / name
    compile_go(remote, "curio-link", binary, tools["go"], env)
    regular(binary)
    return binary


def executable(stage, target):
    return stage / ("python/python.exe" if target.startswith("windows-") else "python/bin/python3")


def materialize_python(stage, target):
    python = executable(stage, target)
    if any(linked(path) for path in (python.parent, stage / "python")):
        raise BuildError("Python 运行时入口的父目录不能是链接。")
    if not target.startswith("windows-"):
        versioned = python.with_name("python3.12")
        regular(versioned)
        python.unlink(missing_ok=True)
        shutil.copyfile(versioned, python)
        python.chmod(0o755)
    regular(python)
    return python


def desktop_build_only(lockfile):
    packages = tomllib.loads(lockfile.read_text(encoding="utf-8"))["package"]
    dependencies = {}
    for package in packages:
        dependencies.setdefault(package["name"], set()).update(
            dependency["name"] for dependency in package.get("dependencies", [])
        )

    def closure(names):
        found, todo = set(), list(names)
        while todo:
            name = todo.pop()
            if name not in found:
                found.add(name)
                todo.extend(dependencies.get(name, ()))
        return found

    roots = dependencies["curio-desktop"]
    return sorted(closure({"pyinstaller"}) - closure(roots - {"pyinstaller"}))


def desktop_build_constraints(lockfile, work):
    # proxy-tools currently only ships a sdist. Use the desktop lock's
    # setuptools wheel in uv's isolated build, never as a runtime dependency.
    packages = tomllib.loads(lockfile.read_text(encoding="utf-8"))["package"]
    matches = [package for package in packages if package["name"] == "setuptools"]
    if len(matches) != 1 or not matches[0].get("wheels"):
        raise BuildError("桌面锁文件缺少构建 proxy-tools 所需的 setuptools wheel。")
    setuptools = matches[0]
    hashes = " ".join(f"--hash={wheel['hash']}" for wheel in setuptools["wheels"])
    path = work / "desktop-build-constraints.txt"
    path.write_text(f"setuptools=={setuptools['version']} {hashes}\n", encoding="utf-8")
    return path


def install_wheels(uv, python, project, work, env, mirror, target=None, *, prune_desktop=False):
    path = work / (project.name + "-requirements.txt")
    export = [uv, "export", "--frozen", "--no-emit-project", "--no-default-groups",
              "--no-header", "--no-annotate"]
    if prune_desktop:
        for name in desktop_build_only(project / "uv.lock"):
            export.extend(("--no-emit-package", name))
    with path.open("wb") as output:
        subprocess.run(export, cwd=project, env=env, stdout=output, check=True)
    command = [uv, "pip", "install", "--no-config", "--python", str(python),
               "--require-hashes", "--no-deps", "--link-mode", "copy", "-r", str(path)]
    if target is None:
        command.append("--no-build")
    else:
        constraints = desktop_build_constraints(project / "uv.lock", work)
        command.extend(("--target", str(target), "--require-build-hashes",
                        "--build-constraints", str(constraints)))
    for index in (reversed(INDEXES) if mirror else INDEXES[:1]):
        result = subprocess.run([*command, "--default-index", index], cwd=work, env=env, check=False)
        if result.returncode == 0:
            return
        if index != INDEXES[0]:
            print("镜像未能安装完整的锁定依赖，改用 PyPI。", flush=True)
    raise BuildError(f"{project.name} 锁定依赖安装失败。")


def copy_pywin32(python_root):
    source = python_root / "Lib/site-packages/pywin32_system32"
    for prefix in ("pywintypes3", "pythoncom3"):
        matches = list(source.glob(prefix + "*.dll"))
        if len(matches) != 1:
            raise BuildError(f"预期找到一个 {prefix}*.dll。")
        regular(matches[0])
        shutil.copy2(matches[0], python_root / matches[0].name)


def remove_tree(path):
    if linked(path) or path.is_file():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path)


def trim_runtime(stage, windows):
    python = stage / "python"
    stdlib = python / ("Lib" if windows else "lib/python3.12")
    for name in ("test", "idlelib", "tkinter", "turtledemo", "ensurepip", "lib2to3", "venv"):
        remove_tree(stdlib / name)
    paths = ("include", "libs", "tcl", "Scripts") if windows else (
        "include", "lib/pkgconfig", "share/man",
    )
    for name in paths:
        remove_tree(python / name)
    if not windows:
        for static_library in (python / "lib").glob("libpython*.a"):
            static_library.unlink()
        # uv generates entry-point wrappers with an absolute build interpreter.
        for script in (python / "bin").iterdir():
            if re.fullmatch(r"python(?:3(?:\.12)?)?", script.name) is None:
                remove_tree(script)
    for site in (stdlib / "site-packages", stage / "desktop-site"):
        for name in ("aiosqlite/tests", "certifi/tests", "greenlet/tests",
                     "pip/_vendor/certifi/tests", "numpy/tests", "numpy/_core/tests",
                     "numpy/_pyinstaller/tests", "numpy/testing/tests", "numpy/f2py/tests",
                     "numpy/lib/tests", "numpy/linalg/tests", "numpy/random/tests",
                     "numpy/fft/tests", "numpy/ma/tests", "numpy/matrixlib/tests",
                     "numpy/polynomial/tests", "numpy/typing/tests", "PIL/tests", "sqlalchemy/testing"):
            remove_tree(site / name)
    for folder in (python, stage / "desktop-site"):
        for path in list(folder.rglob("__pycache__")):
            remove_tree(path)
        for pattern in ("*.pyc", "*.pyo"):
            for path in folder.rglob(pattern):
                path.unlink()
    if (python / "pyvenv.cfg").exists():
        raise BuildError("便携 Python 不得包含 pyvenv.cfg。")


def copy_application(stage, python, target, env):
    for part in ("src", "migrations", "system_migrations"):
        shutil.copytree(BACKEND / part, stage / "app/backend" / part,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "tests"))
    if not target.startswith("linux-"):
        desktop = stage / "app/desktop"
        shutil.copytree(DESKTOP / "src", desktop / "src",
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "tests"))
        shutil.copytree(DESKTOP / "assets/fonts", desktop / "assets/fonts")
        shutil.copy2(DESKTOP / "start.py", desktop / "start.py")
    assets = stage / "assets"
    script = (
        "import importlib.util, sys; from pathlib import Path; "
        "spec = importlib.util.spec_from_file_location('curio_install', sys.argv[1]); "
        "mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); "
        "mod.write_desktop_icons(Path(sys.argv[2]), Path(sys.argv[3]), macos=sys.platform == 'darwin')"
    )
    subprocess.run(
        [python, "-I", "-B", "-c", script, DESKTOP / "install.py", FRONTEND / "public/icon-512.png", assets],
        env=env,
        check=True,
    )
    licenses = stage / "licenses"
    shutil.copytree(REPO / "license", licenses / "license")
    for name in ("LICENSE.txt", "NOTICE", "THIRD_PARTY_NOTICES.md"):
        shutil.copy2(REPO / name, licenses / name)


def write_metadata(root, meta, fmt):
    path = root / "curio-package.json"
    path.write_text(json.dumps(meta | {"format": fmt}, indent=2) + "\n", encoding="utf-8")
    regular(path)


def compile_launcher(stage, target, go, env):
    windows = target.startswith("windows-")
    system, architecture = {
        "windows-x64": ("windows", "amd64"),
        "windows-arm64": ("windows", "arm64"),
        "linux-x64": ("linux", "amd64"),
        "linux-arm64": ("linux", "arm64"),
        "macos-arm64": ("darwin", "arm64"),
    }[target]
    flags = "-s -w -H=windowsgui" if windows else "-s -w"
    programs = {"Curio.exe" if windows else "Curio": "."}
    if system == "darwin":
        programs["CurioDock"] = "./dock"
    for name, package in programs.items():
        subprocess.run([go, "build", "-mod=readonly", "-trimpath", "-ldflags", flags,
                        "-o", stage / name, package], cwd=PACKAGING / "launcher",
                       env=env | {"CGO_ENABLED": "0", "GOOS": system, "GOARCH": architecture},
                       check=True)


def publish(out, product_dir, produced):
    backup = out / ".curio-publish"
    try:
        backup.mkdir()
    except FileExistsError as exc:
        raise BuildError(f"另一次发布正在更新此目录，或有待恢复的发布备份：{backup}") from exc

    saved, new = [], []
    try:
        for source in produced:
            current = out / source.name
            try:
                regular(current)
            except FileNotFoundError:
                continue
            current.replace(backup / source.name)
            saved.append(source.name)
        for source in produced:
            source.replace(out / source.name)
            new.append(source.name)
    except BaseException:
        # Keep the backup directory if recovery itself fails.
        for name in reversed(new):
            (out / name).replace(product_dir / name)
        for name in reversed(saved):
            (backup / name).replace(out / name)
        backup.rmdir()
        raise
    else:
        shutil.rmtree(backup)


def build(args, version, tools):
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(BACKEND / "src"))
    target, env = args.target, build_environment()
    windows = target.startswith("windows-")
    win_config = configuration(os.environ, WINDOWS_KEYS) if windows else None
    apple_config = configuration(os.environ, APPLE_KEYS) if target == "macos-arm64" else None
    windows_signing = WindowsSigning(win_config, os.environ, env) if win_config else None
    apple_signing = AppleSigning(apple_config, env) if apple_config else None
    py_version, py_source, webview_source = load_manifest(PACKAGING / "runtimes.json", target, args.cn)
    node_source, member, node_hash = node_download(BACKEND / "src", target, args.cn)
    with tempfile.TemporaryDirectory(prefix="curio-build-") as tmp:
        work = Path(tmp).resolve()
        stage = work / "stage"
        print("校验生产前端产物。", flush=True)
        prepare_frontend(args.frontend_dist, version, stage, work, tools, env)
        print(f"组装 Python {py_version} 与锁定依赖。", flush=True)
        extract_python(cached_download(py_source, args.cache_dir), stage)
        python = materialize_python(stage, target)
        subprocess.run([python, "-I", "-B", "-c", PYTHON_MINIMUM, py_version], env=env, check=True)
        install_wheels(tools["uv"], python, BACKEND, work, env, args.cn)
        if windows:
            copy_pywin32(stage / "python")
        if not target.startswith("linux-"):
            install_wheels(tools["uv"], python, DESKTOP, work, env, args.cn, stage / "desktop-site",
                           prune_desktop=target == "macos-arm64")
        print("校验内置 Node，编译启动壳并整理应用文件。", flush=True)
        node = stage / "runtime/node" / ("node.exe" if windows else "node")
        install_node(cached_download(node_source, args.cache_dir), member, node_hash, node)
        compile_launcher(stage, target, tools["go"], env)
        remote_binary = prepare_remote(args, stage, env, tools)
        copy_application(stage, python, target, env)
        if windows:
            subprocess.run([python, "-I", "-B", PACKAGING / "windows/embed_icon.py",
                            stage / "Curio.exe", stage / "assets/curio.ico"], env=env, check=True)
            if windows_signing:
                windows_signing.sign(stage / "Curio.exe")
                windows_signing.sign(remote_binary)
        trim_runtime(stage, windows)
        for path in (python, node, stage / "app/backend/src/main.py"):
            regular(path)
        meta = {
            "schema_version": 1,
            "version": version,
            "target": target,
            "built_at": datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
            "python_version": py_version,
            "node_sha256": node_hash,
        }
        write_metadata(stage, meta, args.formats[0])
        if args.skip_smoke:
            print("本地调试：跳过六项冒烟门禁。", flush=True)
        else:
            run_smoke(stage, meta, REPO, env)
        webview = cached_download(webview_source, args.cache_dir) if "inno" in args.formats else None
        args.out.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".curio-output-", dir=args.out) as output:
            product_dir = Path(output)
            produced = []
            for fmt in args.formats:
                print(f"封装 {fmt}。", flush=True)
                write_metadata(stage, meta, fmt)
                if os.getenv("CURIO_RELEASE_PACKAGE") == "1" and os.getenv("GITHUB_ACTIONS") == "true":
                    write_metadata(stage, meta | {"distribution": "github-release"}, fmt)
                if fmt == "deb":
                    tool = stage / "assets/curio-deb-update"
                    shutil.copyfile(PACKAGING / "linux/curio-deb-update", tool)
                    tool.chmod(0o755)
                if fmt in ("portable-zip", "tar-gz"):
                    ownership = stage / "curio-files.json"
                    owned = [p.relative_to(stage).as_posix() for p in stage.rglob("*") if p != ownership]
                    ownership.write_text(json.dumps(sorted(owned + [ownership.name])), encoding="utf-8")
                product = make_package(fmt, stage, product_dir, work, version, tools, webview, env,
                                       target=target, apple_signing=apple_signing)
                if fmt == "deb":
                    tool.unlink()
                if fmt in ("portable-zip", "tar-gz"):
                    ownership.unlink()
                if fmt == "dmg":
                    verify_dmg(product, version, node_hash, tools, env, smoke=not args.skip_smoke)
                if fmt == "inno" and windows_signing:
                    windows_signing.sign(product)
                produced.append(product)
            publish(args.out, product_dir, produced)
    if args.github_output:
        with args.github_output.open("a", encoding="utf-8") as output:
            output.write(f"windows_signed={str(windows_signing is not None).lower()}\n")
            output.write(f"macos_signed={str(apple_signing is not None).lower()}\n")
            output.write(f"macos_notarized={str(apple_signing is not None).lower()}\n")
    print(f"安装包输出目录：{args.out}", flush=True)


def main(argv=None):
    args = arguments(argv)
    try:
        version, tools = preflight(args)
        build(args, version, tools)
    except (BuildError, OSError, ValueError, KeyError, tarfile.TarError, zipfile.BadZipFile,
            subprocess.SubprocessError) as exc:
        print(f"组包失败：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
