"""DeepSeek's CLI and Python wheel use different prerelease spellings."""

import re

from ..releases import PART, TRIPLE, AcceptanceSource

LABELS = {"a": "alpha", "b": "beta", "rc": "rc"}


def normalize(value):
    if not isinstance(value, str) or not value:
        raise ValueError("invalid version")
    match = re.fullmatch(
        rf"v?({TRIPLE})(?:(?:-(alpha|beta|rc)\.|(a|b|rc))({PART}))?", value
    )
    if not match:
        raise ValueError("invalid wheel version")
    base, cli, wheel, number = match.groups()
    if number is None:
        return base
    if not base.startswith("0."):
        raise ValueError("unsupported prerelease")
    return f"{base}-{cli or LABELS[wheel]}.{number}"


def wheel_version(version):
    if not version or "-" not in version:
        return version
    base, suffix = version.split("-")
    label, number = suffix.split(".")
    symbol = next(k for k, v in LABELS.items() if v == label)
    return f"{base}{symbol}{number}"


async def resolve(source, version, adapter):
    package = await source.registry.dsh_package(
        source.client, source.platform, wheel_version(version)
    )
    if version is not None and version != package.version:
        raise ValueError("unexpected wheel version")
    return {source.spec.program.entry: package.version}, package


SOURCE = AcceptanceSource(resolve, normalize)
