"""One OpenCode profile per account. Manage native auth and ACP under one identity."""

import asyncio
import hashlib
import time
from contextlib import suppress
from urllib.parse import urlsplit

import httpx

from db import Fault, now, require
from sandbox.policy import Plan

from .client import Client
from .models import WINDOWS, GoUsage, catalog
from .runtime import Manager, Runtime, configuration


class Connection:
    def __init__(self, runtime: Runtime, profile: dict):
        self.runtime = runtime
        self.profile = profile
        # Profiles saved before per-provider switches were all active.
        self.profile.setdefault("enabled", True)
        self.id = profile["id"]
        self.models = {}
        self.lock = asyncio.Lock()
        self.clients: dict[tuple[Plan, frozenset[str]], Client] = {}
        self.usage = GoUsage()
        self.poll_usage = (
            self.profile["kind"] == "console" and self.profile["method"] == "oauth"
        )
        self.next_usage = 0
        self.last_check = 0
        self.checked_at = None
        self.last_success = {}
        self.error = None
        self.last_call_error: str | None = None
        self.retired = False

    @property
    def enabled(self) -> bool:
        return self.profile["enabled"]

    def configure(self):
        self.runtime.write_config(configuration(self.profile))

    async def connect_key(self, key):
        async with Manager(self.runtime) as api:
            provider = self.profile["provider"]
            integration = await api.ready(provider)
            require(
                any(m["type"] == "key" for m in integration["methods"]),
                "OPENCODE_CONNECT",
                422,
            )
            await api.request(f"integration/{provider}/connect/key", {"key": key})
            if provider == "opencode":
                # The native API has two integration records for the same
                # workspace key.
                go = await api.ready("opencode-go")
                if any(m["type"] == "key" for m in go["methods"]):
                    await api.request(
                        "integration/opencode-go/connect/key", {"key": key}
                    )

    async def import_oauth(self, value: dict):
        # Create a new native identity only inside the empty, isolated profile.
        async with Manager(self.runtime) as api:
            provider = self.profile["provider"]
            integration = await api.ready(provider)
            require(
                any(m.get("id") == value["methodID"] for m in integration["methods"]),
                "OPENCODE_AUTH",
                422,
            )
            await api.request(
                "credential",
                {"integrationID": provider, "value": value, "activate": True},
            )

    def verify_identity(self, integration):
        accounts = integration.get("connections", [])
        method = self.profile["method"]
        if method == "anonymous":
            require(not accounts, "OPENCODE_AUTH", 503)
            return
        require(len(accounts) == 1, "OPENCODE_AUTH", 503)
        cred = accounts[0]
        require(cred["type"] == "credential" and cred.get("id"), "OPENCODE_AUTH", 503)
        identity = hashlib.sha256(cred["id"].encode()).hexdigest()
        require(
            self.profile.setdefault("identity", identity) == identity,
            "OPENCODE_AUTH",
            503,
        )

    async def limits(self, api):
        info = await api.request("experimental/usage/limits")
        if isinstance(info, dict):
            workspace = info.get("workspace", {})
            if workspace.get("id"):
                self.poll_usage = True
                identity = hashlib.sha256(workspace["id"].encode()).hexdigest()
                require(
                    self.profile.setdefault("workspace", identity) == identity,
                    "OPENCODE_AUTH",
                    503,
                )
                if workspace.get("name") and self.profile["method"] == "oauth":
                    self.profile["alias"] = " ".join(workspace["name"].split())[:80]
        self.usage.update(info)
        complete = len(self.usage.values) == len(WINDOWS)
        self.next_usage = time.monotonic() + (30 if complete else 10)

    async def check(self):
        async with self.lock, asyncio.timeout(45), Manager(self.runtime) as api:
            integration = await api.ready(self.profile["provider"])
            self.verify_identity(integration)
            is_console = self.profile["kind"] == "console"
            if is_console and time.monotonic() >= self.next_usage:
                # The native endpoint needs a workspace identity. A Key can
                # authorize inference even if no usage metadata is available.
                try:
                    await self.limits(api)
                except Fault as exc:
                    if exc.code == "OPENCODE_AUTH":
                        raise
                except (httpx.HTTPError, OSError, ValueError, TimeoutError):
                    self.next_usage = time.monotonic() + 10
            models = {}
            for _ in range(40):
                models = catalog(self.profile, await api.request("model") or [])
                if models and (
                    not is_console or any(x["source"] == "zen" for x in models.values())
                ):
                    break
                await asyncio.sleep(0.25)
            require(models, "OPENCODE_EMPTY", 503)
            self.models = models
            self.error = None
            self.checked_at = now()
            self.last_check = time.monotonic()

    async def refresh_usage(self):
        if not self.enabled or not self.poll_usage or self.retired or self.error:
            return
        async with self.lock:
            if not self.enabled or self.retired or time.monotonic() < self.next_usage:
                return
            self.next_usage = time.monotonic() + 10
            try:
                async with asyncio.timeout(28), Manager(self.runtime) as api:
                    self.verify_identity(await api.ready("opencode"))
                    await self.limits(api)
            except Fault as exc:
                if exc.code == "OPENCODE_AUTH":
                    self.error = exc.code
            except (httpx.HTTPError, OSError, ValueError, TimeoutError):
                self.next_usage = time.monotonic() + 10

    async def open(self, tools: frozenset[str] = frozenset(), reader_socket=None):
        async with self.lock:
            require(not self.retired, "OPENCODE_CHANGED", 409)
            target = self.runtime.target
            await target.owner.ensure()
            key = (target.authorize(), tools)
            client = self.clients.get(key)
            if client is None or not client.alive:
                if client:
                    await client.close()
                runtime = self.runtime.fork(tools, reader_socket, session=True)
                url = self.profile.get("base_url")
                if url and urlsplit(url).hostname in ("localhost", "127.0.0.1", "::1"):
                    runtime.local_url = url
                runtime.write_config(
                    configuration(self.profile, tools, models=self.models),
                )
                client = Client(runtime)
                try:
                    async with asyncio.timeout(35):
                        await client.start()
                except BaseException:
                    await client.close()
                    raise
                assert runtime.plan is not None
                # A failed pre-exec launch can change the plan before retry.
                self.clients[runtime.plan, tools] = client
            require(client.runtime.plan == target.authorize(), "SESSION_LOST", 409)
            return client, await asyncio.wait_for(client.open(), 30)

    async def close(self):
        self.retired = True
        async with self.lock:
            await asyncio.gather(*(client.close() for client in self.clients.values()))
            self.clients.clear()
            data = self.runtime.directory / "data"
            profiles = self.runtime.target.windows_profiles
            if data in profiles:
                from sandbox.windows import remove_profile

                await asyncio.to_thread(remove_profile, data)
                profiles.discard(data)

    def describe(self, local, *, allow_remote=False):
        profile = self.profile
        show_usage = self.enabled and (
            local or (allow_remote and profile["lan_enabled"])
        )
        return {
            "id": self.id,
            "kind": profile["kind"],
            "alias": profile["alias"],
            "method": profile["method"],
            "provider": profile["provider"],
            "enabled": self.enabled,
            "lan_enabled": profile["lan_enabled"],
            "base_url": profile.get("base_url") if local else None,
            "model_id": profile.get("model_id"),
            "error": self.error,
            "checked_at": self.checked_at,
            "last_success": self.last_success,
            "last_call_error": self.last_call_error,
            "go": self.usage.entitlement if show_usage else "unknown",
            "quota": self.usage.snapshot(f"opencode:{self.id}:go")
            if show_usage and profile["kind"] == "console"
            else None,
            "budgets": self.usage.current_budgets() if show_usage else [],
        }

    async def dispose(self):
        # Only directories created by this app, never the CLI home.
        import shutil

        await self.close()
        with suppress(FileNotFoundError):
            await asyncio.to_thread(shutil.rmtree, self.runtime.directory)
