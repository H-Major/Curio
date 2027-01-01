"""Match native project directories against bindings in the current library."""

import hashlib
from pathlib import Path

from contracts import Contract
from db import require

from . import bindings, host


class Candidate(Contract):
    import_id: str
    path: str
    names: dict[str, str]


def identifier(identity):
    return hashlib.sha256(f"import:{identity}".encode()).hexdigest()


def available(d, candidates):
    paths, ids = set(), set()
    for _, binding in bindings.entries(d):
        paths.add(Path(binding.path))
        ids.add(identifier(binding.identity))
    return [
        item
        for item in candidates
        if item.import_id not in ids and Path(item.path) not in paths
    ]


def check(d, import_id, resolved):
    require(
        resolved and identifier(resolved.identity) == import_id, "DIRECTORY_CHANGED"
    )
    require(
        all(
            item.identity != resolved.identity
            and Path(item.path) != Path(resolved.path)
            for _, item in bindings.entries(d)
        ),
        "CATALOG_CONFLICT",
    )


async def discover(runtime):
    bindings.admin()
    entries = await runtime.gateway.programs.project_index.read()
    paths = list(dict.fromkeys(p for source in entries.values() for p in source))
    if not paths:
        return []
    # Resolve as the development account in a single worker, including on Windows.
    info = await host.call("candidates", paths=paths)
    instance = runtime.gateway.auth.store.root.resolve()
    candidates = {}
    for harness, source in entries.items():
        for raw, name in source.items():
            if raw not in info:
                continue
            path, identity = info[raw]
            if (
                Path(path).is_relative_to(instance)
                or not Path(path).name
                or len(path) > 4096
            ):
                continue
            item = candidates.get(identity)
            if not item:
                item = candidates[identity] = Candidate(
                    import_id=identifier(identity), path=path, names={}
                )
            if harness not in item.names or name:
                item.names[harness] = name or Path(raw).name
    return await runtime.handle.db.read(available, list(candidates.values()))
