"""Select one stable GitHub tag and its matching platform npm package."""

from ..releases import AcceptanceSource


async def resolve(source, version, adapter):
    versions = (
        {source.spec.program.entry: version}
        if version is not None
        else await source.registry.latest(source.client, source.spec.id)
    )
    return versions, None


SOURCE = AcceptanceSource(resolve)
