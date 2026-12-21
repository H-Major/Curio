"""Static wire/catalog mapping for both offline tools and managed programs."""

from functools import lru_cache

from db import require
from harness_plugins.registry import BUILTINS

from . import metadata as md


def catalog_path(key: str):
    # Preserve the original path constants, including their test overrides.
    if key == "catalog":
        return md.EMBEDDED
    if key == "antigravity":
        return md.ANTIGRAVITY
    return md.EMBEDDED.with_name(key + ".json")


def verify(raw: bytes, root: bytes, key: str, version: int):
    envelope = md.verify(raw, root, antigravity=version == 2, dsh=version == 3)
    # A format may serve several catalogs. Retired IDs remain readable for
    # compatible clients, but can never be selected by Catalog.match().
    for release in envelope.signed.releases:
        spec = BUILTINS.get(release.harness)
        require(not spec or spec.release.catalog_id == key, "VERSION_INVALID", 503)
    for revoked in envelope.signed.revoked:
        known = owners(revoked.component)
        require(
            not known or any(spec.release.catalog_id == key for spec in known),
            "VERSION_INVALID",
            503,
        )
    return envelope


@lru_cache(maxsize=128)
def owners(component: str):
    return tuple(
        s
        for s in BUILTINS.all()
        if any(c.bundled and c.id == component for c in s.components)
    )


def profile(component: str):
    # A component-only operation must never resolve a conflict by ordering.
    profiles = {spec.release.profile for spec in owners(component)}
    require(len(profiles) == 1, "INSTALL_INTEGRITY", 503)
    return profiles.pop()
