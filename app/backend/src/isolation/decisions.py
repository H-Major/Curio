"""Resource grants for a single account, adapter and model.

Discovery describes channels. A ticket freezes an upper bound. Positive
observations never create channels or widen the current ticket.
"""

from dataclasses import dataclass

from db import require
from harness_plugins.registry import BUILTINS

POLICY_VERSION = 1


@dataclass(frozen=True, slots=True)
class Access:
    read: bool
    search: bool
    read_search: bool
    execution: bool
    delegation: bool


def decide(resources, item, evidence, *, reader, execution=False, function_tools=None):
    if function_tools is False:
        reader = execution = False
    read = "attachments" in resources and reader and evidence["read"] != "unsupported"
    search = (
        "search" in resources
        and evidence["search"] != "unsupported"
        and (item.kind != "custom" or "custom_search" in resources)
    )
    both = (
        read
        and search
        and "combined" in resources
        and evidence["read_search"] != "unsupported"
    )
    return Access(
        read,
        search,
        both,
        execution and "execution" in resources,
        execution and "delegation" in resources,
    )


def check_turn(ctx, turn):
    """Check the exact target and requested channels before launching a worker."""
    model = turn.model
    target = getattr(turn, "target", None)
    require(bool(turn.reader) == bool(turn.token), "PERMISSION_DENIED", 403)
    if target is not None:
        require(
            ctx.connection
            and target.harness_id == ctx.harness_id
            and target.connection_id == ctx.connection.connection_id
            and target.model
            == BUILTINS.require(ctx.harness_id).selection(
                ctx.owner, ctx.connection.connection_id, model
            )
            and target.identity_version == ctx.connection.identity_version
            and target.endpoint_id == ctx.connection.endpoint_id
            and target.agent == model.agent
            and target.connection_revision == ctx.connection.execution_revision
            and target.program_fingerprint == ctx.program.fingerprint
            and target.policy_version == POLICY_VERSION
            and model in ctx.profile.models
            and (not turn.reader or target.read)
            and (not turn.search or target.search)
            and (not turn.images or target.vision)
            and (
                target.purpose == "answer"
                and not turn.private
                or not (turn.search or turn.token or turn.images)
            ),
            "PERMISSION_DENIED",
            403,
        )
    elif turn.reader or turn.search or turn.images:
        # Direct offline diagnostics have no ticket and cannot opt into a trial.
        require(
            model.verified
            and model.program_fingerprint == ctx.program.fingerprint
            and (not turn.reader or model.read_available)
            and (not turn.search or model.search_available)
            and (not (turn.search and turn.reader) or model.read_search_available)
            and (not turn.images or model.vision),
            "PERMISSION_DENIED",
            403,
        )
