"""Local administrator imports. Candidate IDs never grant access on their own."""

import asyncio
import hmac
import secrets
from itertools import islice
from urllib.parse import urlsplit

from db import Fault, require, uid
from harness_plugins.registry import BUILTINS
from identity.common import revision
from identity.policy import endpoint_url, intranet_target
from personal_credentials import Profile, VaultError
from personal_credentials.safe import encode
from personal_credentials.vault import check_metadata

from . import contracts as dto
from .key_inventory import key_tag, saved, unpack
from .policy import settings

_KEY = secrets.token_bytes(32)


def _scope(actions):
    who, service, h = actions.who, actions.service, actions.h
    service.auth.check_live(who)
    require("host.manage" in who.permissions, "PERMISSION_DENIED", 403)
    spec = BUILTINS.require(h)
    require(spec.local_sources, "NOT_FOUND", 404)
    manifest = actions.vault.list(h)
    version, enabled = settings(service.auth, h)
    require(enabled and manifest.enabled, "PERMISSION_DENIED", 403)
    program = service.programs.get(h)
    require(program and service.driver.supports(h, program), "HARNESS_UNAVAILABLE", 503)
    scope = (
        who.user_id,
        who.session_id,
        h,
        manifest.revision,
        version,
        program.fingerprint,
    )
    return spec, manifest, scope


def _replacement(spec, manifest, profile):
    for item in manifest.connections:
        if spec.features.connections == "single" or (
            spec.routes == "provider"
            and (item.kind, item.provider, item.base_url)
            == (profile.kind, profile.provider, profile.base_url)
        ):
            return item
    return None


def _scan(spec, scope, until, selected=None, *, reveal=False):
    # File and SQLite reads stay outside the event loop and publication locks.
    choices = []
    try:
        for source in islice(spec.local_sources(), 512):
            profile = source.profile
            try:
                if profile.base_url and (
                    len(profile.base_url) > 512
                    or endpoint_url(profile.base_url) != profile.base_url
                ):
                    continue
                if not source.resolve:
                    check_metadata(profile, source.binding)
            except (Fault, VaultError):
                continue
            payload = encode([scope, until, profile.model_dump(), source.binding])
            token = f"{until}." + hmac.digest(_KEY, payload, "sha256").hex()
            if selected is not None and not hmac.compare_digest(token, selected):
                continue
            secret = None
            if reveal:
                profile, secret = source.selected()
                check_metadata(profile, secret)
            choices.append((token, profile, secret))
            if selected is not None:
                break
    except Exception:  # noqa: BLE001 - never propagate paths, parser input or secret material
        raise Fault("LOCAL_CONNECTION_UNAVAILABLE", 422) from None
    require(selected is None or choices, "LOCAL_CONNECTION_CHANGED")
    return choices


async def preview(actions):
    spec, manifest, scope = _scope(actions)
    until = int(actions.service.auth.clock()) + 300
    rows = await asyncio.to_thread(_scan, spec, scope, until)
    require(_scope(actions)[2] == scope, "REVISION_CONFLICT")
    items = []
    for token, profile, _ in rows:
        old = _replacement(spec, manifest, profile)
        items.append(
            dto.LocalItem(
                candidate_id=token,
                name=profile.alias,
                method=profile.purpose,
                base_url=profile.base_url,
                models=len(profile.models),
                replace_id=old.connection_id if old else None,
            )
        )
    return dto.LocalList(revision=manifest.revision, items=items)


async def _selection(actions, candidate_id, match, *, reveal=False):
    spec, manifest, scope = _scope(actions)
    require(revision(match) == manifest.revision, "REVISION_CONFLICT")
    until = int(candidate_id.split(".")[0])
    auth = actions.service.auth
    require(auth.clock() < until, "LOCAL_CONNECTION_CHANGED")
    ((_, profile, secret),) = await asyncio.to_thread(
        _scan, spec, scope, until, candidate_id, reveal=reveal
    )

    def recheck():
        require(
            _scope(actions)[2] == scope and auth.clock() < until,
            "LOCAL_CONNECTION_CHANGED",
        )

    recheck()
    return spec, manifest, profile, secret, recheck


async def _intranet(actions, spec, profile, candidate_id):
    from isolation import proxy

    require(profile.base_url and spec.features.custom_endpoint, "NOT_FOUND", 404)
    url = urlsplit(profile.base_url)
    host, port = url.hostname, url.port or 443
    require(
        host and host not in actions.service.auth.domains, "ENDPOINT_NOT_PUBLIC", 422
    )
    if not spec.local_intranet:
        return None, None
    result = await intranet_target(host, port)
    if result is None:
        return None, None
    try:
        require(proxy.select(host, port) is None, "INTRANET_PROXY", 422)
    except proxy.ProxyError:
        raise Fault("INTRANET_PROXY", 422) from None
    pin = result[1]
    proof = hmac.digest(_KEY, encode(["intranet", candidate_id, pin]), "sha256").hex()
    return pin, proof


async def target(actions, candidate_id, match):
    spec, _, profile, _, recheck = await _selection(actions, candidate_id, match)
    _, proof = await _intranet(actions, spec, profile, candidate_id)
    recheck()
    return dto.LocalTarget(intranet_token=proof)


async def confirm(actions, body, match):
    spec, manifest, profile, secret, recheck = await _selection(
        actions, body.candidate_id, match, reveal=True
    )
    old = _replacement(spec, manifest, profile)
    fields = profile.model_dump()
    if body.intranet_token:
        pin, proof = await _intranet(actions, spec, profile, body.candidate_id)
        recheck()
        require(
            proof and hmac.compare_digest(proof, body.intranet_token),
            "INTRANET_CHANGED",
            422,
        )
        # The personal connection is the entire approval. No shared endpoint row.
        fields.update(endpoint_id=uid(), intranet_pin=pin)
    elif profile.base_url:
        # Only an intranet import needs a separate grant tied to resolved addresses.
        _, proof = await _intranet(actions, spec, profile, body.candidate_id)
        recheck()
        require(not proof, "PERMISSION_DENIED", 403)
        fields.update(endpoint_id=uid(), direct_endpoint=True)
    grant = actions.grant(
        f'"{old.revision}"' if old else match,
        old.connection_id if old else None,
        Profile.model_validate(fields),
        execute=True,
        reauth=True,
    )
    # An explicit import may snapshot a native key, but must not append a
    # second independent connection for the same target and credential.
    if not old and profile.purpose == "api_key":
        tag = key_tag(actions, profile, unpack(actions.h, secret))
        if any(
            row.group == tag and row.enabled for row in saved(actions, grant.check())
        ):
            return actions.page()
    await actions.service.connect(grant, secret)
    return actions.page()
