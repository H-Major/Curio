"""Read-only settings summaries. Never feed cached rows to a provider or a grant."""

import json
from contextlib import suppress

from pydantic import ValidationError

import contracts as c
from personal_connections.native import Listing


def project(runtime, entry, manifest):
    gateway = runtime.gateway
    native = gateway.connections.native
    owner = runtime.handle.owner
    library = runtime.handle.library_id
    h = entry["harness_id"]
    active = native.active(owner)
    cache = native.listings
    program = gateway.connections.programs.get(h)
    fingerprint = (
        program.fingerprint if program else gateway.programs.selection[h].fingerprint
    )
    binding = json.dumps(
        ["accounts-only", manifest.revision, native.mode.revision, active, fingerprint]
    )
    key = (h, owner, library, binding)
    summary = None
    if program and getattr(program, "version", None):
        summary = c.ProgramPreview(
            version=program.version, source=program.source, desktop=program.electron
        )
    preview = c.HarnessPreview(
        program=summary,
        connections=[
            c.ConnectionPreview(
                alias=item.alias, enabled=item.enabled, needs_reauth=item.needs_reauth
            )
            for item in manifest.connections
            if item.purpose != "api_key"
        ],
    )
    # Only the first model page is needed, and only when startup is still
    # checking the same installation. Do not duplicate a live catalog on the wire.
    checking = (
        entry["personal_enabled"]
        and not entry["available"]
        and (
            entry["reason"] == "CATALOG_LOADING"
            or entry["reason"] in ("DISCONNECTED", "HARNESS_UNAVAILABLE")
            and owner in gateway.connections.refresh.boot
        )
    )
    if checking:
        if cached := cache.preview(*key):
            with suppress(ValidationError):
                previous = c.HarnessPreview.model_validate_json(cached)
                preview = previous
                if summary:
                    preview.program = summary
    else:
        rows = [
            c.ModelPreview.model_validate(
                {k: v for k, v in row.items() if k in c.ModelPreview.model_fields}
            )
            for row in entry["models"][:50]
        ]
        stored = preview.model_copy(update={"models": rows, "native": []})
        cache.save_preview(*key, stored.model_dump_json())
    if active and (saved := cache.read(h, owner, library, native.mode.revision)):
        with suppress(ValidationError):
            preview.native = [
                c.NativePreview(alias=item.alias, state=item.state, models=item.models)
                for item in Listing.model_validate_json(saved).items
                if not item.api_key
            ]
    return preview
