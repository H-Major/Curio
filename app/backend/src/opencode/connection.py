"""One OpenCode profile per account. Manage native auth and ACP under one identity."""

import asyncio
import hashlib
import time
from contextlib import suppress

import httpx

from db import Fault, now, require

from .client import Client
from .models import WINDOWS, GoUsage, catalog
from .runtime import Manager, Runtime, configuration, write_private


class Connection:
    def __init__(self, runtime: Runtime, profile: dict):
        self.runtime = runtime
        self.profile = profile
        # Profiles saved before per-provider switches were all active.
        self.profile.setdefault("enabled", True)
        self.id = profile["id"]
        self.models = {}
        self.lock = asyncio.Lock()
        self.clients: dict[str | None, Client] = {}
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
        write_private(
            self.runtime.directory / "config.json", configuration(self.profile)
        )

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

    async def open(self, tool=None, reader_socket=None):
        async with self.lock:
            require(not self.retired, "OPENCODE_CHANGED", 409)
            client = self.clients.get(tool)
            if client is None or not client.alive:
                runtime = Runtime(
                    self.runtime.binary,
                    self.runtime.directory,
                    tool,
                    reader_socket,
                    session=True,
                )
                write_private(
                    runtime.config_path,
                    configuration(self.profile, tool, models=self.models),
                )
                client = Client(runtime)
                try:
                    async with asyncio.timeout(35):
                        await client.start()
                except BaseException:
                    await client.close()
                    raise
                self.clients[tool] = client
        return client, await asyncio.wait_for(client.open(), 30)

    async def close(self):
        self.retired = True
        async with self.lock:
            await asyncio.gather(*(client.close() for client in self.clients.values()))
            self.clients.clear()

    def describe(self, local):
        profile = self.profile
        show_usage = self.enabled and (local or profile["lan_enabled"])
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
