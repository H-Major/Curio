"""Explicit, single-Harness installation from its official release channel."""

import shutil
from contextlib import AsyncExitStack, ExitStack
from uuid import uuid4

import httpx

from db import Fault, file_io, require
from harness_plugins.registry import BUILTINS
from harness_versions import files, staging, storage, upstream, wheel
from harness_versions.models import Attempt, File, Installation
from private_files import write_private

from . import dependency, inventory, maintenance, selection
from .models import Selection


def extract(stream, folder, item):
    package = item.package
    if package.wheel:
        package = wheel.measured(stream, item)
        staging.unpack(
            stream, folder, files.Artifact(item.target, package, item.platform)
        )
    else:
        digest = staging.extract_entry(stream, folder, item)
        package = package.model_copy(update={"entry": digest})
    return File(
        upstream=True,
        directory=folder.name,
        package=package,
        data_format=1,
        app_from="0.0.0",
        app_until="1.0.0",
    )


async def download(root, catalog, key, progress, folder, check):
    async with httpx.AsyncClient(trust_env=False, timeout=20) as client:
        progress.cancellable = True
        try:
            package = await upstream.primary(client, key, catalog.platform)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in (404, 410):
                raise Fault("INSTALL_MISSING", 503) from None
            raise
        except (ValueError, TypeError, KeyError, AttributeError):
            raise Fault("INSTALL_INTEGRITY", 503) from None
        check()
        require((key, package.version) not in catalog.denied, "VERSION_REVOKED", 503)
        item = files.Artifact(key, package, catalog.platform)
        progress.total = item.size
        progress.attempt = 1
        progress.attempts.append(
            Attempt(versions={key: package.version}, total=item.size)
        )
        with ExitStack() as stack:
            _, stream = await staging.receive(
                root, item, [], client, stack, "official", progress, 0
            )
            progress.cancellable = False
            progress.stage = "installing"
            check()
            file = await file_io(extract, stream, folder, item)
    await file_io(
        write_private,
        folder / "receipt.json",
        storage.upstream_receipt(catalog, key, file),
    )
    await file_io(selection.seal, root, {key: file})
    return file


async def internal(service, plans, new, stack, progress):
    """Reuse Curio's verified adapter, otherwise take it from the signed catalog."""
    root, catalog, h = plans.root, plans.catalog, plans.harness
    for key in BUILTINS.require(h).program.internal:
        previous = plans.history.current.files.get(key)
        if previous:
            try:
                await storage.verify_files(root, catalog, {key: previous})
                new.history.current.files[key] = previous
                continue
            except inventory.IGNORED:
                pass
        choices = catalog.match(h)
        require(choices, "INSTALL_UNSUPPORTED", 503)
        installed = await stack.enter_async_context(
            staging.staged(
                root,
                catalog,
                choices[0],
                [key],
                plans.source,
                progress,
                retained=lambda: service.selection[h] is new,
            )
        )
        await file_io(selection.seal, root, installed)
        new.history.current.files.update(installed)
    if selection.need_node(new):
        require(
            await file_io(dependency.ensure, root, service.instance),
            dependency.REQUIRED,
            503,
        )
        new.node = dependency.pin()


async def install(service, scope, plans, progress: Installation, revision):
    root, catalog, h = plans.root, plans.catalog, plans.harness
    key = selection.primary(h)
    new = Selection(source=plans.source)

    def check():
        maintenance.check(service.auth, scope)
        catalog.ensure(revision)
        require(not service.closed and service.needs_install(h), "VERSION_CHANGED")

    files.private_dir(root / "releases")
    folder = root / "releases" / uuid4().hex
    try:
        async with AsyncExitStack() as stack:
            new.history.current.files[key] = await download(
                root, catalog, key, progress, folder, check
            )
            check()
            await internal(service, plans, new, stack, progress)
            check()
            progress.stage = "checking"
            await service.publish(
                scope, h, new, "program.install", revision, progress, stack
            )
            progress.stage = "completed"
    finally:
        if service.selection[h] is not new:
            await file_io(shutil.rmtree, folder, True)
