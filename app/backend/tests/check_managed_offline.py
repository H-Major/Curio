"""Run one signed installation from a read-only archive disk, without a cache.

Use the same isolated HOME and reviewed PATH as check_managed_programs.py.
Only the terminal HTTP transport changes. The application still chooses the
official URL, downloads ranges and verifies every package and installed file.
"""

import argparse
import asyncio
import os
import stat
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx
from check_managed_programs import scenario

from harness_versions.catalog import Catalog
from harness_versions.download import SEGMENT
from harness_versions.files import Artifact


def read(path, size, first, last):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        assert stat.S_ISREG(info.st_mode) and info.st_size == size
        stream.seek(first)
        payload = stream.read(last - first + 1)
        assert len(payload) == last - first + 1
        return payload


def run(root, harness, archives):
    catalog = Catalog(root, antigravity=harness == "antigravity")
    assert not catalog.unavailable, catalog.unavailable
    release = catalog.match(harness)[0]
    items = [
        Artifact(component, package, release.platform)
        for component, package in release.components().items()
    ]
    urls = {httpx.URL(item.url("official")): item for item in items}
    assert len(urls) == len(items)
    remaining = {
        item.key: {
            (first, min(first + SEGMENT, item.size) - 1)
            for first in range(0, item.size, SEGMENT)
        }
        for item in items
    }

    async def serve(_transport, request):
        assert request.method == "GET" and request.url in urls
        assert request.headers["accept-encoding"] == "identity"
        assert not {"cookie", "authorization", "proxy-authorization"} & set(
            request.headers
        )
        item = urls[request.url]
        headers = {}
        if "range" in request.headers:
            prefix, interval = request.headers["range"].split("=", 1)
            assert prefix == "bytes"
            first, last = map(int, interval.split("-"))
            headers["content-range"] = f"bytes {first}-{last}/{item.size}"
        else:
            first, last = 0, item.size - 1
        remaining[item.key].remove((first, last))
        payload = await asyncio.to_thread(
            read, archives / f"{item.key}.part", item.size, first, last
        )
        return httpx.Response(206 if headers else 200, headers=headers, content=payload)

    with patch.object(httpx.AsyncHTTPTransport, "handle_async_request", serve):
        scenario(root, harness, require_approved=True)
    assert all(not pending for pending in remaining.values())
    print(harness, "all official archive ranges verified", sum(i.size for i in items))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--harness", choices=["codex", "antigravity", "opencode"], required=True
    )
    parser.add_argument("--archive-dir", type=Path, required=True)
    options = parser.parse_args()
    with TemporaryDirectory() as folder:
        run(Path(folder), options.harness, options.archive_dir.resolve(strict=True))
