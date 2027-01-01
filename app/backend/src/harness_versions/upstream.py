"""Fixed official endpoints shared by the release audit and explicit latest installs."""

import asyncio
import json
import re
from functools import wraps

import httpx
from pydantic import TypeAdapter

from . import files
from . import metadata as md


def check(ok, message: str):
    if not ok:
        raise ValueError(message)


NPM = "https://registry.npmjs.org/"
GOOGLE = (
    "https://antigravity-cli-auto-updater-974169037036.us-central1.run.app/manifests/"
)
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
    TypeAdapter(md.Platform).validate_python(platform)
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


@retry_transient
async def dsh_package(
    client: httpx.AsyncClient, platform: str, version: str | None = None
):
    """Build a fixed PyPI URL. The version remains provisional until the runtime test."""
    from harness_versions.wheel import runtime

    tag = md.WHEEL_TAGS.get(platform)
    check(tag, "audit: no supported wheel")
    data = await metadata(
        client,
        "https://pypi.org/pypi/deepseek-harness-runtime-bin/"
        + (version + "/" if version else "")
        + "json",
    )
    check(
        data["info"]["name"] == "deepseek-harness-runtime-bin",
        "audit: unexpected project",
    )
    name = data["info"]["version"]
    check(not version or version == name, "audit: version changed")
    parsed = md.program_version(name)
    check(
        len(parsed.release) == 3 and str(parsed) == name, "audit: invalid wheel version"
    )
    cli = parsed.base_version
    if parsed.pre:
        kind, num = parsed.pre
        cli += "-" + {"rc": "rc", "a": "alpha", "b": "beta"}[kind] + "." + str(num)
    matches = [
        f
        for f in data["urls"]
        if f["filename"] == f"deepseek_harness_runtime_bin-{name}-py3-none-{tag}.whl"
        and not f["yanked"]
        and f["packagetype"] == "bdist_wheel"
    ]
    check(len(matches) == 1, "audit: missing or ambiguous wheel")
    row = matches[0]
    helper = (
        runtime(platform).removesuffix(".exe")
        + "-rg"
        + (".exe" if platform.startswith("windows") else "")
    )
    spec = md.Wheel.model_validate(
        {
            "version": name,
            "location": "/".join(row["url"].split("/")[-4:-1]),
            "tag": tag,
            "bridge": 1,
            "helpers": {helper: "0" * 64},
        }
    )
    pkg = md.Package(
        origin="pypi",
        version=cli,
        wheel=spec,
        size=row["size"],
        checksum=row["digests"]["sha256"],
        entry="0" * 64,
        mirror=True,
    )
    check(
        row["url"] == files.Artifact("dsh", pkg, platform).url("official"),
        "audit: unexpected PyPI location",
    )
    return pkg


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


async def primary(
    client: httpx.AsyncClient, component: str, platform: str
) -> md.Package:
    """Resolve only the selected CLI. Curio manages its internal dependencies."""
    from db import require

    from .catalog import wheel_supported
    from .layout import profile

    TypeAdapter(md.Platform).validate_python(platform)
    match profile(component):
        case "google_cli":
            require(not platform.endswith("-musl"), "INSTALL_UNSUPPORTED", 503)
            return await google(client, platform)
        case "wheel":
            require(wheel_supported(platform), "INSTALL_UNSUPPORTED", 503)
            return await dsh_package(client, platform)
        case "npm_pair" | "github_cli":
            name = "@openai/codex" if component == "cli" else "@opencode/cli"
            data = await metadata(client, NPM + name + "/latest")
            check(data["name"] == name, "unexpected npm package")
            version = VERIFY_VERSION.validate_python(data["version"])
            return await npm(client, component, platform, version)
        case _:
            raise ValueError("unsupported release profile")
