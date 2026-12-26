"""Shared interpretation of the *final* session/prompt reply, never an SSE chunk."""

from pydantic import ValidationError

import answer_files
from db import Fault, require
from harness_plugins import activity as clock


async def prompt_reason(connection, *, steer_with_prompt=False, **params) -> str | None:
    """The pinned ACP SDK drains session updates before validating the enum.

    Recover only an unfamiliar terminal string on this exact response, without
    changing the SDK's global validators or resending a paid request.
    """
    clock.generating()
    try:
        from acp_proxy.steering import sdk_window

        async with sdk_window(
            connection,
            params.get("session_id"),
            parallel=steer_with_prompt,
        ):
            reply = await connection.prompt(**params)
    except ValidationError as exc:
        if exc.title == "PromptResponse" and exc.error_count() == 1:
            error = exc.errors(include_url=False)[0]
            if error["loc"] == ("stopReason",) and error["type"] == "literal_error":
                return error.get("input")
        raise Fault("UNCONFIRMED_COMPLETION", 503) from None
    except (EOFError, ConnectionError):
        raise Fault("UNCONFIRMED_COMPLETION", 503) from None
    return getattr(reply, "stop_reason", None)


def completed(reason: object) -> bool:
    return isinstance(reason, str) and reason in {
        "end_turn",
        "stop",
        "completed",
        "complete",
    }


def finish_reason(reason: object) -> None:
    """Only a positive session terminator can advance the local history."""
    if not isinstance(reason, str):
        raise Fault("UNCONFIRMED_COMPLETION", 503)
    if completed(reason):
        return
    code = {
        "cancelled": "HARNESS_CANCELLED",
        "canceled": "HARNESS_CANCELLED",
        "max_tokens": "OUTPUT_INCOMPLETE",
        "max_turn_requests": "OUTPUT_INCOMPLETE",
        "length": "OUTPUT_INCOMPLETE",
        "refusal": "MODEL_REFUSED",
        "content_filter": "MODEL_REFUSED",
    }.get(reason, "UNCONFIRMED_COMPLETION")
    raise Fault(code, 503)


class Answer:
    """Track whether an adapter delivered assistant text, including corrections."""

    def __init__(self, delta, replace, *, run: clock.Activity | None = None):
        self._delta = delta
        self._replace = replace
        self._run = run
        self.nonempty = False

    def delta(self, text):
        # Some ACP clients turn a failed HTTP response into an assistant
        # message. Never publish that diagnostic, even as partial text.
        if self._run and self._run.generation_error:
            return
        self._delta(text)
        if text:
            clock.progress()
        self.nonempty |= bool(text.strip())

    def replace(self, text):
        if self._run and self._run.generation_error:
            return
        self._replace(text)
        self.nonempty = bool(text.strip())

    def check(self):
        if self._run and self._run.generation_error:
            raise Fault(self._run.generation_error, 503)
        require(self.nonempty or answer_files.awaiting_files(), "EMPTY_RESPONSE", 503)


# These fields describe telemetry or presentation only. Strip them at the
# boundary, including their contents. A client cannot authorize a new option
# by adding it to an otherwise valid envelope.
ANNOTATIONS = frozenset(
    {
        "_meta",
        "metadata",
        "displayName",
        "display_name",
        "annotations",
        "traceId",
        "trace_id",
    }
)


def strip_annotations(payload: dict):
    for key in ANNOTATIONS:
        payload.pop(key, None)
    return payload
