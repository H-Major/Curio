"""Optional setup needs only ACP, without discovering or installing either CLI."""

from db import Fault, require
from harness_versions import staging, storage
from harness_versions.models import Installation
from harness_versions.tasks import RETRY

from .discovery import discover
from .manager import Programs


async def prepare_adapter(programs: Programs):
    require(not programs.load_error, "PROGRAM_SETTINGS", 503)
    catalog = programs.catalog
    existing = (
        await discover(programs.root, programs.prefs, "adapter", catalog)
    ).selected
    if existing:
        require(
            ("adapter", existing.version) not in catalog.denied, "VERSION_REVOKED", 503
        )
        print("  -> Codex ACP ready (reused).")
        return
    require(not programs.prefs.adapter, "PROGRAM_CHANGED")
    if catalog.unavailable:
        await catalog.check("install")
    plans = programs.plans()
    choices = plans.candidates("adapter")
    require(choices, catalog.unavailable or "INSTALL_UNSUPPORTED", 503)
    for index, choice in enumerate(choices):
        release = choice.release
        assert release and release.adapter
        print(
            f"  -> Codex ACP {release.adapter.version} ({release.adapter.size} bytes)"
        )
        try:
            async with staging.staged(
                programs.root,
                catalog,
                release,
                ["adapter"],
                plans.source,
                Installation(target="adapter"),
            ) as selected:
                await storage.verify_files(programs.root, catalog, selected)
                # Preserve any independently installed CLI and its previous program.
                history = programs.prefs.history.model_copy(deep=True)
                history.current.files.update(selected)
                updated = programs.prefs.model_copy(
                    update={
                        "adapter_release": selected["adapter"].directory,
                        "history": history,
                    }
                )
                verified = await discover(programs.root, updated, "adapter", catalog)
                if verified.status.error in (
                    "INSTALL_INTEGRITY",
                    "INSTALL_VERSION_MISMATCH",
                ):
                    raise Fault(verified.status.error, 503)
                if verified.status.status == "incompatible":
                    raise Fault("INSTALL_INCOMPATIBLE", 503)
                require(
                    verified.selected
                    and verified.selected.managed == selected["adapter"],
                    "INSTALL_CHECK_FAILED",
                    503,
                )
                catalog.ensure(catalog.revision)
                programs.save(updated)
            print("  -> Codex ACP ready.")
            return
        except Fault as exc:
            if exc.code not in RETRY or index + 1 == len(choices):
                raise
            print(f"  -> {exc.code}. Trying the next approved adapter.")
