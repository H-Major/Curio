"""The update channel only accepts published assets from the official repository."""

import re
import time
from uuid import NAMESPACE_URL, uuid5

import httpx

from .network import DIRECT, ProxyInterrupted, update_transport

REPO = "H-Major/Curio"
API = f"https://api.github.com/repos/{REPO}/releases"
PUBLIC = f"https://github.com/{REPO}/releases"
PACKAGES = {
    ("windows-arm64", "inno"): "windows-arm64-setup.exe",
    ("windows-arm64", "portable-zip"): "windows-arm64-portable.zip",
    ("linux-arm64", "appimage"): "linux-aarch64.AppImage",
    ("linux-arm64", "deb"): "linux-arm64.deb",
    ("windows-x64", "inno"): "windows-x64-setup.exe",
    ("windows-x64", "portable-zip"): "windows-x64-portable.zip",
    ("macos-arm64", "dmg"): "macos-arm64.dmg",
    ("linux-x64", "appimage"): "linux-x86_64.AppImage",
    ("linux-x64", "deb"): "linux-amd64.deb",
    ("linux-x64", "tar-gz"): "linux-x86_64.tar.gz",
    ("linux-arm64", "tar-gz"): "linux-arm64.tar.gz",
}


class Limited(Exception):
    def __init__(self, wait):
        self.wait = wait


def status(response):
    if response.status_code in (429, 403):
        retry = response.headers.get("retry-after", "")
        reset = response.headers.get("x-ratelimit-reset", "")
        wait = int(retry) if retry.isdecimal() else 60
        if reset.isdecimal():
            wait = max(wait, int(reset) - int(time.time()) + 2)
        raise Limited(wait)
    response.raise_for_status()


def version_tuple(value):
    return tuple(map(int, value.split(".")))


def upgrade_notes(release):
    # Release bodies start with the download buttons. Show the migration
    # paragraph under the version heading, never raw badge URLs in a dialog.
    body = release.get("body") or ""
    heading = "## [" + release["tag_name"][1:] + "]"
    if heading not in body:
        return ""
    text = body.partition(heading)[2].partition("\n")[2].split("###", 1)[0]
    return text.replace("**", "").replace(chr(96), "").strip()[:600]


def asset(release, meta):
    tag = release["tag_name"]
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag):
        raise ValueError("tag")
    if release["draft"] is not False or not release.get("published_at"):
        raise ValueError("unpublished")
    version = tag[1:]
    name = f"Curio-{version}-{PACKAGES[meta['target'], meta['format']]}"
    matches = [a for a in release["assets"] if a["name"] == name]
    if len(matches) != 1:
        return None
    item = matches[0]
    size = item["size"]
    if (
        item["state"] != "uploaded"
        or type(size) is not int
        or size <= 0
        or item["browser_download_url"] != f"{PUBLIC}/download/{tag}/{name}"
    ):
        return None
    identity = f"{REPO}/{release['id']}/{tag}/{item['id']}/{name}/{size}"
    return {
        "version": version,
        "candidate_id": str(uuid5(NAMESPACE_URL, identity)),
        "format": meta["format"],
        "size_bytes": size,
        "release_url": f"{PUBLIC}/tag/{tag}",
        "upgrade_notes": upgrade_notes(release),
    }


def download_url(candidate, meta):
    version = candidate["version"]
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise ValueError("version")
    name = f"Curio-{version}-{PACKAGES[meta['target'], meta['format']]}"
    return f"{PUBLIC}/download/v{version}/{name}"


class GitHub:
    def __init__(self, meta):
        self.meta = meta
        self.retry_api = 0
        self.client = httpx.AsyncClient(
            headers={
                "User-Agent": "Curio/" + meta["version"],
                "Accept-Encoding": "identity",
            },
            timeout=30,
            follow_redirects=True,
            transport=update_transport(),
        )

    async def request(self, method, url, **options):
        try:
            return await self.client.request(method, url, **options)
        except ProxyInterrupted:
            return await self.client.request(
                method, url, extensions={DIRECT: True}, **options
            )

    async def get_api(self, path, etag=None):
        if time.time() < self.retry_api:
            return None
        response = await self.request(
            "GET", f"{API}/{path}", headers={"If-None-Match": etag} if etag else {}
        )
        if response.status_code == 304 and etag:
            return response
        if response.status_code == 404 and path == "latest":
            return None
        try:
            status(response)
        except Limited as exc:
            self.retry_api = time.time() + exc.wait
            return None
        return response

    async def inspect_asset(self, version):
        response = await self.request(
            "HEAD", download_url({"version": version}, self.meta)
        )
        if response.status_code == 404:
            return None
        status(response)
        size = int(response.headers["content-length"])
        if response.url.scheme != "https" or size <= 0:
            raise ValueError("asset")
        # The asset path is stable across signed URL renewals. Never persist the query.
        identity = f"{REPO}/{version}/{self.meta['format']}/{size}/{response.url.path}"
        return str(uuid5(NAMESPACE_URL, identity)), size

    async def website_latest(self):
        redirect = await self.request("HEAD", f"{PUBLIC}/latest", follow_redirects=False)
        label = redirect.headers.get("location")
        if not redirect.is_redirect or not label:
            raise ValueError("latest redirect")
        url = str(redirect.url.join(label))
        if url == PUBLIC:
            return "unknown", None, None
        match = re.fullmatch(re.escape(PUBLIC) + r"/tag/v([0-9]+\.[0-9]+\.[0-9]+)", url)
        if not match:
            raise ValueError("no stable release")
        version = match[1]
        if version_tuple(version) <= version_tuple(self.meta["version"]):
            return "current", None, None
        info = await self.inspect_asset(version)
        if not info:
            return "missing_asset", None, None
        return (
            "available",
            {
                "candidate_id": info[0],
                "version": version,
                "format": self.meta["format"],
                "size_bytes": info[1],
                "release_url": url,
                "upgrade_notes": "",
            },
            None,
        )

    async def published(self):
        tag = "v" + self.meta["version"]
        response = await self.get_api(f"tags/{tag}")
        if response is None:
            return await self.inspect_asset(tag[1:]) is not None
        release = response.json()
        return release["tag_name"] == tag and asset(release, self.meta) is not None

    async def latest(self, etag=None):
        response = await self.get_api("latest", etag)
        if response is None:
            return await self.website_latest()
        if response.status_code == 304 and etag:
            return None
        status(response)
        release = response.json()
        if release["prerelease"] is not False or release["draft"] is not False:
            raise ValueError("not stable")
        selected = asset(release, self.meta)
        if version_tuple(release["tag_name"][1:]) <= version_tuple(
            self.meta["version"]
        ):
            result, selected = "current", None
        else:
            if selected:
                info = await self.inspect_asset(selected["version"])
                if not info or info[1] != selected["size_bytes"]:
                    raise ValueError("asset changed")
                selected["api_id"] = selected["candidate_id"]
                selected["candidate_id"] = info[0]
            result = "available" if selected else "missing_asset"
        return result, selected, response.headers.get("etag")

    async def chunks(self, candidate, start, *, direct=False):
        size = candidate["size_bytes"]
        url = download_url(candidate, self.meta)
        for attempt in range(2):
            headers = {"Range": f"bytes={start}-"} if start else {}
            async with self.client.stream(
                "GET", url, headers=headers, extensions={DIRECT: direct}
            ) as response:
                if response.status_code == 416 and not attempt:
                    start = 0
                    continue
                status(response)
                if response.url.scheme != "https":
                    raise ValueError("redirect")
                if response.status_code == 200:
                    start = 0
                elif (
                    response.status_code != 206
                    or response.headers.get("content-range")
                    != f"bytes {start}-{size - 1}/{size}"
                ):
                    raise ValueError("range")
                length = response.headers.get("content-length")
                if length and int(length) != size - start:
                    raise ValueError("length")
                yield start
                async for data in response.aiter_bytes(256 * 1024):
                    yield data
                return
