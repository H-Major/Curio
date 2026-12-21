"""Child process only. Build a completely independent registry for each test."""

import asyncio
import sys
from dataclasses import replace
from pathlib import Path

import pytest
from conftest import SAMPLE

from harness_plugins import registry


def main(mode, folder):
    specs = registry.BUILTINS.all()
    device = replace(
        registry.CODEX,
        id="sample",
        display_name="Sample",
        release=replace(registry.CODEX.release, catalog_id="sample", published=False),
        features=replace(registry.CODEX.features, meter="none", subscription=False),
        selection=lambda owner, cid, native: f"sample:{cid}:{native.id}",
    )
    entries = {
        "device": (device, *specs),
        "empty": (),
        "only": (SAMPLE,),
        "extend": (*specs, SAMPLE),
        "reverse": specs[::-1],
        "remove": tuple(s for s in specs if s.id != "codex"),
    }
    if mode.startswith("single-"):
        entries[mode] = (registry.BUILTINS.require(mode.removeprefix("single-")),)
    registry.BUILTINS = registry.Registry(entries[mode])
    from account_client import application
    from leased_client import Actor
    from test_identity_races import devices, initialize
    from test_runtime import V2, exercise

    import records
    from db import Settings, uid

    async def verify():
        if mode in ("only", "extend", "device"):
            with pytest.MonkeyPatch.context() as patch:
                await exercise(folder, patch, "sample")
            return
        codes = []
        app = application(
            folder,
            settings=Settings(data=folder / "state", provider="registered"),
            display_setup=codes.append,
        )
        async with app.router.lifespan_context(app), devices(app, 1) as (browser,):
            await initialize(browser, codes[0])
            actor = await Actor(app, browser).open()
            caps = await actor.get("/capabilities", headers=V2)
            assert list(actor.jobs.providers) == list(registry.BUILTINS.ids)
            assert [s["harness_id"] for s in caps["harnesses"]] == list(
                registry.BUILTINS.ids
            )
            old = await actor.get("/capabilities")
            assert old["harness_id"] == "codex" and not old["available"]
            if mode in ("empty", "remove"):

                def history(d):
                    tree = records.create(d, actor.project, "archive", "codex")
                    return d.value("select id from branches where tree_id=?", tree)

                branch = await actor.jobs.db.call(history)
                view = await actor.get(f"/branches/{branch}", headers=V2)
                assert view["harness_id"] == "codex"
                rejected = await actor.request(
                    "POST",
                    f"/branches/{branch}/questions",
                    {"question": "test", "tip_version_id": None, "harness_id": "codex"},
                    status=422,
                    headers=V2 | {"idempotency-key": uid()},
                )
                assert rejected["code"] == "HARNESS_UNAVAILABLE"
                assert not actor.jobs.jobs

    asyncio.run(verify())


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]))
