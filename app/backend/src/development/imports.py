"""Match native project directories against bindings in the current library."""

import hashlib
from pathlib import Path

from contracts import Contract
from db import require, uid

from . import bindings, host


class Candidate(Contract):
    import_id: str
    path: str
    names: dict[str, str]
    named_by: list[str]


def identifier(identity):
    return hashlib.sha256(f"import:{identity}".encode()).hexdigest()


def bound(d):
    paths, ids = set(), set()
    for _, binding in bindings.entries(d):
        paths.add(Path(binding.path))
        ids.add(identifier(binding.identity))
    return paths, ids


def available(d, candidates):
    paths, ids = bound(d)
    return [
        item
        for item in candidates
        if item.import_id not in ids and Path(item.path) not in paths
    ]


def check(d, items):
    paths, ids = bound(d)
    for import_id, resolved in items:
        require(
            resolved and identifier(resolved.identity) == import_id, "DIRECTORY_CHANGED"
        )
        path = Path(resolved.path)
        require(path not in paths and import_id not in ids, "CATALOG_CONFLICT")
        paths.add(path)
        ids.add(import_id)


async def resolve_batch(items):
    paths = [item.working_directory for item in items]
    require(all(Path(path).is_absolute() for path in paths), "INVALID_PATH", 422)
    info = await host.call("candidates", paths=paths)
    require(all(path in info for path in paths), "DIRECTORY_CHANGED")
    return [bindings.Binding(id=uid(), **info[path]) for path in paths]


async def indexed(runtime):
    bindings.admin()
    entries = await runtime.gateway.programs.project_index.read()
    paths = list(dict.fromkeys(p for source in entries.values() for p in source))
    if not paths:
        return {}
    # Resolve as the development account in a single worker, including on Windows.
    info = await host.call("candidates", paths=paths)
    instance = runtime.gateway.auth.store.root.resolve()
    candidates = {}
    for harness, source in entries.items():
        for raw, name in source.items():
            if raw not in info:
                continue
            path, identity = info[raw]["path"], info[raw]["identity"]
            if (
                Path(path).is_relative_to(instance)
                or not Path(path).name
                or len(path) > 4096
            ):
                continue
            key = identifier(identity)
            if key not in candidates:
                candidates[key] = (
                    Candidate(import_id=key, path=path, names={}, named_by=[]),
                    info[raw],
                )
            item, _ = candidates[key]
            if name and harness not in item.named_by:
                item.named_by.append(harness)
            if harness not in item.names or name:
                item.names[harness] = name or Path(raw).name
    return candidates


async def discover(runtime):
    entries = await indexed(runtime)
    return await runtime.handle.db.read(available, [item for item, _ in entries.values()])


async def candidate_directory(runtime, import_id: str):
    # Resolve only from the current account's index. No client-supplied path.
    entries = await indexed(runtime)
    require(import_id in entries, "DIRECTORY_CHANGED")
    _, info = entries[import_id]
    binding = bindings.Binding(id=import_id, **info)
    await runtime.handle.db.read(check, [(import_id, binding)])
    return binding
