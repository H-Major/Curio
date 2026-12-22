"""OS-installed per-instance services. Never imported by the Web application."""

import asyncio
import os
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path
from uuid import UUID

import httpx
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from account_programs import helpers, inventory, local_copy
from account_programs.execution import Combo, checked
from account_programs.receipts import CASES, SUITE, evidence, expected, proposal
from harness_plugins.registry import BUILTINS
from harness_versions import metadata as md
from isolation import ipc
from isolation.process import installed, machine


def ensure(ok):
    if not ok:
        raise ValueError("invalid operation")


def envelope(key, data):
    return {"signed": data, "signature": key.sign(md.canonical(data)).hex()}


def atomic(path, data):
    temp = path.with_suffix(".new")
    with temp.open("wb") as stream:
        stream.write(md.canonical(data))
        stream.flush()
        os.fsync(stream.fileno())
    temp.replace(path)
    fd = os.open(path.parent, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class Signer:
    def __init__(self, trust, key, folder):
        self.trust = trust
        self.key = key
        self.file = folder / "state.json"

    async def dispatch(self, msg, writer):
        state = md.strict_json(self.file.read_bytes())
        head = (
            checked(state["head"], self.trust.signer, self.trust.instance, time.time())
            if state["head"]
            else None
        )
        pending = state["pending"]
        action = msg["action"]
        digest = md.digest(head.model_dump()) if head else None
        if action == "status":
            return {
                "ready": True,
                "machine": machine(),
                "suite": SUITE,
                "digest": digest,
                "pending": pending and pending["id"],
            }
        op = msg["operation"]
        ensure(str(UUID(op)) == op)
        if action == "prepare":
            if pending:
                ensure(pending["id"] == op and pending["request"] == md.digest(msg))
                return pending["envelope"]
            ensure(
                msg["base"] == (head.revision if head else 0)
                and 0 <= time.time() - msg["issued"] < 60
            )
            snap = proposal(
                head,
                self.trust.instance,
                self.trust.signer,
                msg["decision"],
                msg["changes"],
                self.trust.runner,
                machine(),
                msg["issued"],
            )
            result = envelope(self.key, snap.model_dump())
            state["pending"] = {"id": op, "request": md.digest(msg), "envelope": result}
            atomic(self.file, state)
            return result
        ensure(action in ("commit", "abort"))
        if not pending:
            ensure(
                action == "abort"
                or (state.get("operation") == op and msg["digest"] == digest)
            )
            return {}
        ensure(pending["id"] == op)
        if action == "commit":
            ensure(msg["digest"] == md.digest(pending["envelope"]["signed"]))
            state.update(head=pending["envelope"], operation=op)
        state["pending"] = None
        atomic(self.file, state)
        return {}


class DownloadSource:
    def __init__(self, client, spec, folder):
        from scripts.harness import registry

        self.client, self.spec, self.folder = client, spec, folder
        self.registry = registry
        self.platform = md.system()

    async def download(self, versions, package=None):
        return await self.registry.candidate(
            self.client,
            self.spec,
            self.platform,
            None,
            versions,
            package,
            self.folder,
            [],
        )


async def fetch(h, folder, version=None, adapter=None):
    spec = BUILTINS.require(h)
    plugin = spec.release.acceptance
    if not plugin:
        raise ValueError("unsupported harness")
    version, adapter = plugin.select(version, adapter, spec.program.paired)
    async with httpx.AsyncClient(
        timeout=45, trust_env=False, follow_redirects=False
    ) as client:
        source = DownloadSource(client, spec, folder)
        versions, package = await plugin.resolve(source, version, adapter)
        release = await source.download(versions, package)
        ensure(
            release.harness == h and (not version or release.program.version == version)
        )
        ensure(not adapter or (release.adapter and release.adapter.version == adapter))
        return release


async def receive_parts(msg, folder, transfer):
    spec = BUILTINS.require(msg["harness"])
    targets = spec.program.targets
    parts = msg["parts"]
    versions, hashes, missing = parts["versions"], parts["local"], parts["download"]
    ensure(
        targets
        and targets.keys() == versions.keys()
        and hashes.keys() <= targets.keys()
    )
    ensure(missing == [k for k in targets if k not in hashes])
    ensure(
        not missing
        or (msg.get("allow_download") is True and msg.get("confirmed") is True)
    )
    for k, target in targets.items():
        ensure(versions[k] == target.normalize(versions[k]))
    entries = {k: folder / targets[k].filename for k in hashes}
    if entries:
        reader, received = transfer
        await local_copy.receive_files(reader, entries)
        received.set()
        for k, path in entries.items():
            ensure(
                await asyncio.to_thread(inventory.digest, path, snapshot=True)
                == hashes[k]
            )
    return entries


async def assemble_parts(msg, folder, entries):
    spec = BUILTINS.require(msg["harness"])
    plugin = spec.release.acceptance
    ensure(plugin and plugin.assemble)
    parts = msg["parts"]
    versions = parts["versions"]
    if parts["download"]:
        async with httpx.AsyncClient(
            timeout=45, trust_env=False, follow_redirects=False
        ) as client:
            source = DownloadSource(client, spec, folder)
            for k in parts["download"]:
                target = spec.program.targets[k]
                extracted = await target.download(source, versions[k])
                path = folder / target.filename
                await asyncio.to_thread(
                    inventory.copied, extracted, path, path.suffix != ".js"
                )
                entries[k] = path
    program = await asyncio.to_thread(plugin.assemble, folder, versions, entries)
    data = local_copy.description(program, machine())
    actual = Combo.model_validate(data["combo"])
    ensure(actual.harness_id == spec.id)
    components = {c.name: c for c in actual.components}
    ensure(all(components[k].version == v for k, v in versions.items()))
    ensure(all(components[k].sha256 == d for k, d in parts["local"].items()))
    await asyncio.to_thread(local_copy.restore, folder, data, machine())
    return data


async def ensure_clean():
    """The runner has its own UID. Fail closed on orphaned scopes or IPC."""
    proc = await asyncio.create_subprocess_exec(
        "/usr/bin/systemctl",
        "--user",
        "list-units",
        "--type=scope",
        "--plain",
        "--no-legend",
        "--no-pager",
        "curio-*.scope",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    out, _ = await asyncio.wait_for(proc.communicate(), 4)
    ensure(proc.returncode == 0)
    for line in out.splitlines():
        unit = line.split()[0].decode("ascii")
        ensure(re.fullmatch(r"curio-[0-9a-f]{32}\.scope", unit))
        stop = await asyncio.create_subprocess_exec(
            "/usr/bin/systemctl", "--user", "stop", unit
        )
        ensure(await asyncio.wait_for(stop.wait(), 5) == 0)
    ipc.sweep()
    ensure(not list(ipc.ROOT.glob(ipc.prefix() + "*")))


class Runner:
    def __init__(self, trust, key, folder):
        self.trust = trust
        self.key = key
        self.folder = folder
        self.running = None
        self.task = None
        self.used = {}
        self.dirty = any(folder.glob("run-*"))

    async def dispatch(self, msg, writer, transfer=None):
        action = msg["action"]
        if action == "latest":
            spec = BUILTINS.require(msg["harness"])
            plugin = spec.release.acceptance
            if not plugin:
                return {"error": "unsupported"}
            try:
                async with httpx.AsyncClient(
                    timeout=20, trust_env=False, follow_redirects=False
                ) as client:
                    source = DownloadSource(client, spec, None)
                    if key := msg.get("component_id"):
                        target = spec.program.targets[key]
                        return {
                            "component_id": key,
                            "version": await target.latest(source),
                        }
                    versions, _ = await plugin.resolve(source, None, None)
                return {
                    "version": versions[spec.program.entry],
                    "adapter_version": versions.get("adapter"),
                }
            except (*helpers.FAILURES, httpx.HTTPError):
                return {"error": "source_unavailable"}
        if action == "status":
            return {
                "local_copy": True,
                "component_targets": True,
                "ready": installed() and not self.dirty,
                "version_targets": True,
                "dirty": self.dirty,
                "machine": machine(),
                "suite": SUITE,
            }
        if action == "cancel":
            if self.running and self.task == msg["task"]:
                self.running.cancel()
                await asyncio.gather(self.running, return_exceptions=True)
            ensure(not self.dirty)
            return {}
        if action == "cleanup":
            ensure(not self.running)
            await ensure_clean()
            for folder in self.folder.glob("run-*"):
                shutil.rmtree(folder)
            self.dirty = False
            return {}
        ensure(
            action == "run"
            and not self.running
            and not self.dirty
            and installed()
            and msg["suite"] == SUITE
        )
        ensure(
            msg["harness"] in BUILTINS.ids and 0 < msg["deadline"] - time.time() <= 1800
        )
        self.used = {k: t for k, t in self.used.items() if t > time.time()}
        ensure(msg["nonce"] not in self.used)
        self.used[msg["nonce"]] = msg["deadline"]
        self.task = msg["task"]
        self.running = asyncio.current_task()
        try:
            async with asyncio.timeout(msg["deadline"] - time.time()):
                return await self.run(msg, writer, transfer)
        finally:
            self.running = None
            self.task = None

    async def run(self, msg, writer, transfer):
        folder = Path(tempfile.mkdtemp(dir=self.folder, prefix="run-"))
        try:
            start = time.monotonic()
            local = msg.get("local")
            parts = msg.get("parts")
            ensure(not (parts and local))
            offset = 0
            if local:
                combination = Combo.model_validate(local["combo"]).model_dump()
                ensure(
                    combination["machine"] == machine()
                    and combination["harness_id"] == msg["harness"]
                    and msg["expected"] == md.digest(combination)
                )
                try:
                    reader, received = transfer
                    await local_copy.receive(reader, folder, local)
                    received.set()
                    await asyncio.to_thread(
                        local_copy.restore, folder, local, machine()
                    )
                except helpers.FAILURES:
                    return {"error": "file_mismatch"}
                release = None
                atomic(folder / "local.json", local)
            else:
                if parts:
                    try:
                        entries = await receive_parts(msg, folder, transfer)
                    except helpers.FAILURES:
                        return {"error": "file_mismatch"}
                else:
                    ensure(msg.get("allow_download") is True and msg.get("version"))
                try:
                    from scripts.harness import registry

                    transfers = []
                    registry.transfers.set(transfers)
                    last = 0
                    async with asyncio.TaskGroup() as group:
                        download = group.create_task(
                            assemble_parts(msg, folder, entries)
                            if parts
                            else fetch(
                                msg["harness"],
                                folder,
                                msg.get("version"),
                                msg.get("adapter_version"),
                            )
                        )
                        while not download.done():
                            await asyncio.wait({download}, timeout=1)
                            received = sum(item.downloaded for item in transfers)
                            if received != last:
                                offset += 1
                                last = received
                                await helpers.send(
                                    writer,
                                    {
                                        "seq": offset,
                                        "progress": {"downloaded": received},
                                    },
                                )
                    if parts:
                        release = None
                        local = download.result()
                        combination = local["combo"]
                        atomic(folder / "local.json", local)
                    else:
                        release = download.result()
                        combination = expected(release, machine())
                except ExceptionGroup as errors:
                    if msg.get("version") and errors.subgroup(
                        lambda e: (
                            isinstance(e, httpx.HTTPStatusError)
                            and e.response.status_code == 404
                        )
                    ):
                        return {"error": "version_unavailable"}
                    return {"error": "source_unavailable"}
                except (*helpers.FAILURES, httpx.HTTPError):
                    return {"error": "source_unavailable"}
            identity = md.digest(combination)
            if msg["expected"] and msg["expected"] != identity:
                return {"error": "file_mismatch"}
            if msg["skip"] == identity:
                return {"unchanged": True}
            if "-" in combination["cli_version"] and not msg.get("confirmed"):
                return {"choice": combination}
            if release:
                atomic(folder / "candidate.json", release.model_dump())
            checks = []
            child = await asyncio.create_subprocess_exec(
                sys.executable,
                "-I",
                str(Path(__file__).with_name("hq_suite.py")),
                cwd=folder,
                env={
                    "PATH": f"{Path(sys.executable).parent}:/usr/bin:/bin",
                    "HOME": str(folder),
                    "LANG": "C.UTF-8",
                    "XDG_RUNTIME_DIR": f"/run/user/{os.getuid()}",
                    "CURIO_MU_REQUIRE_NATIVE": "1",
                },
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
            try:
                for seq, case in enumerate(CASES[:-1], 1):
                    line = await child.stdout.readline()
                    if line != case.encode() + b"\n":
                        return {"error": "test_failed"}
                    checks.append(
                        {
                            "id": case,
                            "state": "passed",
                            "duration_ms": int(1000 * (time.monotonic() - start)),
                        }
                    )
                    start = time.monotonic()
                    await helpers.send(writer, {"seq": offset + seq, "progress": seq})
                if await child.wait() != 0:
                    return {"error": "test_failed"}
            finally:
                if child.returncode is None:
                    child.terminate()
                    try:
                        await asyncio.wait_for(child.wait(), 15)
                    except TimeoutError:
                        child.kill()
                        await child.wait()
        finally:
            try:
                await ensure_clean()
                shutil.rmtree(folder)
            except helpers.FAILURES:
                self.dirty = True
                raise
        checks.append(
            {
                "id": CASES[-1],
                "state": "passed",
                "duration_ms": int(1000 * (time.monotonic() - start)),
            }
        )
        data = {
            "task": msg["task"],
            "nonce": msg["nonce"],
            "combo": combination,
            "release": release.model_dump() if release else None,
            "downloaded": parts["download"] if parts else [],
            "checks": checks,
            "cleaned": True,
            "suite": SUITE,
            "created_at": int(time.time()),
        }
        result = envelope(self.key, data)
        evidence(result, self.trust.runner, machine(), time.time())
        await helpers.send(writer, {"seq": offset + len(CASES), "progress": len(CASES)})
        return result


async def serve(role, uid):
    ensure(role in ("runner", "signer") and os.getuid() != 0)
    trust = helpers.Trust.model_validate_json(
        Path(f"/etc/curio/hq/{uid}.json").read_bytes()
    )
    ensure(trust.service_uid == uid and getattr(trust, role + "_uid") == os.getuid())
    folder = Path(f"/var/lib/curio-hq-{role}-{uid}")
    key = Ed25519PrivateKey.from_private_bytes((folder / "key").read_bytes())
    ensure(key.public_key().public_bytes_raw().hex() == getattr(trust, role))
    handler = (Runner if role == "runner" else Signer)(trust, key, folder)

    async def connected(reader, writer):
        try:
            ensure(helpers.peer(writer) == uid)
            msg = await asyncio.wait_for(helpers.receive(reader), 5)
            ensure(msg["protocol"] == 1 and msg["instance"] == trust.instance)
            if role == "runner" and msg["action"] == "run":
                assert isinstance(handler, Runner)
                received = asyncio.Event()

                async def disconnected():
                    if msg.get("local") or (msg.get("parts") or {}).get("local"):
                        await received.wait()
                    return await reader.read(1)

                operation = asyncio.create_task(
                    handler.dispatch(msg, writer, (reader, received))
                )
                disconnect = asyncio.create_task(disconnected())
                try:
                    done, _ = await asyncio.wait(
                        (operation, disconnect), return_when=asyncio.FIRST_COMPLETED
                    )
                    if operation not in done:
                        operation.cancel()
                        await asyncio.gather(operation, return_exceptions=True)
                        return
                    result = operation.result()
                finally:
                    disconnect.cancel()
            else:
                result = await handler.dispatch(msg, writer)
            await helpers.send(writer, result)
        except (*helpers.FAILURES, httpx.HTTPError):
            await helpers.send(writer, {"error": "evidence_incomplete"})
        finally:
            writer.close()

    path = Path(f"/run/curio-hq-{role}-{uid}/control")
    path.unlink(missing_ok=True)
    server = await asyncio.start_unix_server(connected, path, start_serving=False)
    # Keep separate private groups. Only the bound Web UID may traverse
    # this directory and connect to the socket. Fail closed without ACLs.
    for target, mode in ((path, "rw-"), (path.parent, "--x")):
        acl = await asyncio.create_subprocess_exec(
            "/usr/bin/setfacl",
            "--set",
            f"u::rwx,u:{uid}:{mode},g::---,o::---",
            str(target),
        )
        ensure(await acl.wait() == 0)
    async with server:
        await server.serve_forever()


def identity(role, uid, action):
    """Run only as the dedicated account during setup. Return just its public key."""
    folder = Path(f"/var/lib/curio-hq-{role}-{uid}")
    ensure(role in ("runner", "signer") and action in ("initialize", "verify"))
    ensure(os.getuid() not in (0, uid) and folder.stat().st_uid == os.getuid())
    os.umask(0o077)
    path = folder / "key"
    state = folder / "state.json"
    if action == "initialize":
        if not path.exists():
            ensure(not state.exists())
            with path.open("xb") as stream:
                stream.write(Ed25519PrivateKey.generate().private_bytes_raw())
                stream.flush()
                os.fsync(stream.fileno())
        if role == "signer" and not state.exists():
            atomic(state, {"head": None, "pending": None})
    key = Ed25519PrivateKey.from_private_bytes(path.read_bytes())
    if role == "signer":
        ensure({"head", "pending"} <= md.strict_json(state.read_bytes()).keys())
    print(key.public_key().public_bytes_raw().hex())


if __name__ == "__main__":
    if len(sys.argv) == 4:
        identity(sys.argv[1], int(sys.argv[2]), sys.argv[3])
    else:
        asyncio.run(serve(sys.argv[1], int(sys.argv[2])))
