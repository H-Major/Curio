"""Google's updater serves one build. Historical releases have unprefixed GitHub tags."""

from typing import TYPE_CHECKING

from ..releases import AcceptanceSource, stable

if TYPE_CHECKING:
    from harness_versions import metadata as md

REPOSITORY = "google-antigravity/antigravity-cli"


def archive_url(platform, version):
    if platform != "linux-x64":
        raise ValueError("unsupported historical package platform")
    return f"https://github.com/{REPOSITORY}/releases/download/{stable(version)}/agy_cli_linux_x64.tar.gz"


async def historical(client, platform: str, version: str, metadata) -> "md.Package":
    from harness_versions import metadata as md

    url = archive_url(platform, version)
    data = await metadata(
        client, f"https://api.github.com/repos/{REPOSITORY}/releases/tags/{version}"
    )
    if data["tag_name"] != version or data["draft"] or data["prerelease"]:
        raise ValueError("unexpected Google release")
    assets = [
        a
        for a in data["assets"]
        if a["browser_download_url"] == url
        and a["name"] == url.rsplit("/", 1)[1]
        and a["state"] == "uploaded"
    ]
    if len(assets) != 1 or not (assets[0].get("digest") or "").startswith("sha256:"):
        raise ValueError("missing or ambiguous Google release")
    return md.Package(
        origin="github",
        version=version,
        checksum=assets[0]["digest"][7:],
        size=assets[0]["size"],
        entry="0" * 64,
        mirror=False,
    )


async def resolve(source, version, adapter) -> tuple[dict[str, str], "md.Package"]:
    if version is None:
        package = await source.registry.google(source.client, source.platform)
    else:
        package = await historical(
            source.client, source.platform, version, source.registry.metadata
        )
    return {source.spec.program.entry: package.version}, package


SOURCE = AcceptanceSource(resolve)
