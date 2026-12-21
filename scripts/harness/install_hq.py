"""Provision the two service identities from a reviewed, root-owned installation.

Run once from a trusted distribution with the service account name and instance UUID.
No paths, secrets or commands are accepted from the browser.
"""

import json
import os
import pwd
import subprocess
import sys
from pathlib import Path
from uuid import UUID

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def provision(name, instance):
    root = Path(__file__).resolve().parents[2]
    python = root / "app/backend/.venv/bin/python"
    if os.geteuid() != 0 or str(UUID(instance)) != instance or not python.exists():
        raise SystemExit("Expected root, an instance UUID and an installed backend.")
    if not os.access("/usr/bin/setfacl", os.X_OK):
        raise SystemExit("Install the system acl package before provisioning.")
    for path in [root, *root.parents, python.resolve(), *python.resolve().parents]:
        if (
            path.stat().st_uid != 0
            or path.stat().st_mode & 0o022
            or any(c in str(path) for c in " \t\n%$")
        ):
            raise SystemExit("Use an administrator-owned, immutable installation.")
    user = pwd.getpwnam(name)
    uid = user.pw_uid
    if not uid:
        raise SystemExit("The Web service must be unprivileged.")
    config = Path(f"/etc/curio/hq/{uid}.json")
    config.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    if config.exists():
        raise SystemExit(
            "Already provisioned. Preserve existing keys and signer state."
        )
    record = {"instance": instance, "service_uid": uid}
    units = []
    for role in ("runner", "signer"):
        account = f"hq-{role}-{uid}"
        unit = f"curio-{account}"
        data = Path("/var/lib") / unit
        data.mkdir(mode=0o700)
        subprocess.run(
            [
                "/usr/sbin/useradd",
                "--system",
                "--user-group",
                "--home-dir",
                str(data),
                "--shell",
                "/usr/sbin/nologin",
                account,
            ],
            check=True,
        )
        owner = pwd.getpwnam(account).pw_uid
        key = Ed25519PrivateKey.generate()
        record[role + "_uid"] = owner
        record[role] = key.public_key().public_bytes_raw().hex()
        (data / "key").write_bytes(key.private_bytes_raw())
        if role == "runner":
            subprocess.run(["/usr/bin/loginctl", "enable-linger", account], check=True)
        else:
            (data / "state.json").write_text('{"head":null,"pending":null}')
        for path in data.iterdir():
            path.chmod(0o600)
            os.chown(path, owner, -1)
        os.chown(data, owner, -1)
        service = f"""[Unit]
Description=Curio Harness {role}
After=user@{owner}.service
[Service]
User={account}
Group={account}
UMask=0077
RuntimeDirectory={unit}
RuntimeDirectoryMode=0700
WorkingDirectory={root}
Environment=PYTHONPATH={root}/app/backend/src:{root}
Environment=XDG_RUNTIME_DIR=/run/user/{owner}
Environment=PYTHONDONTWRITEBYTECODE=1
ExecStart={python} -s -m scripts.harness.hq_service {role} {uid}
ProtectHome=yes
ProtectSystem=strict
ReadWritePaths={data}
PrivateTmp=yes
NoNewPrivileges=yes
Restart=on-failure
"""
        if role == "signer":
            service += "RestrictAddressFamilies=AF_UNIX\n"
        service += "[Install]\nWantedBy=multi-user.target\n"
        with Path(f"/etc/systemd/system/{unit}.service").open("x") as stream:
            stream.write(service)
        units.append(unit + ".service")
    with config.open("x") as stream:
        json.dump(record, stream)
    config.chmod(0o644)
    subprocess.run(["/usr/bin/systemctl", "daemon-reload"], check=True)
    subprocess.run(["/usr/bin/systemctl", "enable", "--now", *units], check=True)


if __name__ == "__main__":
    provision(*sys.argv[1:])
