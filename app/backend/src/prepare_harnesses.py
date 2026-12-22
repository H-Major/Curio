"""Offline verification of bundled recommendations. Does not probe this host."""

import sys
import time

from account_programs.qualification import (
    BUILTIN_ABI,
    NODE_22_22_2,
    QUALIFIED,
    qualified_wheel,
    requirements,
)
from db import Fault
from harness_plugins.registry import BUILTINS
from harness_versions import layout
from harness_versions import metadata as md
from isolation.platforms.catalog import BUILDS


def read_catalog(release):
    with md.PUBLIC.open("rb") as stream:
        raw = stream.read(129)
        if len(raw) > 128:
            raise ValueError("invalid root key")
        key = bytes.fromhex(raw.decode("ascii").strip())
    with layout.catalog_path(release.catalog_id).open("rb") as stream:
        return layout.verify(
            stream.read(md.MAX_SIZE + 1), key, release.catalog_id, release.format
        )


def recommendation(envelope: md.Envelope, harness: str, platform: str):
    app = md.application()
    revoked = envelope.signed.denied()
    return next(
        (
            release
            for release in envelope.signed.releases
            if release.harness == harness
            and release.platform == platform
            and release.supports(app)
            and not any(
                (key, package.version) in revoked
                for key, package in release.components().items()
            )
        ),
        None,
    )


def qualified(release: md.Release, node_digest=NODE_22_22_2):
    """Never infer host readiness from a matching package format."""
    hosts = {name for name, build in BUILDS.items() if build.package == release.platform}
    if not hosts or requirements(release.harness) != BUILTIN_ABI:
        return False
    cli, acp = release.program, release.adapter
    if cli.wheel:
        from isolation.process import machine

        host = machine()
        return host in hosts and qualified_wheel(release.harness, cli, host)
    candidate = (
        cli.version,
        cli.entry,
        node_digest if acp else None,
        acp.version if acp else None,
        acp.entry if acp else None,
    )
    return all(
        any(
            table.get(release.harness) == candidate for table in QUALIFIED.get(host, ())
        )
        for host in hosts
    )


def preflight(registry=BUILTINS):
    """One read per signed catalog. Missing optional packages never block setup."""
    catalogs = {}
    failed = False
    now = int(time.time())
    print("Metadata only. No programs installed or probed.")
    for spec in registry.all():
        key = spec.release.catalog_id
        if key not in catalogs:
            try:
                envelope = read_catalog(spec.release)
                catalogs[key] = (
                    envelope
                    if envelope.current(now)
                    else "catalog expired or not yet valid"
                )
            except FileNotFoundError:
                catalogs[key] = (
                    "no signed catalog"
                    if not spec.release.published
                    else "missing bundled catalog"
                )
            except (Fault, OSError, ValueError, KeyError, TypeError, RecursionError):
                catalogs[key] = "invalid catalog or root key"
        item = catalogs[key]
        if isinstance(item, str):
            print(f"  -> {spec.id}: {item}")
            failed |= item != "no signed catalog"
            continue
        platforms = sorted(
            {r.platform for r in item.signed.releases if r.harness == spec.id}
        )
        if not platforms:
            print(f"  -> {spec.id}: no approved packages")
        groups = {}
        for platform in platforms:
            release = recommendation(item, spec.id, platform)
            if release:
                versions = ", ".join(
                    f"{k} {v.version}" for k, v in release.components().items()
                )
                message = versions + (
                    " (qualified)" if qualified(release) else " (not qualified)"
                )
            else:
                message = "no approved package"
            groups.setdefault(message, []).append(platform)
        for message, platforms in groups.items():
            print(f"  -> {spec.id}: {message} [{', '.join(platforms)}]")
    return int(failed)


if __name__ == "__main__":
    sys.exit(preflight())
