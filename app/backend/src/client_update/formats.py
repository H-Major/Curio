"""File swaps and OS installers. Runs from the private, detached Python copy."""

import json
import os
import shutil
import stat
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path, PurePosixPath

if __package__:
    from .state import read
else:
    from state import read


def check(ok):
    if not ok:
        raise ValueError("installation layout")


def launcher(entry, fmt):
    return {
        "appimage": entry,
        "deb": Path("/usr/bin/curio"),
        "dmg": entry / "Contents/MacOS/Curio",
        "inno": entry / "Curio.exe",
        "portable-zip": entry / "Curio.exe",
        "tar-gz": entry / "Curio",
    }[fmt]


def metadata(entry, fmt):
    root = entry / "Contents/Resources" if fmt == "dmg" else entry
    return read(root / "curio-package.json", {})


def verify(entry, fmt, version, env):
    meta = {} if fmt == "appimage" else metadata(entry, fmt)
    if fmt != "appimage":
        check(
            meta.get("version") == version
            and meta.get("format") == fmt
            and meta.get("distribution") == "github-release"
        )
    if fmt == "deb":
        check(launcher(entry, fmt).resolve(strict=True) == entry / "Curio")
        status = subprocess.check_output(
            [
                "/usr/bin/dpkg-query",
                "-W",
                "-f=${Status} ${Architecture} ${Version}",
                "curio",
            ],
            text=True,
        )
        arch = {"linux-x64": "amd64", "linux-arm64": "arm64"}.get(meta.get("target", ""))
        check(arch and status == f"install ok installed {arch} {version}")
    actual = subprocess.check_output(
        [launcher(entry, fmt), "--version"],
        env=env,
        timeout=25,
        creationflags=0x08000000 if os.name == "nt" else 0,
    )
    check(actual.strip() == version.encode())


def unpack(asset, dest, base, fmt):
    names, total = set(), 0

    def validate(name, size):
        nonlocal total
        item = PurePosixPath(name)
        total += size
        check(
            item.parts
            and item.parts[0] == base
            and ".." not in item.parts
            and ":" not in name
            and "\\" not in name
            and os.path.normcase(item) not in names
            and total < 4 * 1024**3
            and len(names) < 150000
        )
        names.add(os.path.normcase(item))

    if fmt == "portable-zip":
        with zipfile.ZipFile(asset) as archive:
            for item in archive.infolist():
                validate(item.filename, item.file_size)
                check(not stat.S_ISLNK(item.external_attr >> 16))
            archive.extractall(dest)
    else:
        with tarfile.open(asset, "r:gz") as archive:
            for member in archive:
                validate(member.name, member.size)
                check(
                    member.isfile()
                    or member.isdir()
                    or member.issym()
                    or member.islnk()
                )
                archive.extract(member, dest, filter="data")
    return dest / base


def extras(root):
    owned = set(json.loads((root / "curio-files.json").read_bytes()))
    check({"curio-files.json", "curio-package.json"}.issubset(owned))
    extra = {}
    for path in root.rglob("*"):
        rel = path.relative_to(root).as_posix()
        if rel in owned:
            continue
        info = path.lstat()
        check(
            not path.is_junction()
            and (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode))
        )
        extra[rel] = (info.st_mode, info.st_size, info.st_mtime_ns)
    return extra


def copy_extras(root, stage):
    original = extras(root)
    for rel, info in sorted(original.items()):
        dest = stage / rel
        check(
            not os.path.lexists(dest) and dest.resolve().is_relative_to(stage.resolve())
        )
        if stat.S_ISDIR(info[0]):
            dest.mkdir(mode=stat.S_IMODE(info[0]), parents=True)
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(root / rel, dest)
    check(extras(root) == original)


def native(op, entry, asset):
    if op["format"] == "deb":
        check(entry == Path("/opt/curio"))
        tool = entry / "assets/curio-deb-update"
        check(tool.stat().st_uid == 0 and not tool.stat().st_mode & 0o022)
        with asset.open("rb") as package:
            return subprocess.run(
                ["/usr/bin/pkexec", tool, op["from_version"], op["to_version"]],
                stdin=package,
                check=False,
            ).returncode
    ticket = entry / (".curio-update-" + op["operation_id"])
    with ticket.open("x") as handle:
        handle.write(op["operation_id"])
    try:
        # The user already consented to installation. Keep visible setup progress and Cancel.
        return subprocess.run(
            [
                asset,
                "/SILENT",
                "/NORESTART",
                "/RESTARTEXITCODE=3010",
                "/DIR=" + str(entry),
                "/CURIOUPDATE=" + op["operation_id"],
            ],
            check=False,
        ).returncode
    finally:
        ticket.unlink(missing_ok=True)


def stage_files(op, entry, asset, stage, env):
    fmt, version = op["format"], op["to_version"]
    if fmt == "appimage":
        shutil.copy2(asset, stage)
        stage.chmod(stat.S_IMODE(entry.stat().st_mode) | stat.S_IXUSR)
    elif fmt == "dmg":
        check(entry.suffix == ".app" and not entry.is_relative_to("/Volumes"))
        mount = Path.cwd() / "mount"
        mount.mkdir()
        subprocess.run(
            [
                "/usr/bin/hdiutil",
                "attach",
                "-readonly",
                "-nobrowse",
                "-mountpoint",
                mount,
                asset,
            ],
            check=True,
        )
        try:
            subprocess.run(["/usr/bin/ditto", mount / "Curio.app", stage], check=True)
            subprocess.run(
                ["/usr/bin/codesign", "--verify", "--deep", "--strict", stage],
                check=True,
            )
        finally:
            subprocess.run(["/usr/bin/hdiutil", "detach", mount], check=False)
    else:
        installed = metadata(entry, fmt).get("target")
        if fmt == "portable-zip":
            check(installed in ("windows-x64", "windows-arm64"))
            target = installed
        else:
            check(installed in ("linux-x64", "linux-arm64"))
            target = "linux-x86_64" if installed == "linux-x64" else "linux-arm64"
        folder = stage.with_suffix(".unpack")
        folder.mkdir(mode=0o700)
        try:
            root = unpack(asset, folder, f"Curio-{version}-{target}", fmt)
            candidate = metadata(root, fmt)
            check(candidate.get("version") == version and candidate.get("target") == installed)
            copy_extras(entry, root)
            root.rename(stage)
        finally:
            shutil.rmtree(folder, ignore_errors=True)
    if fmt == "dmg":
        # The staging directory deliberately lacks .app. Only --version needs this.
        env = env | {"CURIO_APP_ROOT": str(stage / "Contents/Resources")}
    verify(stage, fmt, version, env)


def swap(source, target, backup):
    check(not backup.exists())
    if target.is_file():
        shutil.copy2(target, backup)
        os.replace(source, target)
    elif sys.platform == "darwin":
        # Atomic same-volume exchange on APFS, including .app bundle attributes.
        import ctypes

        swap_paths = ctypes.CDLL(None, use_errno=True).renamex_np
        if swap_paths(os.fsencode(source), os.fsencode(target), 2) != 0:
            raise OSError(ctypes.get_errno(), "renamex_np")
        source.rename(backup)
    else:
        target.rename(backup)
        try:
            source.rename(target)
        except OSError:
            backup.rename(target)
            raise
