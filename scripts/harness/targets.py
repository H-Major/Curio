"""Resolve maintenance targets exclusively from the reviewed application registry."""

from dataclasses import dataclass
from pathlib import Path

from harness_plugins.registry import BUILTINS, Registry
from harness_versions import layout
from harness_versions import metadata as md

# Legacy no-selector invocations operate on the original shared catalog only.
SHARED = "catalog"


def members(catalog_id: str, directory: Registry = BUILTINS) -> tuple[str, ...]:
    return directory.matching(lambda spec: spec.release.catalog_id == catalog_id)


def group(ids: tuple[str, ...], directory: Registry = BUILTINS):
    keys = {directory.require(h).release.catalog_id for h in ids}
    if len(keys) != 1:
        raise ValueError("请按清单分开审核")
    return keys.pop()


def catalogs(directory: Registry = BUILTINS):
    return tuple(dict.fromkeys(spec.release.catalog_id for spec in directory.all()))


@dataclass(frozen=True)
class Catalog:
    id: str
    format: int
    published: bool

    @property
    def path(self) -> Path:
        return layout.catalog_path(self.id)

    @property
    def first(self) -> Path:
        # Persist the first approved signature, including between local approval
        # and committing the catalog. Its presence forbids a new bootstrap.
        return self.path.with_suffix(".first.json")

    @property
    def bootstrap(self):
        return (
            not self.published
            and not self.path.exists()
            and not self.first.exists()
            and not self.first.is_symlink()
            and not self.path.is_symlink()
        )

    def verify(self, data: bytes):
        return layout.verify(
            data, bytes.fromhex(md.PUBLIC.read_text().strip()), self.id, self.format
        )


def catalog(key: str, directory: Registry = BUILTINS):
    declarations = [s.release for s in directory.all() if s.release.catalog_id == key]
    if not declarations and key == SHARED:
        return Catalog(SHARED, 1, True)
    if not declarations:
        raise ValueError("未知清单")
    (version,) = {r.format for r in declarations}
    return Catalog(key, version, any(r.published for r in declarations))
