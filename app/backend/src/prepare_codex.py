"""Offline setup check. Never discover a program, open an instance or install."""

import sys
import time

from account_programs.qualification import NODE_22_22_2, QUALIFIED
from db import Fault
from harness_versions import metadata as md


def prepare() -> tuple[str, str]:
    """Check the shipped recommendation, independently of any host or user.

    Qualification is for the signed Linux x64 artifacts, not for this computer.
    The administrator's installation must still verify the current catalog,
    binaries, local runtime, platform and sandbox.
    """
    with md.PUBLIC.open("rb") as stream:
        raw = stream.read(129)
        if len(raw) > 128:
            raise ValueError("invalid root key")
        key = bytes.fromhex(raw.decode("ascii").strip())
    with md.EMBEDDED.open("rb") as stream:
        envelope = md.verify(stream.read(md.MAX_SIZE + 1), key)
    if not envelope.current(int(time.time())):
        raise ValueError("catalog expired or not yet valid")
    app = md.application()
    revoked = envelope.signed.denied()
    for release in envelope.signed.releases:
        if (
            release.harness != "codex"
            or release.platform != "linux-x64"
            or not release.supports(app)
            or any(
                (component, package.version) in revoked
                for component, package in release.components().items()
            )
        ):
            continue
        cli, acp = release.program, release.adapter
        if acp is None:
            break
        candidate = (cli.version, cli.entry, NODE_22_22_2, acp.version, acp.entry)
        if all(
            any(table.get("codex") == candidate for table in QUALIFIED.get(host, ()))
            for host in ("linux", "wsl2")
        ):
            return cli.version, acp.version
        # Do not claim the recommendation is qualified based on a fallback.
        break
    raise ValueError("no qualified Codex recommendation")


if __name__ == "__main__":
    try:
        version, adapter = prepare()
    except (Fault, OSError, ValueError, KeyError, TypeError, RecursionError):
        sys.exit("Check the bundled Codex catalog, application version and clock.")
    print(
        f"  -> Signed Linux x64 catalog: Codex {version}, ACP {adapter}, "
        "reviewed Node digest. Metadata only. No programs installed or probed."
    )
