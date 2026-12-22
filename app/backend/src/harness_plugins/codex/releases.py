"""Codex CLI and ACP have separate npm releases but one executable identity."""

import asyncio
import json
from functools import partial

from ..releases import AcceptanceSource, ComponentSource, stable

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


def cli_locations():
    from contextlib import suppress

    from codex_programs import discovery
    from db import Fault

    for entry in discovery.cli_locations():
        with suppress(OSError, ValueError, RuntimeError, Fault):
            yield discovery.resolve(entry, "cli")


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
        for release in catalog.known("codex"):
            if release.adapter and release.adapter.entry == sha:
                return release.adapter.version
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
    from account_programs.models import Program
    from account_programs.qualification import NODE_22_22_2

    node = folder / "node"
    inventory.copied(inventory.node(), node)
    if inventory.digest(node, snapshot=True) != NODE_22_22_2:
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
        runtime_digest=NODE_22_22_2,
    )


CLI = ComponentSource(
    "Codex CLI",
    "codex",
    cli_locations,
    observe_cli,
    partial(latest, CLI_PACKAGE),
    partial(download, "cli"),
)
ACP = ComponentSource(
    "Codex ACP",
    "index.js",
    adapter_locations,
    observe_adapter,
    partial(latest, ACP_PACKAGE),
    partial(download, "adapter"),
)
SOURCE = AcceptanceSource(resolve, assemble=assemble)
