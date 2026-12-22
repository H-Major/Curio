"""Acquire candidates and supervise one disposable exercise at a time."""

import asyncio
import os
import re
import shutil
import sys
import time
from uuid import uuid4

import httpx

from account_programs import helpers, inventory, local_copy
from account_programs.execution import Combo
from account_programs.receipts import CASES, SUITE, evidence, expected
from db import ROOT, finish_io
from harness_plugins.registry import BUILTINS
from harness_versions import metadata as md
from isolation import ipc
from isolation.process import installed, machine

from .common import atomic, ensure, envelope
from .process import environment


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
    if not plugin or not plugin.assemble:
        raise ValueError("unsupported components")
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


async def systemctl(*args):
    proc = await asyncio.create_subprocess_exec(
        "/usr/bin/systemctl",
        "--user",
        *args,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), 5)
        ensure(proc.returncode == 0)
        return out
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()


async def ensure_clean(folder):
    """Never stop conversations or another instance's exercise on the same user bus."""
    namespace = ipc.acceptance_namespace(folder)
    prefix = "curio-" + namespace
    out = await systemctl(
        "list-units",
        "--type=scope",
        "--plain",
        "--no-legend",
        "--no-pager",
        prefix + "*.scope",
    )
    for line in out.splitlines():
        unit = line.split()[0].decode("ascii")
        ensure(re.fullmatch(prefix + r"[0-9a-f]{32}\.scope", unit))
        await systemctl("stop", unit)
    ipc.sweep(namespace)
    ensure(not list(ipc.ROOT.glob(ipc.prefix(namespace) + "*")))
    shutil.rmtree(folder)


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
                "ready": installed() and not self.dirty,
                "dirty": self.dirty,
                "machine": machine(),
                "suite": SUITE,
            }
        if action == "cancel":
            if self.running and self.task == msg["task"]:
                if not self.running.cancelling():
                    self.running.cancel()
                await asyncio.gather(self.running, return_exceptions=True)
            ensure(not self.dirty)
            return {}
        if action == "cleanup":
            ensure(not self.running)
            for folder in self.folder.glob("run-*"):
                await ensure_clean(folder)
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
        folder = self.folder / ("run-" + uuid4().hex)
        folder.mkdir(mode=0o700)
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
                entries = {}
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
                    candidate = download.result()
                    if isinstance(candidate, md.Release):
                        release = candidate
                        combination = expected(release, machine())
                    else:
                        release = None
                        combination = candidate["combo"]
                        atomic(folder / "local.json", candidate)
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
            if not combination:
                return {"error": "file_mismatch"}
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
                "-IB",
                str(ROOT / "tests/check_acceptance.py"),
                str(os.getpid()),
                cwd=folder,
                env=environment(folder) | {"CURIO_MU_REQUIRE_NATIVE": "1"},
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
            try:
                assert child.stdout is not None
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
                await finish_io(asyncio.create_task(ensure_clean(folder)))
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
