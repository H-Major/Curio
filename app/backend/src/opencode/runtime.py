"""Private OpenCode processes. Never mount host configuration or credentials."""

import asyncio
import json
import os
import re
import secrets
import shutil
import sys
import tempfile
from contextlib import suppress
from pathlib import Path

import httpx

from db import Fault, require

from .installer import EXE, archive_name

ISOLATION = "OPENCODE_ISOLATION"
UNAVAILABLE = "OPENCODE_UNAVAILABLE"


def sandbox_program() -> str:
    # Keep unverified host platforms closed before any installation or launch.
    if sys.platform != "linux":
        raise Fault("OPENCODE_PLATFORM", 503)
    program = shutil.which("bwrap", path="/usr/bin:/bin")
    if not program:
        raise Fault(ISOLATION, 503)
    return program


def standalone(entry: Path):
    """Resolve the official npm launcher without running a host script or Node."""
    if not entry.is_absolute() or not entry.is_file() or not os.access(entry, os.X_OK):
        return None
    binary = entry.resolve()
    if sys.platform != "linux":
        return binary

    def elf(candidate: Path):
        if not candidate.is_file() or not os.access(candidate, os.X_OK):
            return False
        with candidate.open("rb") as stream:
            return stream.read(4) == b"\x7fELF"

    if elf(binary):
        return binary
    if binary.name not in ("opencode", "opencode.cjs") or binary.parent.name != "bin":
        return None
    modules = [p for p in binary.parents if p.name == "node_modules"]
    if not modules:
        return None
    package = "cli-" + archive_name().removesuffix(".tar.gz")
    candidates = [binary.with_name(".opencode")]
    for folder in [binary.parent.parent / "node_modules", *modules]:
        candidates.append(folder / "@opencode" / package / "bin" / EXE)
    return next((p.resolve() for p in candidates if elf(p)), None)


def locate(root: Path, path="") -> Path | None:
    if path:
        candidates = [Path(path)]
    else:
        candidates = [root / "bin" / EXE, Path.home() / ".opencode" / "bin" / EXE]
        if found := shutil.which(EXE):
            candidates.append(Path(found))
    for entry in candidates:
        if binary := standalone(entry):
            return binary
    return None


def write_private(path: Path, data) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        name = Path(tmp.name)
        try:
            tmp.write(json.dumps(data, ensure_ascii=False).encode())
            tmp.flush()
            os.fsync(tmp.fileno())
            tmp.close()
            name.replace(path)
        finally:
            name.unlink(missing_ok=True)


def configuration(profile):
    deny = [{"action": "*", "resource": "*", "effect": "deny"}]
    config: dict = {
        "default_agent": "curiotree",
        "permissions": deny,
        "update": "disable",
        "share": "disabled",
        "snapshots": False,
        "warming": False,
        "policies": [
            {"action": a, "resource": "*", "effect": "deny"}
            for a in (
                "tool.use",
                "mcp.use",
                "skill.use",
                "websearch.use",
                "experimental.permission.save",
                "experimental.server.pair",
            )
        ],
        "agents": {
            "title": {"disabled": True},
            "curiotree": {
                "mode": "primary",
                "permissions": deny,
                "system": "You are CurioTree's conversational assistant. Respond in the user's language. Do not use tools.",
            },
        },
    }
    if profile.get("base_url"):
        settings = {"baseURL": profile["base_url"]}
        if profile["method"] == "anonymous":
            settings["apiKey"] = "public"
        config["providers"] = {
            profile["provider"]: {
                "name": "OpenAI compatible",
                "package": "@opencode/ai/providers/openai-compatible",
                "settings": settings,
                "models": {
                    model: {
                        "name": model,
                        "type": "chat",
                        "variants": [],
                        "capabilities": {
                            "input": ["text"],
                            "output": ["text"],
                            "tools": False,
                        },
                    }
                    for model in profile.get("model_ids", [profile["model_id"]])
                },
            }
        }
    return config


class Runtime:
    """Only a connection's native data directory is persistent in the sandbox."""

    def __init__(self, binary: Path, directory: Path):
        self.binary = binary
        self.directory = directory
        self.cwd = "/work"

    def command(self):
        env = {
            "HOME": "/home/ct",
            "PATH": "/bin",
            "LANG": "C.UTF-8",
            "TMPDIR": "/tmp",
            "OPENCODE_DISABLE_AUTOUPDATE": "1",
            "OPENCODE_DISABLE_PROJECT_CONFIG": "1",
        }
        args = [
            sandbox_program(),
            "--unshare-all",
            "--share-net",
            "--die-with-parent",
            "--new-session",
            "--proc",
            "/proc",
            "--dev",
            "/dev",
            "--tmpfs",
            "/tmp",
            "--dir",
            "/home/ct",
            "--dir",
            self.cwd,
            "--chdir",
            self.cwd,
        ]
        for path in (
            "/usr/lib",
            "/usr/lib64",
            "/lib",
            "/lib64",
            "/etc/ssl/certs",
            "/etc/resolv.conf",
            "/etc/hosts",
            "/etc/nsswitch.conf",
            "/etc/ca-certificates",
        ):
            if Path(path).exists():
                args.extend(["--ro-bind", path, path])
        if self.directory.exists():
            data = self.directory / "data"
            require(
                not data.is_symlink()
                and not (self.directory / "config.json").is_symlink(),
                ISOLATION,
                503,
            )
            data.mkdir(mode=0o700, exist_ok=True)
            args.extend(
                [
                    "--bind",
                    str(data),
                    "/home/ct/.local/share/opencode",
                    "--tmpfs",
                    "/home/ct/.local/share/opencode/log",
                    "--ro-bind",
                    str(self.directory / "config.json"),
                    "/etc/opencode/opencode.json",
                ]
            )
        args.extend(["--ro-bind", str(self.binary), "/bin/opencode", "/bin/opencode"])
        return args, env

    async def start(self, *argv, password=None):
        args, env = self.command()
        if password:
            env["OPENCODE_PASSWORD"] = password
        return await asyncio.create_subprocess_exec(
            *args,
            *argv,
            env=env,
            cwd=self.binary.parent,
            stdin=-1,
            stdout=-1,
            stderr=asyncio.subprocess.DEVNULL,
            limit=2**24,
            start_new_session=os.name == "posix",
        )

    async def version(self):
        proc = await self.start("--version")
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), 8)
            require(proc.returncode == 0, ISOLATION, 503)
            match = re.fullmatch(rb"(?:opencode )?v?(2\.\d+\.\d+)", out.strip())
            if not match:
                raise Fault("OPENCODE_VERSION", 422)
            return match[1].decode()
        finally:
            await stop(proc)


async def stop(proc):
    if proc is None or proc.returncode is not None:
        return
    if proc.stdin:
        proc.stdin.close()
    try:
        await asyncio.wait_for(proc.wait(), 3)
    except TimeoutError:
        with suppress(ProcessLookupError):
            proc.kill()
        await proc.wait()


class Manager:
    """Mirror the CLI standalone lease. Keep the random password off argv and HTTP logs."""

    def __init__(self, runtime: Runtime):
        self.runtime = runtime
        self.proc = None
        self.client = None

    async def __aenter__(self):
        try:
            password = secrets.token_urlsafe(32)
            self.proc = await self.runtime.start(
                "serve",
                "--stdio",
                "--hostname",
                "127.0.0.1",
                "--port",
                "0",
                "--log-level",
                "none",
                password=password,
            )
            assert self.proc.stdout is not None
            line = await asyncio.wait_for(self.proc.stdout.readline(), 12)
            url = json.loads(line)["url"]
            require(re.fullmatch(r"http://127\.0\.0\.1:\d+", url), ISOLATION, 503)
            self.client = httpx.AsyncClient(
                base_url=url + "/api/",
                auth=("opencode", password),
                trust_env=False,
                timeout=20,
            )
            check = await self.client.get("model", auth=None)
            require(check.status_code == 401, ISOLATION, 503)
            return self
        except BaseException:
            await self.close()
            raise

    async def close(self):
        if self.client:
            await self.client.aclose()
        await stop(self.proc)

    async def __aexit__(self, *exc):
        await self.close()

    async def request(self, path, body=None):
        if self.client is None:
            raise Fault(UNAVAILABLE, 503)
        response = (
            await self.client.get(path)
            if body is None
            else await self.client.post(path, json=body)
        )
        require(response.is_success, "OPENCODE_CONNECT", 503)
        if response.status_code == 204:
            return None
        payload = response.json()
        return payload.get("data", payload) if isinstance(payload, dict) else payload

    async def ready(self, provider):
        # Both endpoints may be empty until the Location has loaded the built-ins.
        for _ in range(60):
            integrations = await self.request("integration") or []
            target = next((i for i in integrations if i["id"] == provider), None)
            if target and any(
                m.get("id") == "device"
                for i in integrations
                if i["id"] == "opencode"
                for m in i["methods"]
            ):
                agents = await self.request("agent")
                if (
                    agents
                    and agents[0]["id"] == "curiotree"
                    and all(a["id"] != "title" for a in agents)
                ):
                    return target
            await asyncio.sleep(0.2)
        raise Fault(ISOLATION, 503)
