"""Pin both npm components. An exact CLI selector never queries latest CLI."""

from ..releases import AcceptanceSource, stable


async def resolve(source, version, adapter):
    if version is None:
        versions = await source.registry.latest(source.client, source.spec.id)
    else:
        if not adapter:
            package = await source.registry.metadata(
                source.client,
                source.registry.NPM + "@agentclientprotocol/codex-acp/latest",
            )
            adapter = stable(package["version"])
        versions = {"cli": version, "adapter": adapter}
    return versions, None


SOURCE = AcceptanceSource(resolve)
