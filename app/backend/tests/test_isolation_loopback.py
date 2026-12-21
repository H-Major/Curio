"""OAuth response validation on an ephemeral, local-only port."""

import asyncio
from types import SimpleNamespace

import httpx
import pytest

from db import Fault
from identity.security import token
from isolation.codex.authorization import AUTH
from isolation.loopback import Callback


@pytest.mark.parametrize("outcome", ["code", "error", "legacy", "other_provider"])
async def test_callback_issuer_is_pinned_per_provider(outcome):
    codex = outcome != "other_provider"
    callback = Callback(
        SimpleNamespace(remote=False, authorize=lambda: None),
        "/auth/callback" if codex else "/oauth/callback",
        allow_scope=codex,
        expected_issuer=AUTH if codex else None,
    )
    state, code = token(), token()
    params = {"state": state}
    if codex:
        params["scope"] = "openid profile"
    if outcome == "error":
        params.update(error="access_denied", error_description="synthetic")
    else:
        params["code"] = code
    url = await callback.bind()
    waiting = asyncio.create_task(callback.wait(state))
    try:
        async with httpx.AsyncClient(trust_env=False) as browser:
            rejected = [
                {"iss": ""},
                {"iss": AUTH + "/"},
                {"iss": [AUTH, AUTH]},
                {"iss": AUTH, "state": token()},
                {"iss": AUTH, "redirect_uri": "https://other.invalid"},
            ]
            if not codex:
                rejected.append({"iss": AUTH})
            for bad in rejected:
                response = await browser.get(url, params=params | bad)
                assert response.status_code == 400 and not waiting.done()
            if codex and outcome != "legacy":
                params["iss"] = AUTH
            response = await browser.get(url, params=params)
            assert response.status_code == 200
            assert state not in response.text and code not in response.text
            if outcome == "error":
                with pytest.raises(Fault, match="LOGIN_REQUIRED"):
                    await waiting
            else:
                assert await waiting == code
    finally:
        waiting.cancel()
        await asyncio.gather(waiting, return_exceptions=True)
        await callback.close()
