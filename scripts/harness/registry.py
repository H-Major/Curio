"""Query public release metadata and verify bytes, without trusting upstream URLs."""

import asyncio
import json
import re
import tempfile
from functools import wraps
from pathlib import Path

import httpx
from pydantic import TypeAdapter

from codex_programs import artifacts
from db import Fault
from harness_versions import download, files, staging, storage
from harness_versions import metadata as md
from harness_versions.models import Installation
from opencode import installer

from .reports import PLATFORMS, check, reason

NPM = "https://registry.npmjs.org/"
GOOGLE = (
    "https://antigravity-cli-auto-updater-974169037036.us-central1.run.app/manifests/"
)
GH = "https://api.github.com/repos/anomalyco/opencode/releases/"
VERIFY_VERSION = TypeAdapter(md.Version)


def retry_transient(request):
    """Do not mistake a short network outage for removal or changed bytes."""

    @wraps(request)
    async def run(*args, **kwargs):
        for attempt in range(3):
            try:
                return await request(*args, **kwargs)
            except (httpx.TransportError, TimeoutError, httpx.HTTPStatusError) as exc:
                if attempt == 2 or (
                    isinstance(exc, httpx.HTTPStatusError)
                    and exc.response.status_code not in (502, 503, 504)
                ):
                    raise
                await asyncio.sleep(0.5 * (attempt + 1))
        raise AssertionError("unreachable")

    return run


@retry_transient
async def metadata(client: httpx.AsyncClient, url: str):
    async with client.stream("GET", url, follow_redirects=False) as response:
        response.raise_for_status()
        data = bytearray()
        async for block in response.aiter_bytes():
            data.extend(block)
            check(len(data) <= 8 * 1024**2, "audit: oversized upstream response")
    return json.loads(data)


@retry_transient
async def google(client: httpx.AsyncClient, platform: str):
    """Treat the official manifest as untrusted. Reconstruct the entire URL."""
    check(platform in PLATFORMS, "audit: invalid platform")
    slug = platform.replace("x64", "amd64").replace("-", "_")
    data = await metadata(client, GOOGLE + slug + ".json")
    version = VERIFY_VERSION.validate_python(data["version"])
    match = re.search(r"/antigravity-cli/[0-9.]+-([1-9][0-9]{8,19})/", data["url"])
    check(match, "audit: missing Google build")
    assert match
    url = files.google_path(platform, version, match[1])
    check(url == data["url"], "audit: unexpected Google path")
    response = await client.head(
        url, headers={"Accept-Encoding": "identity"}, follow_redirects=False
    )
    response.raise_for_status()
    check(response.status_code == 200, "audit: unexpected Google status")
    return md.Package(
        origin="google",
        version=version,
        build=match[1],
        checksum=data["sha512"],
        size=int(response.headers["content-length"]),
        entry="0" * 64,
        mirror=False,
    )


async def latest(client: httpx.AsyncClient, harness: md.Harness):
    if harness == "codex":
        cli, adapter = await asyncio.gather(
            *(
                metadata(client, NPM + package + "/latest")
                for package in ("@openai/codex", "@agentclientprotocol/codex-acp")
            )
        )
        return {
            "cli": VERIFY_VERSION.validate_python(cli["version"]),
            "adapter": VERIFY_VERSION.validate_python(adapter["version"]),
        }
    data = await metadata(client, GH + "latest")
    check(not data["prerelease"] and not data["draft"], "audit: unstable release")
    return {
        "opencode": VERIFY_VERSION.validate_python(data["tag_name"].removeprefix("v"))
    }


@retry_transient
async def npm_size(client: httpx.AsyncClient, path: str):
    async with client.stream(
        "GET",
        NPM + path,
        headers={"Range": "bytes=0-0", "Accept-Encoding": "identity"},
        follow_redirects=False,
    ) as r:
        r.raise_for_status()
        match = re.fullmatch(r"bytes 0-0/([0-9]+)", r.headers.get("content-range", ""))
        return (
            int(match[1])
            if r.status_code == 206 and match
            else int(r.headers.get("content-length", "0"))
        )


async def npm(
    client: httpx.AsyncClient, component: md.Component, platform: str, version: str
):
    path = files.registry_path(component, platform, version)
    name, filename = path.split("/-/")
    value = filename.removeprefix(name.split("/")[1] + "-").removesuffix(".tgz")
    info = await metadata(client, NPM + name + "/" + value)
    check(
        info["version"] == value and info["name"] == name,
        "audit: unexpected npm version",
    )
    integrity = info["dist"]["integrity"]
    check(integrity.startswith("sha512-"), "audit: missing SHA-512")
    size = await npm_size(client, path)
    return md.Package(
        origin="npm",
        version=version,
        checksum=integrity[7:],
        size=size,
        entry="0" * 64,
        mirror=False,
    )


async def github(client: httpx.AsyncClient, platform: str, version: str):
    info = await metadata(client, GH + "tags/v" + version)
    check(
        info["tag_name"] == "v" + version
        and not info["prerelease"]
        and not info["draft"],
        "audit: unexpected GitHub version",
    )
    name = "opencode-" + files.archive_name(platform)
    assets = [a for a in info["assets"] if a["name"] == name]
    check(
        len(assets) == 1 and (assets[0].get("digest") or "").startswith("sha256:"),
        "audit: missing GitHub release digest",
    )
    return md.Package(
        origin="github",
        version=version,
        checksum=assets[0]["digest"][7:],
        size=assets[0]["size"],
        entry="0" * 64,
        mirror=False,
    )


async def sources(client: httpx.AsyncClient, base: md.Envelope, platform: str):
    items = {}
    for release in base.signed.releases:
        if release.platform != platform:
            continue
        pairs = list(release.components().items())
        if release.alternate:
            pairs.append(("opencode", release.alternate))
        for key, p in pairs:
            item = files.Artifact(key, p, platform)
            for route in ("official", "domestic") if p.mirror else ("official",):
                items[f"{key} {p.version} {p.origin} {route}"] = (item, route)
    sem = asyncio.Semaphore(5)

    @retry_transient
    async def read_origin(item, route):
        async with sem, download.request(client, item, route, 0, 0) as r:
            if r.status_code == 200 and r.headers.get("content-length"):
                check(
                    int(r.headers["content-length"]) == item.size,
                    "audit: size changed",
                )
            async for chunk in r.aiter_bytes():
                if chunk:
                    return "ok"
            return "empty"

    async def probe(item, route):
        try:
            return await read_origin(item, route)
        except httpx.HTTPStatusError as exc:
            return f"HTTP {exc.response.status_code}"
        except (httpx.HTTPError, TimeoutError, ValueError, Fault, OSError) as exc:
            return reason(exc)

    return dict(
        zip(
            items,
            await asyncio.gather(*(probe(*pair) for pair in items.values())),
            strict=True,
        )
    )


async def retrieve(client, folder: Path, item: files.Artifact, *, mirror=False):
    """Use only one origin per check. A mirror must independently pass the official digest."""
    route = "domestic" if mirror else "official"
    target = folder / (item.key + "." + route)
    if target.is_file():
        with target.open("rb") as stream:
            if await asyncio.to_thread(item.valid, stream):
                return target
    with target.open("w+b") as stream:
        async with asyncio.timeout(1200):
            for attempt in range(3):
                try:
                    await download.receive(
                        client,
                        item,
                        stream,
                        route,
                        Installation(),
                        0,
                        detect_slow=False,
                        segmented=attempt == 0,
                    )
                    break
                except (httpx.TransportError, TimeoutError):
                    if attempt == 2:
                        raise
                    await asyncio.sleep(1)
        check(
            await asyncio.to_thread(item.valid, stream),
            "audit: archive digest mismatch",
        )
    return target


async def retrieve_previous(client, folder: Path, old: md.Release, warnings: list[str]):
    """A missing primary address must not prevent testing a signed local rollback."""
    for key, package in old.components().items():
        options = [(package, False)]
        if package.mirror:
            options.append((package, True))
        if old.alternate:
            options.append((old.alternate, False))
            if old.alternate.mirror:
                options.append((old.alternate, True))
        for i, (candidate, mirror) in enumerate(options):
            artifact = files.Artifact(key, candidate, old.platform)
            try:
                if mirror:
                    await retrieve(client, folder, artifact, mirror=True)
                else:
                    await retrieve(client, folder, artifact)
            except (httpx.HTTPError, TimeoutError) as exc:
                if i + 1 == len(options):
                    raise
                warnings.append(
                    f"{key} 旧版下载失败 ({reason(exc)})，尝试已验证的其他来源"
                )
            else:
                break


def extract(path: Path, folder: Path, item: files.Artifact):
    with path.open("rb") as stream:
        if item.target == "antigravity":
            staging.extract_google(stream, folder, item)
        elif item.target == "opencode":
            installer.extract(stream, folder, item)
        else:
            artifacts.extract(stream, folder)
    return files.entry_digest(storage.executable(folder, item.target))


async def tested_package(
    client,
    folder: Path,
    component: md.Component,
    platform: str,
    package: md.Package,
    warnings: list[str],
):
    item = files.Artifact(component, package, platform)
    archive = await retrieve(client, folder, item)
    entry = await asyncio.to_thread(
        extract, archive, folder / (item.key + ".files"), item
    )
    mirror = False
    if package.origin == "npm":
        try:
            await retrieve(client, folder, item, mirror=True)
            mirror = True
        except (httpx.HTTPError, TimeoutError, ValueError, Fault, OSError) as exc:
            warnings.append(f"{component} 国内镜像未采用 ({reason(exc)})")
    return package.model_copy(update={"entry": entry, "mirror": mirror})


async def inspect(
    client: httpx.AsyncClient,
    old: md.Release,
    versions,
    folder: Path,
    warnings: list[str],
):
    platform = old.platform

    async def inspect_npm(key: md.Component):
        package = await npm(client, key, platform, versions[key])
        return await tested_package(client, folder, key, platform, package, warnings)

    info = old.model_dump()
    if old.harness == "codex":
        info["program"] = await inspect_npm("cli")
        info["adapter"] = await inspect_npm("adapter")
    else:
        asset = await github(client, platform, versions["opencode"])
        github_package = await tested_package(
            client, folder, "opencode", platform, asset, warnings
        )
        try:
            primary = await inspect_npm("opencode")
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code != 404:
                raise
            warnings.append("npm 平台包尚未发布，仅采用 GitHub")
            primary = github_package
        info["program"] = primary
        info["alternate"] = github_package if primary != github_package else None
    return md.Release.model_validate(info)


async def confirm(releases: list[md.Release]):
    """Re-read metadata and rehash the reviewed bytes. Never unpack or execute on the signing host."""
    async with httpx.AsyncClient(timeout=30) as client:
        with tempfile.TemporaryDirectory(prefix="curiotree-review-") as directory:
            root = Path(directory)
            for release in releases:
                pairs = list(release.components().items())
                if release.alternate:
                    pairs.append(("opencode", release.alternate))
                for key, package in pairs:
                    item = files.Artifact(key, package, release.platform)
                    actual = await (
                        npm(client, key, item.platform, package.version)
                        if package.origin == "npm"
                        else google(client, item.platform)
                        if package.origin == "google"
                        else github(client, item.platform, package.version)
                    )
                    check(
                        actual.key == item.key
                        and actual.size == item.size
                        and actual.version == package.version
                        and actual.build == package.build,
                        "文件发生变化，必须重新测试和审核",
                    )
                    await retrieve(client, root, item)
                    if package.mirror:
                        await retrieve(client, root, item, mirror=True)
