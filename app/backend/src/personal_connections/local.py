"""Two explicit local-administrator actions. Candidate IDs never grant access on their own."""

import asyncio
import hmac
import secrets
from itertools import islice

from db import Fault, require
from harness_plugins.registry import BUILTINS
from identity.common import revision
from identity.policy import endpoint_url
from personal_credentials import Profile, VaultError
from personal_credentials.safe import encode
from personal_credentials.vault import check_metadata

from . import contracts as dto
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


def _scan(spec, scope, until, selected=None):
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
            if selected is None:
                choices.append((token, profile))
            elif hmac.compare_digest(token, selected):
                profile, secret = source.selected()
                check_metadata(profile, secret)
                return profile, secret
    except Exception:  # noqa: BLE001 - never propagate paths, parser input or secret material
        raise Fault("LOCAL_CONNECTION_UNAVAILABLE", 422) from None
    require(selected is None, "LOCAL_CONNECTION_CHANGED")
    return choices


async def preview(actions):
    spec, manifest, scope = _scope(actions)
    until = int(actions.service.auth.clock()) + 300
    rows = await asyncio.to_thread(_scan, spec, scope, until)
    require(_scope(actions)[2] == scope, "REVISION_CONFLICT")
    items = []
    for token, profile in rows:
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


async def confirm(actions, candidate_id, match):
    spec, manifest, scope = _scope(actions)
    require(revision(match) == manifest.revision, "REVISION_CONFLICT")
    until = int(candidate_id.split(".")[0])
    auth = actions.service.auth
    require(auth.clock() < until, "LOCAL_CONNECTION_CHANGED")
    profile, secret = await asyncio.to_thread(_scan, spec, scope, until, candidate_id)
    require(
        _scope(actions)[2] == scope and auth.clock() < until, "LOCAL_CONNECTION_CHANGED"
    )
    old = _replacement(spec, manifest, profile)
    fields = profile.model_dump()
    if profile.base_url:
        row = auth.db.execute(
            "SELECT endpoint_id FROM allowed_endpoints WHERE harness_id=? AND base_url=? AND enabled=1",
            (actions.h, profile.base_url),
        ).fetchone()
        require(row, "PERMISSION_DENIED", 403)
        fields["endpoint_id"] = row[0]
    fields["remote_allowed"] = False
    grant = actions.grant(
        f'"{old.revision}"' if old else match,
        old.connection_id if old else None,
        Profile.model_validate(fields),
        execute=True,
        reauth=True,
    )
    await actions.service.connect(grant, secret)
    return actions.page()
