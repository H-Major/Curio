"""Codex CLI and ACP have separate npm releases but one executable identity."""

import asyncio
import json
from functools import partial
from typing import TYPE_CHECKING

from ..releases import AcceptanceSource, ComponentSource, stable

if TYPE_CHECKING:
    from harness_versions import metadata as md

CLI_PACKAGE = "@openai/codex"
ACP_PACKAGE = "@agentclientprotocol/codex-acp"


async def latest(package, source):
    data = await source.registry.metadata(
        source.client, source.registry.NPM + package + "/latest"
    )
    if data["name"] != package:
        raise ValueError("wrong npm package")
    return stable(data["version"])


async def resolve(source, version, adapter):
    if version is None:
        versions = await source.registry.latest(source.client, source.spec.id)
    else:
        versions = {"cli": version, "adapter": adapter or await ACP.latest(source)}
    return versions, None


def desktop_locations():
    from codex_programs import discovery

    # Query the current user's registered package, never walk WindowsApps.
    yield from asyncio.run(discovery.desktops())


def relocated_cli(path):
    from codex_programs.discovery import store_package

    package = store_package(path)
    if package:
        for folder in desktop_locations():
            if folder != package and folder.name == package.name:
                candidate = folder / path.relative_to(package)
                if store_package(candidate) == folder:
                    return candidate
    return None


def in_desktop(path):
    from codex_programs.discovery import bundled_cli

    if bundled_cli(path):
        return True
    folder = path.parent
    if folder.name == "bin":
        folder = folder.parent
    return folder.name.lower() == "resources" and path.name in ("codex", "codex.exe")


def verify_desktop(path):
    import sys

    from codex_programs import discovery

    if sys.platform in ("win32", "darwin") and in_desktop(path):
        asyncio.run(discovery.verify_desktop(path))


def cli_locations():
    from contextlib import suppress

    from codex_programs import discovery
    from db import Fault

    errors = (OSError, ValueError, RuntimeError, Fault)
    for entry in discovery.cli_locations():
        with suppress(*errors):
            yield discovery.resolve(entry, "cli")
    with suppress(*errors):
        for folder in desktop_locations():
            with suppress(*errors):
                path = discovery.resolve(folder, "cli")
                verify_desktop(path)
                yield path


def adapter_locations():
    from codex_programs import discovery, paths

    for folder in paths.search_dirs():
        yield folder / "codex-acp"
    for folder in (discovery.LEGACY, discovery.EXPERIMENT):
        yield folder / discovery.NPM_ADAPTER


async def observe_cli(path, catalog):
    from account_programs.models import Program
    from isolation.probe import probe_program

    # This probe works even on a machine with no adapter.
    return await probe_program(Program("codex", path))


async def observe_adapter(path, catalog):
    from account_programs import inventory
    from db import file_io

    def version():
        if path.suffix != ".js":
            raise ValueError("expected npm adapter entry")
        sha = inventory.digest(path)
        if known := inventory.adapter_version(catalog, sha):
            return known
        # An independently updated npm package may predate Curio's catalog.
        # The joint probe verifies the version actually returned by ACP.
        if path.parts[-2:] != ("dist", "index.js"):
            raise ValueError("unknown adapter layout")
        manifest = path.parents[1] / "package.json"
        info = inventory.regular(manifest)
        with inventory.read_file(manifest, inventory.stamp(info)) as stream:
            data = json.loads(stream.read(131072))
        if data["name"] != ACP_PACKAGE:
            raise ValueError("wrong npm package")
        return stable(data["version"])

    return await file_io(version)


async def download(component, source, version):
    """Download only the requested artifact, with no mirror audit or sibling fetch."""
    from harness_versions import files, storage

    registry = source.registry
    package = await registry.npm(source.client, component, source.platform, version)
    artifact = files.Artifact(component, package, source.platform)
    archive = await registry.retrieve(source.client, source.folder, artifact)
    folder = source.folder / (artifact.key + ".files")
    await asyncio.to_thread(registry.extract, archive, folder, artifact)
    return storage.executable(folder, component)


def assemble(folder, versions, entries):
    from account_programs import inventory
    from account_programs.dependency import required_runtime
    from account_programs.models import Program

    runtime = required_runtime()
    checksum = runtime.digest
    node = folder / runtime.filename
    inventory.copied(inventory.node(), node)
    if inventory.digest(node, snapshot=True) != checksum:
        raise ValueError("unexpected runner runtime")
    return Program(
        "codex",
        entries["cli"],
        acp=entries["adapter"],
        node=node,
        version=versions["cli"],
        acp_version=versions["adapter"],
        artifact_digest=inventory.digest(entries["cli"], snapshot=True),
        adapter_digest=inventory.digest(entries["adapter"], snapshot=True),
        runtime_digest=checksum,
    )


async def install_package(component, platform, version, entry) -> "md.Package":
    """Joint reports pin the executable; resolve only its exact npm archive."""
    import re

    import httpx

    from harness_versions import files
    from harness_versions import metadata as md
    from harness_versions.catalog import fetch

    path = files.registry_path(component, platform, stable(version))
    name, filename = path.split("/-/")
    tag = filename.removeprefix(name.split("/")[-1] + "-").removesuffix(".tgz")
    base = "https://registry.npmjs.org/"
    info = md.strict_json(await fetch(base + name + "/" + tag))
    integrity = info["dist"]["integrity"]
    if (
        info["name"] != name
        or info["version"] != tag
        or not integrity.startswith("sha512-")
    ):
        raise ValueError("unexpected npm release")
    async with (
        httpx.AsyncClient(trust_env=False, timeout=15) as client,
        client.stream(
            "GET",
            base + path,
            headers={"Range": "bytes=0-0", "Accept-Encoding": "identity"},
        ) as response,
    ):
        response.raise_for_status()
        match = re.fullmatch(
            r"bytes 0-0/([0-9]+)", response.headers.get("content-range", "")
        )
        size = int(match[1]) if match else int(response.headers["content-length"])
    return md.Package(
        origin="npm",
        version=version,
        size=size,
        checksum=integrity[7:],
        entry=entry,
        mirror=False,
    )


CLI = ComponentSource(
    "Codex CLI",
    "codex",
    cli_locations,
    observe_cli,
    partial(latest, CLI_PACKAGE),
    partial(download, "cli"),
    install_package=partial(install_package, "cli"),
)
ACP = ComponentSource(
    "Codex ACP",
    "index.js",
    adapter_locations,
    observe_adapter,
    partial(latest, ACP_PACKAGE),
    partial(download, "adapter"),
    install_package=partial(install_package, "adapter"),
)
SOURCE = AcceptanceSource(resolve, assemble=assemble)
