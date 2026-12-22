"""Offline compatibility checks for CLI, App Server and ACP."""

from db import require

from ..probe import BAD, initialize, initialize_acp
from ..process import Process, image, target


async def probe(program, version):
    host = target()
    cli = image(program)
    cli.env["CODEX_HOME"] = host.paths.private(".codex")
    cli.files[host.paths.private(".codex/config.toml")] = (
        b"check_for_update_on_startup=false\n"
    )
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
            "params": {"clientInfo": {"name": "curio", "version": "1"}},
        },
    )
    require(
        info.get("userAgent")
        and info.get("platformOs", host.system.lower()) == host.system.lower(),
        BAD,
        503,
    )
    if not program.acp:
        return
    adapter = image(program, adapter=True)
    adapter.files.update(cli.files)
    adapter.env.update(cli.env, CODEX_PATH=adapter.cli)
    reply = await initialize_acp(adapter)
    if program.acp_version and reply.get("agentInfo", {}).get("version"):
        require(
            reply["agentInfo"]["version"] == program.acp_version,
            "INSTALL_VERSION_MISMATCH",
            503,
        )
