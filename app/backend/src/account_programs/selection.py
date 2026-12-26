"""Build the minimal materialized command. No request or user state reaches the probe."""

import asyncio
import os
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from db import file_io, require
from harness_plugins import versions as observed_versions
from harness_plugins.registry import BUILTINS
from harness_versions import metadata as md
from harness_versions import storage
from harness_versions.plans import Observed, Plans
from private_files import is_link

from . import dependency, inventory
from .models import Program, Selection

BAD = "INSTALL_INTEGRITY"


def primary(h):
    return BUILTINS.require(h).program.entry


def bundled(h):
    return {
        component.id
        for component in BUILTINS.require(h).components
        if component.bundled
    }


def plans(h, catalog, root, state: Selection):
    active: dict[md.Component, Observed] = {
        k: Observed(
            f.package.version, "managed", md.digest([f.directory, f.package.entry]), f
        )
        for k, f in state.history.current.files.items()
    }
    active.update(
        {
            k: Observed(v.version, "host", v.identity, None)
            for k, v in state.pins.items()
        }
    )
    return Plans(
        catalog,
        h,
        root,
        active,
        state.history,
        state.source,
        md.digest(state.model_dump()),
    )


def need_node(state: Selection) -> bool:
    pins = state.pins
    return bool(
        any(pin.npm for pin in pins.values())
        or "adapter" in state.history.current.files
        or ("adapter" in pins and pins["adapter"].path.endswith(".js"))
    )


def detach(h, old: Selection, new: Selection, event: str) -> bool:
    """Allow only subtractive maintenance to leave an inactive combination.

    Either remaining component may itself be missing or revoked. It must
    never have to start, or become trusted, to release the other one.
    """
    before = old.history.current.files
    after = new.history.current.files
    if event == "program.uninstall":
        removing = bool(before) and not after and new.pins == old.pins
    elif event == "program.select":
        removing = (
            before == after
            and new.pins.keys() < old.pins.keys()
            and all(old.pins[k] == p for k, p in new.pins.items())
        )
    else:
        return False
    required = bundled(h)
    if not removing or not (after.keys() | new.pins.keys()) < required:
        return False
    require(new.node == old.node and not new.history.previous, BAD, 503)
    if not need_node(new):
        new.node = None
    new.fingerprint = None
    return True


def runtime(state: Selection, root, instance, catalog, local):
    if not need_node(state):
        state.node = None
    elif not state.node:
        pin = next((p for p in state.pins.values() if p.npm), None)
        if not local:
            require(not pin, dependency.REQUIRED, 503)
            dependency.verify(root)
            state.node = dependency.APPROVED.model_copy()
            return
        if dependency.prepare(root, instance):
            state.node = dependency.APPROVED.model_copy()
            return
        entry = inventory.node(Path(pin.path) if pin else None)
        state.node = inventory.capture(root, instance, entry, "node", catalog)


def clean(root: Path, old: Selection, new: Selection):
    def imports(value):
        return {
            p.directory
            for p in [*value.pins.values(), value.node]
            if p and p != dependency.APPROVED
        }

    if not is_link(root.parent) and not is_link(root) and not is_link(root / "imports"):
        for name in imports(old) - imports(new):
            shutil.rmtree(root / "imports" / name, ignore_errors=True)


def capture(state: Selection, root, instance, entry, key, catalog, manual=False):
    # Register the unpublished directory inside the same worker as creation.
    # Even if its awaiting request was cancelled, cleanup can now find it.
    state.pins[key] = inventory.capture(root, instance, entry, key, catalog)
    if manual:
        pin = state.pins[key]
        pin.development_digest = inventory.development_digest(key, Path(pin.path))


def authorize(h, catalog, state):
    require(catalog.error in (None, "VERSION_UNSUPPORTED"), "VERSION_STORAGE", 503)
    for k, f in state.history.current.files.items():
        require((k, f.package.version) not in catalog.denied, "VERSION_REVOKED", 503)
        require(
            md.semver(f.app_from) <= md.semver(catalog.app) < md.semver(f.app_until),
            "VERSION_DATA",
            503,
        )
    for k, pin in state.pins.items():
        require((k, pin.version) not in catalog.denied, "VERSION_REVOKED", 503)


def payload(root, component, file):
    entry = storage.entry(root, component, file.directory)
    yield entry, file.package.entry
    if file.package.wheel:
        for name, digest in file.package.wheel.helpers.items():
            yield entry.parent / name, digest


def seal(root, files):
    """Only freshly unpacked system-owned binaries. Never chmod a host file."""
    if os.name != "posix":
        return
    for component, file in files.items():
        for path, _ in payload(root, component, file):
            inventory.checked_tree(root, path)
            info = inventory.regular(path)
            require(info.st_uid == os.getuid(), BAD, 503)
            with inventory.read_file(path, inventory.stamp(info)) as stream:
                os.fchmod(stream.fileno(), 0o500 if info.st_mode & 0o111 else 0o400)


def checked_components(root, instance, catalog, state):
    paths = {}
    for k, f in state.history.current.files.items():
        require(
            f.directory != "legacy"
            and (root / "releases" / f.directory / "receipt.json").is_file(),
            BAD,
            503,
        )
        paths[k] = storage.entry(root, k, f.directory)
        for path, expected in payload(root, k, f):
            inventory.checked_tree(root, path)
            require(inventory.digest(path, snapshot=True) == expected, BAD, 503)
    for k, pin in state.pins.items():
        paths[k] = inventory.validate_pin(root, instance, k, pin, catalog)
    return paths


def checked_paths(root, instance, catalog, h, state: Selection):
    require(need_node(state) == bool(state.node), BAD, 503)
    if not state.node:
        return checked_components(root, instance, catalog, state), None
    # The runtime and the application have independent pins. Hash both for
    # every invocation. Join the one additional reader even on failure so
    # maintenance cannot retire its snapshot before verification has stopped.
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="runtime-check") as pool:
        if state.node == dependency.APPROVED:
            require(
                BUILTINS.require(h).program.paired
                or BUILTINS.require(h).program.script,
                BAD,
                503,
            )
            node = pool.submit(dependency.verify, root)
        else:
            node = pool.submit(
                inventory.validate_pin, root, instance, "node", state.node, catalog
            )
        paths = checked_components(root, instance, catalog, state)
        return paths, node.result()


def assemble(root: Path, instance: Path, catalog, h, state: Selection):
    require(not any(is_link(p) for p in [root, root.parent]), BAD, 503)
    plan = plans(h, catalog, root, state)
    combo = state.history.current
    require(
        plan.installed() == combo and plan.active.keys() <= bundled(h),
        BAD,
        503,
    )
    paths, node = checked_paths(root, instance, catalog, h, state)
    main = primary(h)
    if main not in paths:
        return None
    deps = ()
    script = None
    executable = paths[main]
    if BUILTINS.require(h).program.script:
        if node:
            script = executable / "lib/bin.js"
            deps = (executable,)
            executable = node
        elif main in combo.files:
            wheel = combo.files[main].package.wheel
            require(wheel, BAD, 503)
            assert wheel is not None
            deps = tuple(executable.parent / name for name in wheel.helpers)
    fingerprint = md.digest(
        [
            h,
            {k: [v.identity, v.version] for k, v in plan.active.items()},
            state.node.digest if state.node else None,
        ]
    )

    def entry_digest(key):
        if key in state.pins:
            return state.pins[key].digest
        if key in combo.files:
            return combo.files[key].package.entry
        return None

    return Program(
        h,
        executable,
        acp=paths.get("adapter"),
        node=node,
        fingerprint=fingerprint,
        version=plan.active[main].version,
        source=plan.active[main].source,
        acp_version=plan.active["adapter"].version if "adapter" in paths else None,
        dependencies=deps,
        script=script,
        artifact_digest=entry_digest(main),
        runtime_digest=state.node.digest if state.node else None,
        adapter_digest=entry_digest("adapter"),
        wheel_package=combo.files[main].package
        if main in combo.files and combo.files[main].package.wheel
        else None,
    )


async def resolve(
    root, instance, catalog, h, state: Selection, *, probe=None, install=False
):
    authorize(h, catalog, state)
    await storage.verify_files(root, catalog, state.history.current.files)
    p = await file_io(assemble, root, instance, catalog, h, state)
    if install and p:
        require(probe is not None, "PROGRAM_INCOMPATIBLE", 503)
        assert probe is not None
        async with asyncio.timeout(40):
            version = await probe(p)
        require(
            observed_versions.valid(version),
            "PROGRAM_INCOMPATIBLE",
            422,
        )
        require(not p.version or p.version == version, "INSTALL_VERSION_MISMATCH", 422)
        if primary(h) in state.pins:
            state.pins[primary(h)].version = version
        await storage.verify_files(root, catalog, state.history.current.files)
        p = await file_io(assemble, root, instance, catalog, h, state)
    authorize(h, catalog, state)
    if (
        p
        and BUILTINS.require(h).program.paired
        and not p.acp
        and not state.fingerprint
        and not install
    ):
        # On restart a detached CLI has no active fingerprint. Its remaining
        # bytes have still been checked above. Activation requires a new pair.
        return None
    if install:
        state.fingerprint = p.fingerprint if p else None
    require(state.fingerprint == (p.fingerprint if p else None), "PROGRAM_CHANGED")
    if p and BUILTINS.require(h).program.paired and not p.acp:
        return None
    return p
