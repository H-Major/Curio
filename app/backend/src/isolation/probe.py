"""Credential-free, offline compatibility checks inside the execution boundary."""

import asyncio
import json

from db import Fault, require
from harness_plugins import versions as observed_versions

from .process import Process, image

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


async def initialize_acp(plan):
    reply = await initialize(
        plan,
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
    return reply


async def probe_program(program, *, compatibility: bool = True) -> str:
    from acp_proxy.managed import manage

    value = await manage(program.harness_id, "probe", lambda: None, program, compatibility)
    if not isinstance(value, str):
        raise Fault(BAD, 503)
    return value


async def inspect_program(program, compatibility: bool = True) -> str:
    try:
        plan = image(program)
        plan.command.append("--version")
        raw = await Process(lambda: None).output(plan)
        from harness_plugins.registry import BUILTINS

        spec = BUILTINS.require(program.harness_id)
        # Managed files have a verified receipt. Only test process startup here.
        if program.source == "managed":
            version = program.version
        else:
            name = spec.program.binary_name or spec.id
            version = observed_versions.observed(raw, name, spec.id, spec.id + "-cli")
        if compatibility and spec.program.probe:
            await spec.program.probe(program)
        return version
    except Fault:
        raise
    except TimeoutError:
        raise Fault("PROGRAM_TIMEOUT", 503) from None
    except (OSError, ValueError, TypeError, KeyError, AttributeError, EOFError):
        raise Fault(BAD, 503) from None
