"""Host programs never run in place. Project only a validated native binary or
the recognized, isolated npm distribution into a private, read-only snapshot.
"""

import hashlib
import json
import os
import re
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import ExitStack, suppress
from functools import lru_cache
from itertools import islice
from pathlib import Path
from uuid import uuid4

from app_paths import LaunchError, writable_tools_dir
from codex_programs import discovery, paths, probe
from db import Fault, require
from harness_plugins.contracts import DevelopmentHelper
from harness_plugins.registry import BUILTINS
from harness_versions import metadata as md
from harness_versions.files import private_dir
from private_files import is_link

from . import (
    codex_bundle,
    dsh_desktop,
    dsh_electron,
    host_files,
    npm_payload,
    projection,
    repository,
)
from .host_files import (
    EXE,
    MAX_BYTES,
    batch_limit,
    checked_parent,
    checked_tree,
    copied,
    read_file,
    regular,
    stamp,
    sync_snapshot,
    write_copy,
)
from .models import Candidate, Pin

INVALID = "PROGRAM_INCOMPATIBLE"
IGNORED = (OSError, ValueError, RuntimeError, Fault)
_helper_lock = threading.Lock()
_relocation_lock = threading.Lock()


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
        or host_files.reserved(path)
    ):
        raise ValueError
    return path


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


# A Windows file's creation and last-write times can both survive a rewrite.
@lru_cache(maxsize=0 if os.name == "nt" else 32768)
def _hash(path, identity):
    if host_files.USE_PROJECTION:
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
    npm_payload.check_package(read_metadata(base / "package.json"))
    for relative in npm_payload.REQUIRED:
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
            if (path.name.startswith(".") and path != base / npm_payload.MANIFEST) or (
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
                and not host_files.indirect(path),
                INVALID,
                422,
            )
            if entry.is_dir(follow_symlinks=False):
                stack.append(path)
                continue
            # Exclude editable configuration, credentials, build wrappers and caches.
            if not npm_payload.included(path):
                require(not snapshot, INVALID, 422)
                if tree:
                    tree.exclude(entry)
                continue
            info = regular(path)
            size += info.st_size
            require(size <= MAX_BYTES, INVALID, 422)
            yield (
                path.relative_to(base),
                (tree.file(path, info) if tree else checksum(path)[1]),
            )


def digest(path: Path, npm=False, *, snapshot=False):
    if discovery.bundled_cli(path):
        return codex_bundle.digest(path, snapshot=snapshot)
    if npm:
        if not snapshot and dsh_desktop.archive(path):
            return dsh_desktop.project(path)[0]
        tree = None
        if host_files.USE_PROJECTION:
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
    if snapshot and host_files.USE_PROJECTION:
        return host_files.snapshot_digest(path)
    return checksum(path)[1]


def _entry(key):
    # Runtime and bridge keys have no independent program. Component keys
    # belong to a plugin rather than a position in the registration order.
    entries = [s for s in BUILTINS.all() if s.program.entry == key]
    require(len(entries) <= 1, INVALID, 422)
    return entries[0] if entries else None


def adapter_script(path: Path) -> bool:
    """Accept the same script names as Codex discovery, then pin as index.js."""
    return path.suffix.lower() in {".js", ".mjs"}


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
    if spec and spec.program.sdk:
        path, checksum_value, version = spec.program.sdk(requested)
        return check_path(path, instance, key), checksum_value, True, version
    if key == "adapter" or (spec and spec.program.paired):
        path = discovery.resolve(requested, "adapter" if key == "adapter" else "cli")
    elif spec and spec.release.profile == "github_cli":
        from opencode.runtime import standalone

        path = standalone(requested)
        if not path:
            raise ValueError
    elif spec and spec.program.script and dsh_desktop.recognized(requested):
        path = check_path(dsh_desktop.source(requested), instance, key)
        checksum_value, version = dsh_desktop.project(path)
        return path, checksum_value, os.name != "nt", version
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
    if key == "adapter" and adapter_script(path):
        version = adapter_version(catalog, checksum_value) or ""
        require(bool(version), INVALID, 422)
        require(("adapter", version) not in catalog.denied, "VERSION_REVOKED", 503)
    else:
        probe.native(path)
    return path, checksum_value, False, version


def _helper_files(entry: Path, name: str) -> tuple[Path, ...]:
    if discovery.bundled_cli(entry):
        return codex_bundle.helper_files(entry, name)
    return (entry.with_name(name),)


def _helper_digest(files: tuple[Path, ...], *, snapshot: bool):
    values = [digest(path, snapshot=snapshot) for path in files]
    if len(files) == 1:
        return values[0]
    codex_bundle.check_manifest(read_metadata(files[1]))
    return md.digest(values)


def development_digest(
    key: str, entry: Path, *, copy_beside: Path | None = None
) -> str | None:
    spec = _entry(key)
    if not spec or not (helper := spec.program.development_helper):
        return None
    # Never mix the selected installation with another version on PATH.
    sources = _helper_files(entry, helper.name + EXE)
    try:
        for source in sources:
            checked_parent(source.parent, managed=False)
            regular(source)
        probe.native(sources[0], helper.name.encode())
        expected = _helper_digest(sources, snapshot=False)
    except IGNORED:
        return None
    if copy_beside is not None:
        # Fail the unpublished import if the selected companion changes mid-copy.
        targets = _helper_files(copy_beside, helper.name + EXE)
        for source, target in zip(sources, targets, strict=True):
            copied(source, target, executable=source == sources[0])
        require(_helper_digest(targets, snapshot=True) == expected, "PROGRAM_CHANGED")
    return expected


def candidate_id(identity, key, path, checksum, development):
    parts = [identity, key, str(path), checksum]
    if development:
        parts.append(development)
    return md.digest(parts)


def command_locations(spec):
    if spec.program.sdk:
        return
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
            if spec.program.script:
                for suffix in host_files.SCRIPT_SUFFIXES:
                    yield key, d / (name + suffix)
        if spec.release.profile == "github_cli":
            yield key, Path.home() / ("." + name) / "bin" / (name + EXE)


def locations(h):
    spec = BUILTINS.require(h)
    desktop = spec.program.desktop
    aliases = {}
    for key, entry in command_locations(spec):
        if desktop and key == spec.program.entry:
            # A command installed by a GUI can point back into its bundle.
            # Keep this launch path for upgrades, after independent binaries.
            try:
                if desktop.matches(paths.local_path(entry)):
                    aliases[entry] = None
                    continue
            except IGNORED:
                continue
        yield key, entry
    if spec.program.installations:
        for entry in spec.program.installations():
            yield spec.program.entry, entry
    if desktop:
        for entry in aliases:
            yield spec.program.entry, entry
        with suppress(*IGNORED):
            for entry in dict.fromkeys(desktop.locations()):
                if entry not in aliases:
                    yield spec.program.entry, entry


def desktop_source(key, path):
    spec = _entry(key)
    if spec and (desktop := spec.program.desktop) and desktop.matches(path):
        return desktop
    return None


def verify_desktop(key, path):
    if desktop := desktop_source(key, path):
        try:
            desktop.verify(path)
        except IGNORED:
            raise Fault(INVALID, 422) from None
        return True
    return False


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
            if token in found:
                continue
            found[token] = Candidate(
                desktop=verify_desktop(key, path),
                candidate_id=token,
                component=key,
                path=str(path),
                version=version or None,
            )
    return list(found.values())


def destination(root, key, pin):
    folder = root / "imports" / pin.directory
    if key == "cli" and discovery.bundled_cli(Path(pin.path)):
        return folder / discovery.MACOS_CLI
    if pin.npm:
        return folder / key
    if key == "adapter" and adapter_script(Path(pin.path)):
        return folder / "index.js"
    return folder / (key + EXE)


def copy_package(path: Path, target: Path, checksum_value: str):
    if dsh_desktop.archive(path):
        require(
            dsh_desktop.project(path, target)[0] == checksum_value, "PROGRAM_CHANGED"
        )
        return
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


def discard_import(folder: Path):
    # Imported Windows binaries are read-only. Retry removal only for verified
    # private files, never by changing attributes on an external installation.
    if os.name == "nt":
        from workspaces.paths import remove_tree

        with suppress(*IGNORED):
            remove_tree(folder)
    else:
        shutil.rmtree(folder, ignore_errors=True)


def capture(root, instance, entry, key, catalog, expected=None, *, with_helper=False):
    path, checksum_value, npm, version = resolve(entry, key, instance, catalog)
    require(not expected or checksum_value == expected, "PROGRAM_CHANGED")
    verify_desktop(key, path)
    private_dir(root / "imports")
    pin = Pin(
        path=str(path),
        digest=checksum_value,
        directory=uuid4().hex,
        version=version,
        npm=npm,
        electron=key == "dsh" and not npm and dsh_desktop.archive(path),
    )
    target = destination(root, key, pin)
    folder = root / "imports" / pin.directory
    folder.mkdir(mode=0o700)
    try:
        spec = _entry(key)
        if spec and spec.program.sdk:
            project = spec.program.sdk
            require(
                project(path, target=target)[1] == checksum_value, "PROGRAM_CHANGED"
            )
            actual = project(target, snapshot=True)[1]
        elif pin.electron:
            dsh_electron.capture(path, target)
            actual = dsh_electron.digest(target, snapshot=True)
        else:
            if discovery.bundled_cli(target):
                codex_bundle.capture(path, target)
                verify_desktop(key, target)
            elif npm:
                copy_package(path, target, checksum_value)
            else:
                copied(path, target, target.suffix != ".js")
            actual = digest(target, npm, snapshot=True)
        require(actual == checksum_value, "PROGRAM_CHANGED")
        if with_helper:
            pin.development_digest = development_digest(key, path, copy_beside=target)
        sync_snapshot(folder)
        return pin
    except BaseException:
        discard_import(folder)
        raise


def locate_primary(state, key, instance):
    """Follow only a verified move of the very same automatically selected app."""
    if not state.automatic_primary or not (pin := state.pins.get(key)):
        return
    desktop = desktop_source(key, Path(pin.location))
    if not desktop or not desktop.relocated:
        return

    def missing():
        try:
            check_path(Path(pin.location), instance, key).stat()
        except (FileNotFoundError, ValueError):
            # A Store move off the system volume can replace the package
            # folder with a junction. Never follow it via the old path.
            return True
        return False

    if not missing():
        return
    # A quota read and a foreground launch can observe the same move.
    with _relocation_lock:
        if not missing():
            return
        moved = desktop.relocated(Path(pin.location))
        if not moved:
            return
        path = check_path(moved, instance, key)
        require(path == moved and verify_desktop(key, path), INVALID, 422)
        checked_parent(path.parent, managed=False)
        require(
            digest(path) == pin.digest
            and development_digest(key, path) == pin.development_digest,
            "PROGRAM_CHANGED",
        )
        pin._relocated = str(path)


def validate_pin(root, instance, key, pin, catalog):
    source = pin.location
    path = check_path(Path(source), instance, key)
    target = destination(root, key, pin)
    checked_parent(path.parent, managed=False)
    checked_tree(root, target)
    spec = _entry(key)
    if spec and spec.program.sdk:
        project = spec.program.sdk
        require(
            pin.npm
            and not pin.electron
            and str(path) == source
            and project(path) == (path, pin.digest, pin.version)
            and project(target, snapshot=True)[1:] == (pin.digest, pin.version),
            "PROGRAM_CHANGED",
        )
        return target
    if pin.electron:
        require(
            os.name == "nt"
            and key == "dsh"
            and not pin.npm
            and str(path) == source
            and dsh_desktop.archive(path)
            and dsh_desktop.project(path)[0] == pin.digest
            and dsh_electron.digest(target, snapshot=True) == pin.digest,
            "PROGRAM_CHANGED",
        )
        return target
    require(
        str(path) == source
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
    """Only after CLI verification, and only for a native project or personal chat."""
    name = helper.name + EXE
    entry = Path(pin.location)
    targets = _helper_files(destination(root, key, pin), name)
    expected = pin.development_digest or dict(helper.legacy).get(pin.digest)
    # The private snapshot may be shared by concurrent projects. Publish a
    # complete read-only file once, then recheck its content on every launch.
    with _helper_lock:
        actual = development_digest(key, entry) if expected else None
        if not expected or actual != expected:
            # A bare CLI or an unknown older pair has no approved companion.
            require(
                not pin.development_digest and not any(map(os.path.lexists, targets)),
                "PROGRAM_CHANGED",
            )
            return
        sources = _helper_files(entry, name)
        if discovery.bundled_cli(entry):
            checked_tree(root, targets[1])
            targets[0].parent.mkdir(mode=0o700, exist_ok=True)
        with ExitStack() as cleanup:
            staged = {}
            for source, target in zip(sources, targets, strict=True):
                checked_tree(root, target)
                if not os.path.lexists(target):
                    temp = target.with_name(uuid4().hex)
                    cleanup.callback(temp.unlink, missing_ok=True)
                    copied(source, temp, executable=source == sources[0])
                    staged[target] = temp
            # Verify the complete set before publishing even one recovered file.
            files = tuple(staged.get(path, path) for path in targets)
            require(_helper_digest(files, snapshot=True) == expected, "PROGRAM_CHANGED")
            for target, temp in staged.items():
                temp.replace(target)
            probe.native(targets[0])


def node(entry: Path | None = None):
    from isolation.process import reviewed_node
    from node_runtime import NODE, verified_bundled_node

    if node_pin := reviewed_node():
        if bundled := verified_bundled_node(node_pin.digest):
            return bundled
        with suppress(*IGNORED, LaunchError):
            managed = writable_tools_dir() / "node" / NODE
            if digest(managed) == node_pin.digest:
                return managed
    if entry:
        adjacent = entry.parents[3] if len(entry.parents) > 3 else None
        if adjacent and adjacent.name == "lib":
            adjacent = adjacent.parent / "bin"
        if adjacent and (adjacent / ("node" + EXE)).is_file():
            return adjacent / ("node" + EXE)
    return probe.node_runtime()
