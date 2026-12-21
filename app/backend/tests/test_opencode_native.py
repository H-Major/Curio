"""Opt-in ACP catalog check with a loopback-only CLI.

Run with CURIOTREE_TEST_OPENCODE=/absolute/path/to/opencode. This never uses an
existing OpenCode profile or an external inference endpoint.
"""

import json
import os
import socket

import pytest
from db import uid

from opencode.models import PROVIDERS
from opencode.provider import OpenCodeAcpProvider

BINARY = os.getenv("CURIOTREE_TEST_OPENCODE")
pytestmark = pytest.mark.skipif(
    not BINARY, reason="Set CURIOTREE_TEST_OPENCODE for the real CLI"
)


@pytest.mark.parametrize("source", ["free", "console", *PROVIDERS])
async def test_native_offline_catalog(tmp_path, source):
    """Verify representative ACP options without spending quota or sending a prompt."""
    if {name for _, name in socket.if_nameindex()} != {"lo"}:
        pytest.skip("Run in a loopback-only network namespace for synthetic Key checks")
    service = OpenCodeAcpProvider(tmp_path)
    await service.detect(BINARY)
    key = None if source == "free" else "test-only-synthetic-secret"
    profile = {
        "id": uid(),
        "kind": "provider" if source in PROVIDERS else source,
        "provider": source if source in PROVIDERS else "opencode",
        "alias": source,
        "method": "key" if key else "anonymous",
        "lan_enabled": False,
    }
    c = service.connection(profile)
    try:
        c.configure()
        if key:
            await c.connect_key(key)
        await c.check()
        assert not key or key not in json.dumps(c.models)
        sources = {m["source"] for m in c.models.values()}
        if source == "free":
            assert sources == {"free"}
            assert all(m["billing"] == "free" for m in c.models.values())
        elif source == "console":
            assert {"go", "zen"} <= sources
        else:
            assert sources == {"provider"}
            assert all(
                m["native_id"].startswith(source + "/") for m in c.models.values()
            )
        client, sid = await c.open()
        checked = set()
        for m in c.models.values():
            for effort in [e["value"] for e in m["efforts"]] or [None]:
                if (m["source"], effort) not in checked:
                    await client.select(sid, m["native_id"], effort)
                    checked.add((m["source"], effort))
    finally:
        await c.dispose()
    assert not c.runtime.directory.exists()


@pytest.fixture(autouse=True)
def channels(monkeypatch):
    from native_loopback import install

    from opencode import runtime

    yield from install(monkeypatch, runtime)
