"""MU-07. Two personal dsh sites, one reviewed executable, synthetic upstream."""

import asyncio
import hashlib
import json
import secrets
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

import httpx
import pytest
from check_account_dsh import PAGE, ask, done, enable, revision
from check_isolated_dsh import Synthetic, sse
from leased_client import isolated_owners

from isolation import egress
from isolation.dsh import account

FINISH = PAGE + "/login/complete"


class Subscriber(Synthetic):
    def __init__(self, label, amount):
        super().__init__()
        self.label = label
        self.amount = amount
        self.marker = secrets.token_hex(10)
        self.subject = secrets.token_hex(16)
        self.address = f"{label}-subscriber@example.invalid"
        self.url = f"{account.PLATFORM}/dsh/authorize?attempt={label}"
        self.mask = f"{label}***id"
        self.prompts = []

    def auth_request(self, msg):
        data: dict = super().auth_request(msg)
        if msg.path == account.INIT:
            data.update(authorize_url=self.url, authorize_id=self.label)
        elif msg.path == account.WHO:
            data.update(id=self.subject, email=self.address)
        elif msg.path == account.BALANCE:
            data["normal_wallets"][0]["balance"] = self.amount
        return data

    @property
    def callback_data(self):
        assert self.auth
        uri = urlsplit(self.auth["redirect_uri"])
        assert (
            uri.scheme == "http"
            and uri.hostname == "127.0.0.1"
            and uri.port
            and uri.path == account.CALLBACK
            and not uri.query
        )
        return self.auth

    async def reject_other(self, other):
        target = self.callback_data
        source = other.callback_data
        for field in ("redirect_uri", "state", "code_challenge"):
            assert target[field] != source[field]
        async with httpx.AsyncClient(trust_env=False) as client:
            r = await client.get(
                target["redirect_uri"],
                params={"state": source["state"], "code": other.code},
            )
            assert r.status_code == 400 and r.headers["cache-control"] == "no-store"
        assert account.EXCHANGE not in self.used


async def activate(actor, password):
    response = await actor.device.send("/auth/reauth", {"password": password})
    assert response.status_code == 200
    actor.view = actor.device.view = response.json()
    assert actor.id == actor.view["user"]["id"]
    page = await actor.get(PAGE)
    if not page["enabled"]:
        page = await actor.request(
            "PATCH", PAGE + "/activation", {"enabled": True}, headers=revision(page)
        )
    return page


async def pending(actor, site, password):
    page = await activate(actor, password)
    assert page["login_supported"] and not page["connections"]
    start = await actor.request(
        "POST", PAGE + "/login/start", {"alias": "同名订阅"}, headers=revision(page)
    )
    login_id = start["login"]["login_id"]
    async with asyncio.timeout(60):
        while True:
            page = await actor.get(PAGE + "?login_id=" + login_id)
            login = page["login"]
            assert not page["connections"] and login["state"] == "pending"
            if login["url"]:
                assert login["url"] == site.url
                return login_id
            await asyncio.sleep(0.25)


async def ready(actor, other, admin, site, login_id):
    query = PAGE + "?login_id=" + login_id
    async with asyncio.timeout(60):
        while True:
            page = await actor.get(query)
            login = page["login"]
            assert not page["connections"] and login["state"] in ("pending", "ready")
            if login["state"] == "ready":
                assert login["masked_identity"] == site.mask
                assert login["url"] is None
                break
            await asyncio.sleep(0.25)
    assert (await actor.get(PAGE))["login"] is None
    for outsider in (other, admin):
        await outsider.get(query, status=404)
        await outsider.request("POST", FINISH, {"login_id": login_id}, status=404)


async def confirm(actor, site, login_id):
    payload = {"login_id": login_id}
    page = await actor.request("POST", FINISH, payload)
    assert page["login"]["state"] == "complete"
    await actor.request("POST", FINISH, payload, status=409)
    (item,) = page["connections"]
    assert item["method"] == "oauth" and item["kind"] == "account"
    assert item["masked_identity"] == site.mask
    assert (
        item["balance"]["currency"] == "USD"
        and item["balance"]["amount"] == site.amount
    )
    vault = actor.app.state.gateway.tasks.vault(actor.jobs)
    (stored,) = vault.list("dsh").connections
    assert (
        stored.identity == hashlib.sha256(("dsh:" + site.subject).encode()).hexdigest()
    )
    assert stored.connection_id == item["id"]
    caps = await actor.get("/capabilities")
    for secret in (site.address, site.grant, site.code, site.subject):
        assert secret not in json.dumps([page, caps])
    return item, await choose(actor, item, caps)


async def choose(actor, item, caps):
    harness = next(row for row in caps["harnesses"] if row["harness_id"] == "dsh")
    model = harness["models"][0]
    assert model["connection_id"] == item["id"]
    combo = {
        "model": model["id"],
        "effort": next((e["value"] for e in model["efforts"]), None),
    }
    await actor.patch_settings({"search_enabled": False, "harness_preferences": {"dsh":{"default":combo}}},
    )
    return combo


@asynccontextmanager
async def setup(tmp_path, monkeypatch):
    keys = tmp_path / "keys"
    keys.mkdir(mode=0o700)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("CURIO_VAULT_KEY_FILE", str(keys / "master.json"))
    passwords = (secrets.token_urlsafe(30), secrets.token_urlsafe(30))
    async with isolated_owners(tmp_path, monkeypatch, passwords) as actors:
        yield *actors, passwords


async def test_two_independent_subscriptions_and_loopback_callbacks(
    tmp_path, monkeypatch
):
    async with setup(tmp_path, monkeypatch) as (admin, a, b, passwords):
        x, y = Subscriber("a", "0.23"), Subscriber("b", "0.46")
        sites = {a.id: x, b.id: y}
        both = asyncio.Event()

        @asynccontextmanager
        async def upstream(ctx, route, method, msg):
            ctx.authorize()
            site = sites[ctx.owner]
            assert route.upstream in (account.PLATFORM, account.API)
            async with site.exchange(ctx, route, method, msg) as response:
                if route.upstream == account.PLATFORM or msg.path == "/models":
                    yield response
                    return
                assert msg.path == "/anthropic/v1/messages"
                site.prompts.append(json.dumps(json.loads(msg.body)["messages"]))
                if x.prompts and y.prompts:
                    both.set()
                await asyncio.wait_for(both.wait(), 55)
                ctx.authorize()
                yield sse(json.loads(msg.body)["model"], True, "REPLY-" + site.marker)

        monkeypatch.setattr(egress, "exchange", upstream)
        await enable(admin)
        await enable(b)
        left, right = await asyncio.gather(
            pending(a, x, passwords[0]), pending(b, y, passwords[1])
        )
        assert left != right
        await asyncio.gather(x.reject_other(y), y.reject_other(x))
        await asyncio.gather(x.callback(), y.callback())
        await asyncio.gather(ready(a, b, admin, x, left), ready(b, a, admin, y, right))
        (item_a, combo_a), (item_b, combo_b) = await asyncio.gather(
            confirm(a, x, left), confirm(b, y, right)
        )
        await exercise(admin, a, b, x, y, item_a, item_b, combo_a, combo_b)
        for site in sites.values():
            assert (
                site.used.count(account.EXCHANGE) == site.used.count(account.INIT) == 1
            )
        for path in tmp_path.glob("**/state/users/**/*"):
            if path.is_file():
                blob = path.read_bytes()
                assert not any(
                    s.encode() in blob
                    for site in sites.values()
                    for s in (site.address, site.grant, site.code, site.subject)
                )


async def exercise(admin, a, b, x, y, item_a, item_b, combo_a, combo_b):
    assert item_a["id"] != item_b["id"] and combo_a != combo_b
    assert item_a["id"] not in json.dumps(await b.get(PAGE))
    assert item_b["id"] not in json.dumps(await admin.get(PAGE))
    ra, rb = await asyncio.gather(
        ask(a, combo_a, "PROMPT-" + x.marker), ask(b, combo_b, "PROMPT-" + y.marker)
    )
    runs = await asyncio.gather(done(a, ra), done(b, rb))
    for site, other, run in [(x, y, runs[0]), (y, x, runs[1])]:
        assert run["status"] == "completed", run.get("error_code")
        assert "REPLY-" + site.marker in run["text"] and other.marker not in run["text"]
        assert len(site.prompts) == 1 and "PROMPT-" + site.marker in site.prompts[0]
        assert other.marker not in site.prompts[0]
    remove = PAGE + "/connections/" + item_a["id"]
    await b.request("DELETE", remove, headers=revision(item_a), status=404)
    await a.request("DELETE", remove, headers=revision(item_a))
    assert not (await a.get(PAGE))["connections"]
    assert (await b.get(PAGE))["connections"] == [item_b]


CUSTOM = "https://api.example.org"


async def custom(actor, password, site, target, protocol, keyed):
    page = await activate(actor, password)
    assert page["key_supported"] and not page["connections"]
    body = {
        "kind": "custom",
        "alias": "同名端点",
        "protocol": protocol,
        "models": [{"id": "test"}],
        "endpoint_id": target,
    }
    if keyed:
        body["key"] = site.secret
    saved = await actor.request(
        "POST", PAGE + "/connections", body, headers=revision(page)
    )
    (item,) = saved["connections"]
    assert item["method"] == ("api_key" if keyed else "anonymous")
    assert item["endpoint_id"] == target and item["protocol"] == protocol
    caps = await actor.get("/capabilities")
    assert site.secret not in json.dumps([saved, caps])
    return item, await choose(actor, item, caps)


@pytest.mark.parametrize("protocol", ["openai_chat", "anthropic_messages"])
async def test_custom_shared_destination_keyed_and_anonymous(
    protocol, tmp_path, monkeypatch
):
    async def resolve(host, port):
        assert (host, port) == ("api.example.org", 443)
        return ["203.0.113.42"]

    monkeypatch.setattr("identity.policy.resolve_public", resolve)
    async with setup(tmp_path, monkeypatch) as (admin, a, b, passwords):
        route = "/admin/endpoints"
        targets = {}
        for owner in (admin, b):
            result = await owner.request(
                "POST",
                route,
                {"harness_id": "dsh", "base_url": CUSTOM},
                headers=revision(await owner.get(route)),
                status=201,
            )
            (endpoint,) = result["items"]
            targets[owner.id] = endpoint["id"]
        await enable(admin)
        await enable(b)
        x, y = Subscriber("a", "0"), Subscriber("b", "0")
        sites = {a.id: x, b.id: y}
        anthropic = protocol == "anthropic_messages"
        both = asyncio.Event()

        @asynccontextmanager
        async def upstream(ctx, service, method, msg):
            ctx.authorize()
            site = sites[ctx.owner]
            assert service.upstream == CUSTOM and method == "POST"
            assert ctx.profile.endpoint_id == targets[ctx.owner]
            assert ctx.profile.protocol == protocol
            assert msg.path in (
                ("/v1/messages", "/v1/messages?beta=true")
                if anthropic
                else ("/chat/completions",)
            )
            # An anonymous account must not inherit the other user's key or
            # any official subscription headers from the shared installation.
            assert not {"x-dsh-auth-token", "cookie"} & msg.headers.keys()
            assert all(
                other.secret.encode() not in msg.body for other in sites.values()
            )
            if site is y:
                assert not {"x-api-key", "authorization"} & msg.headers.keys()
            else:
                assert ("x-api-key" if anthropic else "authorization") in msg.headers
                assert (
                    "authorization" if anthropic else "x-api-key"
                ) not in msg.headers
            async with site.exchange(ctx, service, method, msg):
                data = json.loads(msg.body)
                assert data["model"] == "test"
                site.prompts.append(json.dumps(data["messages"]))
                if x.prompts and y.prompts:
                    both.set()
                await asyncio.wait_for(both.wait(), 55)
                ctx.authorize()
                yield sse("test", anthropic, "REPLY-" + site.marker)

        monkeypatch.setattr(egress, "exchange", upstream)
        (item_a, combo_a), (item_b, combo_b) = await asyncio.gather(
            custom(a, passwords[0], x, targets[a.id], protocol, True),
            custom(b, passwords[1], y, targets[b.id], protocol, False),
        )
        await exercise(admin, a, b, x, y, item_a, item_b, combo_a, combo_b)
        for path in tmp_path.glob("**/state/users/**/*"):
            if path.is_file():
                assert x.secret.encode() not in path.read_bytes()


pytestmark = pytest.mark.usefixtures("managed_model_calls")
