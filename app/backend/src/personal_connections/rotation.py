"""On-demand same-identity rotation within a running ticket's existing fair slot."""

from __future__ import annotations

import asyncio
from dataclasses import replace

from db import Fault, require
from harness_plugins.registry import BUILTINS
from identity.common import Revocation, audit
from personal_credentials import VaultError

from .policy import lookup, target
from .profiles import checked_result
from .timing import inspection


def same_authority(old, item):
    # Waiters and in-flight turns may outlive a sibling's token rotation.
    # This never permits a rollback, identity, model, endpoint or policy change.
    return item == old or (
        old.purpose == "oauth"
        and item.revision > old.revision
        and item.rotation_base_revision == old.execution_revision
        and item
        == old.model_copy(
            update={
                "revision": item.revision,
                "rotation_base_revision": item.rotation_base_revision,
                "credential_ref": item.credential_ref,
            }
        )
    )


def bind(service, vault, ctx):
    """Freeze the exact ciphertext reference for this native invocation."""
    ctx.authorize()
    old = ctx.connection
    h = ctx.harness_id
    require(
        old and ctx.profile == old and vault.owner_id == ctx.owner,
        "PERMISSION_DENIED",
        403,
    )
    item = lookup(vault.list(h), old.connection_id)
    require(same_authority(old, item), "REVISION_CONFLICT")

    def authorize():
        ctx.authorize()
        require(
            not service.closed
            and same_authority(item, lookup(vault.list(h), item.connection_id)),
            "PERMISSION_DENIED",
            403,
        )

    current = replace(ctx, profile=item, connection=item, authorize=authorize)
    target(service.auth, h, item, owner=ctx.owner, remote=ctx.remote)
    # Both reveal and refresh still require the exact revision and reference.
    secret = vault.reveal(
        h,
        item.connection_id,
        expected_revision=item.revision,
        identity_version=item.identity_version,
        remote=ctx.remote,
        authorize=lambda actual: actual == item and authorize() is None,
    )
    return current, secret


def publish(service, vault, current, result, request_id):
    """No device session is retained on background jobs. Audit against the original ticket."""
    auth = service.auth
    item = current.connection
    cid = item.connection_id
    h = current.harness_id

    def detach():
        auth.on_revoke(
            Revocation(
                "connection", user_id=current.owner, harness_id=h, connection_id=cid
            )
        )

    current.authorize()
    with vault.publication(h, detach), auth.store.transaction() as db:
        vault.refresh(
            h,
            cid,
            result.secret,
            expected_revision=item.revision,
            identity_version=item.identity_version,
            identity=result.identity,
            endpoint_id=item.endpoint_id,
            remote=current.remote,
            authorize=lambda actual: actual == item and current.authorize() is None,
        )
        audit(
            db,
            {"curio.request_id": request_id},
            auth.clock(),
            "connection.rotate",
            actor=current.owner,
            target=cid,
        )


async def execution(service, vault, ctx, request_id):
    ctx.authorize()
    if ctx.profile.purpose != "oauth":
        return bind(service, vault, ctx)
    if not ctx.connection or ctx.owner != vault.owner_id:
        raise Fault("PERMISSION_DENIED", 403)
    key = (ctx.owner, ctx.harness_id, ctx.connection.connection_id)
    lock = service.rotations.setdefault(key, asyncio.Lock())
    try:
        async with lock:
            # An explicit check may be waiting for this task's fair slot.
            # Neither queue behind it nor redeem the same refresh token.
            if service.occupied(key):
                raise Fault("REVISION_CONFLICT")
            current, secret = bind(service, vault, ctx)
            if (
                BUILTINS.require(ctx.harness_id).routes == "oauth_key"
                and current.profile.kind == "account"
            ):
                # dsh v1 has no refresh operation or token endpoint. The
                # adapter validates the opaque grant inside the verified
                # invocation, before it can create a client or send anything.
                return current, secret
            # Rotation revalidates the binary before and after a replacement.
            # Neither check can lend any time to the token endpoint.
            async with inspection(
                service.auth.clock, online=25, verify=90, bootstrap=0
            ) as timing:
                result = await service.driver.rotate(
                    replace(current, timing=timing), secret
                )
            current.authorize()
            if result is None:
                return current, secret
            result = checked_result(result, current.profile)
            require(result.secret and result.models is None, "LOGIN_REQUIRED", 403)
            async with service.auth.store.gate:
                publish(service, vault, current, result, request_id)
            return bind(service, vault, ctx)
    except Exception as error:  # Never log rotation requests or upstream output.
        service.failure(
            ctx.owner, request_id, ctx.harness_id, "connection.rotate", "LOGIN_REQUIRED"
        )
        if isinstance(error, (Fault, VaultError)):
            raise
        raise Fault("LOGIN_REQUIRED", 503) from None
