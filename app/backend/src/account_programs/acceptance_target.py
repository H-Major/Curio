"""Look up a local release for acceptance without changing the selected program."""

from pathlib import Path
from tempfile import TemporaryDirectory

from db import file_io, require
from harness_plugins.registry import BUILTINS

from . import inventory, maintenance, selection
from .compatibility import interval
from .models import Selection


def same_version(spec, observed, requested):
    if observed == requested:
        return True
    source = spec.release.acceptance
    if not source:
        return False
    try:
        return source.canonical(observed) == source.canonical(requested)
    except ValueError:
        return False


def in_range(ledger, h, host, version, adapter, program):
    plugin = BUILTINS.require(h).release.acceptance
    if not plugin:
        return False
    if program:
        key, sources, reason = ledger.decision(program)
        if not key or reason in (
            "revoked",
            "expired",
            "resume_required",
            "reconciling",
        ):
            return False
        if any(s != "native" for s in sources) or (
            key in ledger.tested and ledger.tested[key][1] > ledger.now
        ):
            return True
        bounds = interval(ledger, h, host, program, confirmed=True)
        return bool(bounds and bounds.covered)
    bounds = interval(ledger, h, host, adapter=adapter)
    if not bounds:
        return False
    value = plugin.order(version)
    lo, hi = plugin.order(bounds.lower), plugin.order(bounds.upper)
    return value is not None and lo is not None and hi is not None and lo <= value <= hi


async def find(programs, h, version, adapter, stack, actor):
    spec = BUILTINS.require(h)

    def matches(p):
        return (
            p
            and same_version(spec, p.version, version)
            and (not adapter or p.acp_version == adapter)
        )

    selected = programs.current.get(h)
    if matches(selected):
        verified = await programs.verify(h)
        require(verified == selected, "PROGRAM_CHANGED")
        return verified
    catalog = programs.catalog[h]
    found = await file_io(
        inventory.discover, h, programs.instance, catalog, "acceptance"
    )
    candidates = {c.path for c in found if c.component == spec.program.entry}
    if pin := programs.selection[h].pins.get(spec.program.entry):
        candidates.add(pin.path)
    for entry in sorted(candidates):
        maintenance.check(programs.auth, actor)
        state = Selection()
        tmp = TemporaryDirectory(prefix="curio-accept-")
        stack.push_async_callback(file_io, tmp.cleanup)
        root = Path(tmp.name) / h
        root.mkdir(mode=0o700)
        try:
            await file_io(
                selection.capture,
                state,
                root,
                programs.instance,
                Path(entry),
                spec.program.entry,
                catalog,
            )
            await file_io(
                selection.runtime, state, root, programs.instance, catalog, True
            )
            state.history.current = selection.plans(h, catalog, root, state).installed()
            candidate = await selection.resolve(
                root,
                programs.instance,
                catalog,
                h,
                state,
                probe=programs.probe,
                install=True,
            )
            if matches(candidate):
                return candidate
        except (TimeoutError, *inventory.IGNORED):
            pass
        await file_io(tmp.cleanup)
    return None
