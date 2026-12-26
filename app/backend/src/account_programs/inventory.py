"""Host programs never run in place. Project only a validated native binary or
the recognized, isolated npm distribution into a private, read-only snapshot.
"""

import hashlib
import json
import os
import re
import shutil
import stat
import sys
import threading
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import ExitStack, suppress
from functools import lru_cache
from itertools import islice
from pathlib import Path
from uuid import uuid4

from codex_programs import discovery, paths, probe
from db import Fault, require
from harness_plugins.contracts import DevelopmentHelper
from harness_plugins.registry import BUILTINS
from harness_versions import metadata as md
from harness_versions.files import private_dir
from private_files import is_link

from . import projection, repository
from .models import Candidate, Pin

INVALID = "PROGRAM_INCOMPATIBLE"
IGNORED = (OSError, ValueError, RuntimeError, Fault)
MAX_BYTES = 1024**3
EXE = ".exe" if os.name == "nt" else ""
_helper_lock = threading.Lock()


def check_path(path: Path, instance: Path, key: str):
    path = paths.local_path(path)
    if (
        path.is_relative_to(instance)
        or (
            ".codex" in path.parts
            and not (
                key == "cli"
                and path.parts[-7:-3]
                == (".codex", "packages", "standalone", "releases")
                and path.parts[-2:] == ("bin", "codex" + EXE)
                and re.fullmatch(
                    r"[0-9]+\.[0-9]+\.[0-9]+-[A-Za-z0-9_-]+", path.parts[-3]
                )
            )
        )
        or any(
            part
            in {
                ".ssh",
                ".aws",
                ".gnupg",
                ".config",
                ".docker",
                ".npmrc",
                ".git",
            }
            for part in path.parts
        )
        or (
            os.name == "posix"
            and path.parts[1:2] in {("proc",), ("dev",), ("sys",), ("run",)}
        )
    ):
        raise ValueError
    return path


def regular(path: Path):
    info = path.lstat()
    require(
        stat.S_ISREG(info.st_mode)
        and not (os.name == "nt" and is_link(path))
        and info.st_nlink == 1
        and info.st_size <= MAX_BYTES,
        INVALID,
        422,
    )
    if os.name == "posix":
        require(
            info.st_uid in (0, os.getuid()) and not info.st_mode & 0o6022,
            "PROGRAM_PERMISSION",
            422,
        )
    return info


def stamp(info):
    return projection.identity(info)


def checked_parent(path: Path, *, managed: bool):
    info = path.lstat()
    require(stat.S_ISDIR(info.st_mode) and not is_link(path), INVALID, 422)
    if os.name == "posix":
        require(
            (info.st_uid == os.getuid() or (not managed and info.st_uid == 0))
            and not info.st_mode & 0o022,
            "PROGRAM_PERMISSION",
            422,
        )


def checked_tree(root: Path, target: Path):
    checked_parent(root.parent, managed=True)
    checked_parent(root, managed=True)
    for part in target.parent.relative_to(root).parts:
        root /= part
        checked_parent(root, managed=True)


def read_file(path, identity):
    # Never follow a leaf link swapped in after lstat, or block on a FIFO.
    flags = (
        os.O_RDONLY
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
        | getattr(os, "O_BINARY", 0)
    )
    fd = os.open(path, flags)
    try:
        opened = os.fstat(fd)
        require(
            stat.S_ISREG(opened.st_mode) and stamp(opened) == identity,
            "PROGRAM_CHANGED",
        )
        return os.fdopen(fd, "rb")
    except BaseException:
        os.close(fd)
        raise


def read_metadata(path: Path):
    info = regular(path)
    require(info.st_size <= 1024**2, INVALID, 422)
    with read_file(path, stamp(info)) as stream:
        body = stream.read(info.st_size + 1)
        require(
            len(body) == info.st_size
            and stamp(os.fstat(stream.fileno())) == stamp(info),
            "PROGRAM_CHANGED",
        )
    return json.loads(body)


@lru_cache(maxsize=32768)
def _hash(path, identity):
    if os.name == "posix":
        return projection.rehash(str(path), identity).hex()
    with read_file(path, identity) as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def checksum(path):
    info = regular(path)
    signature = stamp(info)
    result = _hash(path, signature)
    require(signature == stamp(regular(path)), "PROGRAM_CHANGED")
    return info.st_size, result


def npm_files(base: Path, *, snapshot=False, tree: projection.Projection | None = None):
    """No personal state, PATH wrappers, dotfiles or symlinked dependency trees."""
    require(base.is_dir() and not is_link(base), INVALID, 422)
    data = read_metadata(base / "package.json")
    require(
        isinstance(data, dict)
        and data.get("name") == "@deepseek-ai/dsh"
        and isinstance(data.get("bin"), dict)
        and data["bin"].get("dsh") == "lib/bin.js",
        INVALID,
        422,
    )
    for relative in [
        "lib/bin.js",
        "node_modules/@deepseek-ai/dsh-base/cordis.patch.yml",
        "node_modules/@deepseek-ai/dsh-acp-app/cordis.patch.yml",
    ]:
        regular(base / relative)
    count = 0
    size = 0
    stack = [base]
    while stack:
        directory = stack.pop()
        before = directory.lstat()
        require(not is_link(directory), INVALID, 422)
        with os.scandir(directory) as entries:
            children = sorted(islice(entries, 65537 - count), key=lambda e: e.name)
        # The snapshot contains only parent directories of approved files.
        # Extra empty directories are not represented by the file digest.
        require(not snapshot or children, INVALID, 422)
        if tree:
            tree.directory(directory, before, children)
        for entry in children:
            path = directory / entry.name
            count += 1
            require(count <= 65536, INVALID, 422)
            require(
                not (
                    directory == base
                    and path.name.lower()
                    in {"credentials.json", "settings.json", "auth.json", "tokens.json"}
                ),
                INVALID,
                422,
            )
            if (
                path.name.startswith(".")
                and path
                != base
                / "node_modules/@earendil-works/pi-ai/dist/providers/data/.manifest.json"
            ) or (
                directory == base
                and path.name not in {"lib", "package.json", "node_modules"}
            ):
                require(not snapshot, INVALID, 422)
                if tree:
                    tree.exclude(entry)
                continue
            require(
                len(path.parts) - len(base.parts) < 48
                and not entry.is_symlink()
                and not (os.name == "nt" and is_link(path)),
                INVALID,
                422,
            )
            if entry.is_dir(follow_symlinks=False):
                stack.append(path)
                continue
            # Exclude editable configuration, credentials, build wrappers and caches.
            if path.suffix.lower() not in {
                ".js",
                ".json",
                ".mjs",
                ".cjs",
                ".wasm",
                ".node",
                ".yml",
                ".yaml",
                ".md",
                ".txt",
                ".css",
                ".html",
                ".pem",
            }:
                require(not snapshot, INVALID, 422)
                if tree:
                    tree.exclude(entry)
                continue
            require(
                path.name.lower()
                not in {
                    "credentials.json",
                    "auth.json",
                    "tokens.json",
                    "settings.json",
                    "config.json",
                }
                and path.suffix.lower() != ".pem",
                INVALID,
                422,
            )
            info = regular(path)
            size += info.st_size
            require(size <= MAX_BYTES, INVALID, 422)
            yield (
                path.relative_to(base),
                (tree.file(path, info) if tree else checksum(path)[1]),
            )


def digest(path: Path, npm=False, *, snapshot=False):
    if npm:
        tree = None
        if os.name == "posix":
            known = projection.cached(path, snapshot)
            if known is not None:
                return known
            tree = projection.Projection(path, snapshot)
        result = md.digest(
            [
                (p.as_posix(), d)
                for p, d in npm_files(path, snapshot=snapshot, tree=tree)
            ]
        )
        if tree:
            projection.remember(tree, result)
        return result
    if snapshot and os.name == "posix":
        info = regular(path)
        require(
            info.st_uid == os.getuid() and not info.st_mode & 0o222,
            "PROGRAM_PERMISSION",
            422,
        )
        result = projection.rehash(str(path), stamp(info))
        require(stamp(regular(path)) == stamp(info), "PROGRAM_CHANGED")
        return result.hex()
    return checksum(path)[1]


def _entry(key):
    # Runtime and bridge keys have no independent program. Component keys
    # belong to a plugin rather than a position in the registration order.
    entries = [s for s in BUILTINS.all() if s.program.entry == key]
    require(len(entries) <= 1, INVALID, 422)
    return entries[0] if entries else None


def adapter_version(catalog, digest):
    from isolation.process import machine

    host = machine()
    for spec in BUILTINS.all():
        if spec.program.paired:
            for release in catalog.known(spec.id):
                if release.adapter and release.adapter.entry == digest:
                    return release.adapter.version
            for _, record in repository.current(host, spec.id):
                for part in record.components:
                    if part.role == "adapter" and part.sha256 == digest:
                        return part.version
    return None


def resolve(entry: Path, key: str, instance: Path, catalog):
    requested = check_path(entry, instance, key)
    path = requested
    version = ""
    npm = False
    spec = _entry(key)
    if key == "adapter" or (spec and spec.program.paired):
        path = discovery.resolve(requested, "adapter" if key == "adapter" else "cli")
    elif spec and spec.release.profile == "github_cli":
        from opencode.runtime import standalone

        path = standalone(requested)
        if not path:
            raise ValueError
    elif (
        spec
        and spec.program.script
        and (requested.is_dir() or requested.name in ("bin.js", "dsh.cmd"))
    ):
        if requested.name == "dsh.cmd":
            path = requested.parent / "node_modules/@deepseek-ai/dsh"
        elif requested.name == "bin.js":
            path = requested.parent.parent
        require(
            path.parts[-3:] == ("node_modules", "@deepseek-ai", "dsh"), INVALID, 422
        )
        npm = True
    path = check_path(path, instance, key)
    if npm:
        return path, digest(path, True), True, version
    checksum_value = digest(path)
    if key == "adapter" and path.suffix == ".js":
        version = adapter_version(catalog, checksum_value) or ""
        require(bool(version), INVALID, 422)
        require(("adapter", version) not in catalog.denied, "VERSION_REVOKED", 503)
    else:
        probe.native(path)
    return path, checksum_value, False, version


def development_digest(key: str, entry: Path) -> str | None:
    spec = _entry(key)
    if not spec or not (helper := spec.program.development_helper):
        return None
    # Use the resolved CLI's directory only. Never follow a sibling symlink
    # or mix the selected installation with another version on PATH.
    source = entry.with_name(helper.name + EXE)
    with suppress(*IGNORED):
        checked_parent(source.parent, managed=False)
        regular(source)
        probe.native(source, helper.name.encode())
        return digest(source)
    return None


def candidate_id(identity, key, path, checksum, development):
    parts = [identity, key, str(path), checksum]
    if development:
        parts.append(development)
    return md.digest(parts)


def locations(h):
    spec = BUILTINS.require(h)
    if spec.program.paired:
        for path in discovery.cli_locations():
            yield "cli", path
        for d in paths.search_dirs():
            yield "adapter", d / ("codex-acp" + EXE)
        yield "adapter", discovery.LEGACY / discovery.NPM_ADAPTER
        yield "adapter", discovery.EXPERIMENT / discovery.NPM_ADAPTER
    else:
        key = spec.program.entry
        name = spec.program.binary_name or key
        for d in (*paths.search_dirs(), Path.home() / ".local/bin"):
            yield key, d / (name + EXE)
            if spec.program.script and os.name == "nt":
                yield key, d / (name + ".cmd")
        if spec.release.profile == "github_cli":
            yield key, Path.home() / ("." + name) / "bin" / (name + EXE)


def discover(h, instance, catalog, identity):
    found = {}
    for key, entry in locations(h):
        if len(found) >= 16:
            break
        with suppress(*IGNORED):
            path, checksum_value, _, version = resolve(entry, key, instance, catalog)
            token = candidate_id(
                identity, key, path, checksum_value, development_digest(key, path)
            )
            found[token] = Candidate(
                candidate_id=token,
                component=key,
                path=str(path),
                version=version or None,
            )
    return list(found.values())


def destination(root, key, pin):
    folder = root / "imports" / pin.directory
    if pin.npm:
        return folder / key
    if key == "adapter" and Path(pin.path).suffix == ".js":
        return folder / "index.js"
    return folder / (key + EXE)


def write_copy(handles, source, target, executable, expected):
    info = regular(source)
    require(expected is None or stamp(info) == expected, "PROGRAM_CHANGED")
    expected = stamp(info)
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with read_file(source, expected) as stream:
        out = handles.enter_context(target.open("xb"))
        remaining = info.st_size
        while chunk := stream.read(min(1024**2, remaining + 1)):
            remaining -= len(chunk)
            require(remaining >= 0, "PROGRAM_CHANGED")
            out.write(chunk)
        require(
            remaining == 0 and stamp(os.fstat(stream.fileno())) == expected,
            "PROGRAM_CHANGED",
        )
        out.flush()
        if os.name == "posix":
            os.fchmod(out.fileno(), 0o500 if executable else 0o400)
        return out.fileno()


def copied(source: Path, target: Path, executable=True, *, expected=None):
    with ExitStack() as handles:
        fd = write_copy(handles, source, target, executable, expected)
        os.fsync(fd)
    if os.name != "posix":
        target.chmod(0o500 if executable else 0o400)


def batch_limit():
    if sys.platform != "linux":
        return 1
    import resource

    soft = resource.getrlimit(resource.RLIMIT_NOFILE)[0]
    if soft == resource.RLIM_INFINITY:
        return 64
    used = len(os.listdir("/proc/self/fd"))
    # Re-evaluate between batches. Preserve at least seven eighths of spare
    # descriptors for live operations and leave room for cleanup on failure.
    require(soft - used >= 16, "VERSION_BUSY")
    return max(1, min(64, (soft - used) // 8))


def sync_snapshot(folder: Path):
    if sys.platform != "linux":
        return

    def failed(error):
        raise error

    def sync(directory):
        fd = os.open(directory, os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    # Sync only the imported subtree and its two private parent entries.
    for directory, _, _ in os.walk(folder, topdown=False, onerror=failed):
        sync(directory)
    sync(folder.parent)
    sync(folder.parent.parent)


def copy_package(path: Path, target: Path, checksum_value: str):
    plan = projection.copy_plan(path, checksum_value)
    if plan is None:
        for relative, _ in npm_files(path):
            copied(path / relative, target / relative, False)
        return

    # Complete a bounded group of writes before asking the local filesystem
    # to persist them. Keep the original descriptors so a delayed write error
    # cannot be missed. Every file still receives its own fsync.
    def persist(group):
        for fd in group:
            os.fsync(fd)

    with ThreadPoolExecutor(max_workers=4) as pool:
        while batch := tuple(islice(plan, batch_limit())):
            with ExitStack() as handles:
                pending = [
                    write_copy(handles, path / name, target / name, False, expected)
                    for name, expected in batch
                ]
                tasks = []
                try:
                    for start in range(min(4, len(pending))):
                        tasks.append(pool.submit(persist, pending[start::4]))
                finally:
                    # Never close or reuse a descriptor while a worker owns it.
                    wait(tasks)
                for task in tasks:
                    task.result()


def capture(root, instance, entry, key, catalog, expected=None):
    path, checksum_value, npm, version = resolve(entry, key, instance, catalog)
    require(not expected or checksum_value == expected, "PROGRAM_CHANGED")
    private_dir(root / "imports")
    pin = Pin(
        path=str(path),
        digest=checksum_value,
        directory=uuid4().hex,
        version=version,
        npm=npm,
    )
    target = destination(root, key, pin)
    folder = root / "imports" / pin.directory
    folder.mkdir(mode=0o700)
    try:
        if npm:
            copy_package(path, target, checksum_value)
        else:
            copied(path, target, target.suffix != ".js")
        require(digest(target, npm, snapshot=True) == checksum_value, "PROGRAM_CHANGED")
        sync_snapshot(folder)
        return pin
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise


def validate_pin(root, instance, key, pin, catalog):
    path = check_path(Path(pin.path), instance, key)
    target = destination(root, key, pin)
    checked_parent(path.parent, managed=False)
    checked_tree(root, target)
    require(
        str(path) == pin.path
        and not is_link(target.parent)
        and not is_link(root / "imports")
        and (not pin.npm or ((spec := _entry(key)) and spec.program.script))
        and digest(path, pin.npm) == pin.digest
        and digest(target, pin.npm, snapshot=True) == pin.digest,
        "PROGRAM_CHANGED",
    )
    if not pin.npm and target.suffix != ".js":
        probe.native(target)
    if key == "adapter" and target.suffix == ".js":
        require(adapter_version(catalog, pin.digest) == pin.version, INVALID, 503)
    return target


def prepare_development_helper(
    root: Path, key: str, pin: Pin, helper: DevelopmentHelper
):
    """Only after CLI verification, and only for a native development launch."""
    name = helper.name + EXE
    entry = Path(pin.path)
    target = destination(root, key, pin).with_name(name)
    expected = pin.development_digest or dict(helper.legacy).get(pin.digest)
    # The private snapshot may be shared by concurrent projects. Publish a
    # complete read-only file once, then recheck its content on every launch.
    with _helper_lock:
        present = os.path.lexists(target)
        actual = development_digest(key, entry) if expected else None
        if not expected or actual != expected:
            # A bare CLI or an unknown older pair has no approved companion.
            require(not present and not pin.development_digest, "PROGRAM_CHANGED")
            return
        checked_tree(root, target)
        if not present:
            staging = target.with_name(uuid4().hex)
            try:
                copied(entry.with_name(name), staging)
                require(digest(staging, snapshot=True) == expected, "PROGRAM_CHANGED")
                staging.replace(target)
            finally:
                staging.unlink(missing_ok=True)
        else:
            require(digest(target, snapshot=True) == expected, "PROGRAM_CHANGED")
            probe.native(target)


def node(entry: Path | None = None):
    from node_runtime import LINUX_X64, NODE, TOOLS

    managed = TOOLS / "node" / NODE
    with suppress(*IGNORED):
        if digest(managed) == LINUX_X64:
            return managed
    if entry:
        adjacent = entry.parents[3] if len(entry.parents) > 3 else None
        if adjacent and adjacent.name == "lib":
            adjacent = adjacent.parent / "bin"
        if adjacent and (adjacent / ("node" + EXE)).is_file():
            return adjacent / ("node" + EXE)
    return probe.node_runtime()
