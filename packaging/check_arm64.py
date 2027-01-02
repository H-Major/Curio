"""Exercise the native tools in an extracted ARM64 trial build without accounts."""

import asyncio
import os
import subprocess
import sys
import tempfile
from pathlib import Path

root = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(root / "app/backend/src"))

import httpx

import node_runtime
from harness_versions import download, files, metadata, staging, storage, upstream, wheel
from isolation import platforms


async def extract(client, work, component, package):
    folder = work / component
    item = files.Artifact(component, package, metadata.system())
    with tempfile.TemporaryFile() as archive:
        async with download.request(client, item, "official", 0, item.size - 1) as response:
            async for chunk in response.aiter_bytes():
                archive.write(chunk)
                if archive.tell() > item.size:
                    raise ValueError(f"Oversized {component} package")
        if not item.valid(archive):
            raise ValueError(f"Invalid {component} package")
        if component == "dsh":
            item = files.Artifact(component, wheel.measured(archive, item), item.platform)
        if component == "antigravity":
            staging.extract_google(archive, folder, item)
        else:
            staging.unpack(archive, folder, item)
    return storage.executable(folder, component)


async def main():
    target = metadata.system()
    windows = sys.platform == "win32"
    assert target == platforms.required().machine() == ("windows-arm64" if windows else "linux-arm64")
    node = node_runtime.ensure()
    assert node == root / "runtime/node" / ("node.exe" if windows else "node")
    key = bytes.fromhex(metadata.PUBLIC.read_text().strip())
    catalog = metadata.verify(metadata.EMBEDDED.read_bytes(), key).signed
    releases = {r.harness: r for r in catalog.releases if r.platform == target}
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        env = {"HOME": tmp, "PATH": os.defpath, "DSH_HOME": str(work / "dsh-home")}
        components = ["cli", "adapter", "opencode", "antigravity"]
        if windows:
            env.update(SystemRoot=os.environ["SystemRoot"], USERPROFILE=tmp, TEMP=tmp, TMP=tmp,
                       APPDATA=tmp, LOCALAPPDATA=tmp)
        else:
            components.append("dsh")  # Only Linux ARM64 has a native dsh wheel.
        async with httpx.AsyncClient(timeout=90) as client:
            for component in components:
                print(f"Checking {component} on {target}", flush=True)
                if component == "antigravity":
                    package = await upstream.google(client, target)
                elif component == "dsh":
                    package = await upstream.dsh_package(client, target, "0.3.0rc2")
                elif component == "adapter":
                    package = releases["codex"].adapter
                else:
                    package = releases["codex" if component == "cli" else component].program
                binary = await extract(client, work, component, package)
                if component == "cli":
                    env["CODEX_PATH"] = str(binary)
                command = [node, binary] if component == "adapter" else [binary]
                result = subprocess.run(
                    [*command, "--version"], cwd=work, env=env, timeout=45,
                    capture_output=True, text=True,
                )
                output = (result.stdout + result.stderr).strip()
                print(output[:500], flush=True)
                result.check_returncode()
                if package.version not in output:
                    raise ValueError(f"{component} expected {package.version}")


if __name__ == "__main__":
    asyncio.run(main())
