"""Credential-free, offline compatibility checks inside the execution boundary."""

import asyncio
import json
import re

from db import Fault, require

from .process import HOME, Process, image

BAD = "PROGRAM_INCOMPATIBLE"


async def initialize(plan, payload):
    sandbox = Process(lambda: None)
    try:
        async with asyncio.timeout(10):
            proc = await sandbox.start(plan, timeout=10)
            assert proc.stdin and proc.stdout
            proc.stdin.write(json.dumps(payload).encode() + b"\n")
            await proc.stdin.drain()
            for _ in range(16):
                line = await proc.stdout.readline()
                require(0 < len(line) <= 65536, BAD, 503)
                value = json.loads(line)
                if isinstance(value, dict) and value.get("id") == 1:
                    require(isinstance(value.get("result"), dict), BAD, 503)
                    return value["result"]
            raise ValueError
    finally:
        await sandbox.close()


async def codex(program):
    cli = image(program)
    cli.env["CODEX_HOME"] = HOME + "/.codex"
    cli.files[HOME + "/.codex/config.toml"] = b"check_for_update_on_startup=false\n"
    cli.command.extend(["login", "--help"])
    require(b"--device-auth" in await Process(lambda: None).output(cli), BAD, 503)
    server = image(program)
    server.files.update(cli.files)
    server.env.update(cli.env)
    server.command.extend(
        [
            "app-server",
            "-c",
            'cli_auth_credentials_store="file"',
            "-c",
            "features.plugins=false",
            "-c",
            "features.apps=false",
            "-c",
            "check_for_update_on_startup=false",
        ]
    )
    info = await initialize(
        server,
        {
            "id": 1,
            "method": "initialize",
            "params": {"clientInfo": {"name": "curiotree", "version": "1"}},
        },
    )
    require(
        info.get("userAgent") and info.get("platformOs", "linux") == "linux", BAD, 503
    )
    if not program.acp:
        return
    adapter = image(program, adapter=True)
    adapter.files.update(cli.files)
    adapter.env.update(cli.env, CODEX_PATH="/bin/codex")
    reply = await initialize(
        adapter,
        {
            "id": 1,
            "jsonrpc": "2.0",
            "method": "initialize",
            "params": {"protocolVersion": 1, "clientCapabilities": {}},
        },
    )
    require(
        reply.get("protocolVersion") == 1
        and isinstance(reply.get("agentCapabilities"), dict),
        BAD,
        503,
    )
    if program.acp_version and reply.get("agentInfo", {}).get("version"):
        require(
            reply["agentInfo"]["version"] == program.acp_version,
            "INSTALL_VERSION_MISMATCH",
            503,
        )


async def probe_program(program) -> str:
    try:
        plan = image(program)
        plan.command.append("--version")
        raw = await Process(lambda: None).output(plan)
        prefix = {
            "codex": "codex-cli ",
            "opencode": "(?:opencode v?)?",
            "antigravity": "(?:agy )?",
            "dsh": "(?:dsh )?",
        }
        match = re.fullmatch(
            prefix[program.harness_id]
            + r"(\d{1,6}\.\d{1,6}\.\d{1,6}(?:-(?:alpha|beta|rc)\.\d{1,6})?)",
            raw.decode().strip(),
        )
        if not match:
            raise ValueError
        if program.harness_id == "codex":
            await codex(program)
        return match[1]
    except Fault:
        raise
    except TimeoutError:
        raise Fault("PROGRAM_TIMEOUT", 503) from None
    except (OSError, ValueError, TypeError, KeyError, AttributeError, EOFError):
        raise Fault(BAD, 503) from None
