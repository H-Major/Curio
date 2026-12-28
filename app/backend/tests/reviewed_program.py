"""Bind native adapter evidence to the exact same tuple as a live workspace."""

import hashlib
from pathlib import Path

from account_programs import Program, approved
from account_programs.qualification import known_version
from isolation.process import machine


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def reviewed(harness: str, entry: Path, *, node=None, acp=None) -> Program:
    fingerprint = digest(entry)
    version = known_version(harness, fingerprint)
    assert version, "Unreviewed test binary"
    candidate = Program(
        harness,
        entry,
        node=node,
        acp=acp,
        fingerprint=fingerprint,
        version=version,
        acp_version="2.14.1" if acp else None,
        artifact_digest=fingerprint,
        runtime_digest=digest(node) if node else None,
        adapter_digest=digest(acp) if acp else None,
    )
    assert approved(candidate, machine()), "Unqualified test combination"
    return candidate


def answer_script(expression, *, shell=False):
    """Write the sentinel using the tool-facing layout under test."""
    from isolation.process import target

    path = (target().paths.outputs / "answer.txt").as_posix()
    if not shell:
        return f"open({path!r},'w').write('ready')\nprint({expression})"
    if target().system == "Windows":
        return f"Set-Content -Encoding ascii '{path}' ready; Write-Output ({expression})"
    return f"echo ready > {path}; echo $(({expression}))"


async def controlled(ctx, secret, model, *, approval_mode=None, approve=None):
    """Exercise a reviewed binary and real operation bridge without a live account."""
    from dataclasses import replace

    from db import uid
    from harness_plugins.registry import BUILTINS
    from isolation.driver import Driver
    from isolation.turn import Turn
    from personal_credentials import Connection
    from workspaces.tasks import Target

    cid = uid()
    assert model.agent
    item = Connection(
        **ctx.profile.model_dump(exclude={"models"}),
        connection_id=cid,
        credential_ref=uid(),
        models=[model],
    )
    ctx = replace(ctx, profile=item, connection=item)
    target = Target(
        "answer",
        ctx.harness_id,
        BUILTINS.require(ctx.harness_id).selection(ctx.owner, cid, model),
        1,
        1,
        cid,
        1,
        endpoint_id=item.endpoint_id,
        connection_revision=1,
        program_fingerprint=ctx.program.fingerprint,
        agent=model.agent,
        execution=True,
        delegation=True,
    )
    output = []
    turn = Turn(
        model,
        None,
        False,
        "parent-only",
        output.append,
        lambda *_: None,
        approve,
        approval_mode=approval_mode,
        target=target,
    )
    original = ctx.program

    class Reviewed(Driver):
        async def verify_program(self, ctx, *, personal=False):
            assert not personal
            ctx.authorize()
            assert ctx.program == original and ctx.connection is item

    from types import SimpleNamespace

    from answer_files import Workspace

    async with Workspace(SimpleNamespace(store=None), None) as workspace:
        workspace.make()
        await Reviewed(None, None).generate(ctx, secret, turn)
        assert (workspace.out / "answer.txt").read_text().strip() == "ready"
    return "".join(output)
