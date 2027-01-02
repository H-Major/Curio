"""Validated, provider-neutral frames shared by live and replay paths."""

from datetime import datetime, timedelta
from typing import Annotated, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    model_validator,
)


class Strict(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


def utc(value: str):
    if datetime.fromisoformat(value).utcoffset() != timedelta():
        raise ValueError("expected UTC")
    return value


Id = Annotated[str, Field(pattern=r"^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$")]
At = Annotated[str, AfterValidator(utc)]
Nat = Annotated[int, Field(ge=0, le=2**53 - 1)]
Pos = Annotated[int, Field(gt=0, le=2**53 - 1)]
Label = Annotated[str, Field(max_length=256)]
Status = Literal[
    "queued", "running", "cancelling", "completed", "failed", "cancelled", "interrupted"
]
Phase = Literal[
    "queued",
    "starting",
    "active",
    "waiting_user",
    "settling",
    "collecting",
    "cancelling",
    "ended",
]


class Head(Strict):
    branch_id: Id
    request_id: Id
    run_id: Id | None
    parent_execution_id: Id | None
    purpose: Literal["answer", "summary", "compression", "title"]
    harness_id: str
    run_seq: Nat | None
    status: Status
    visible_status: Status
    phase: Phase
    started_at: At | None
    finished_at: At | None
    duration_ms: Nat
    ticking: bool
    reason_code: str | None
    completed_version_id: Id | None
    required_count: Nat
    background_count: Nat

    @model_validator(mode="after")
    def check_state(self) -> Self:
        answer = self.purpose == "answer"
        ended = self.status in ("completed", "failed", "cancelled", "interrupted")
        if (
            answer != (self.run_id is not None)
            or answer != (self.run_seq is not None)
            or ended != (self.phase == "ended")
            or ended != (self.finished_at is not None)
            or (ended and self.ticking)
            or (self.completed_version_id is not None)
            != (answer and self.visible_status == "completed")
        ):
            raise ValueError("invalid execution head")
        return self


class Ref(Strict):
    execution_id: Id
    epoch: Id
    cursor: Nat
    head: Head


class Key(Strict):
    item_id: Id
    position: Pos
    revision: Pos
    parent_item_id: Id | None
    agent_id: Id | None


class Text(Strict):
    channel: Literal["assistant", "summary"]
    text: str
    closed: bool


class Append(Strict):
    channel: Literal["assistant", "summary"]
    append: Annotated[str, Field(min_length=1)]


class Tool(Strict):
    kind: Literal[
        "read", "search", "fetch", "edit", "delete", "move", "execute", "other"
    ]
    label: Label
    state: Literal[
        "pending",
        "in_progress",
        "completed",
        "failed",
        "cancelled",
        "interrupted",
        "unconfirmed",
    ]
    exit_code: Annotated[int, Field(ge=-(2**31), lt=2**31)] | None
    duration_ms: Nat | None
    start_ms: Nat | None = None
    end_ms: Nat | None = None
    detail_revision: Nat
    truncated: bool


class Entry(Strict):
    label: Label
    state: Literal["pending", "in_progress", "completed", "skipped", "failed"]


class Plan(Strict):
    entries: list[Entry]


class Job(Strict):
    job_id: Id
    label: Label
    role: Literal["required", "independent", "checking"]
    state: Literal[
        "running",
        "waiting_user",
        "stopping",
        "completed",
        "failed",
        "cancelled",
        "interrupted",
        "unconfirmed",
    ]
    reason_code: str | None


class Image(Strict):
    media_id: Id
    origin: Literal["tool", "assistant", "generated"]
    slot: Nat
    state: Literal["pending", "available", "missing", "expired", "rejected"]
    mime: Literal["image/png", "image/jpeg", "image/webp", "image/gif"] | None
    width: Pos | None
    height: Pos | None
    bytes: Pos | None
    has_thumbnail: bool

    @model_validator(mode="after")
    def available(self) -> Self:
        if self.state == "available" and not all(
            (self.width, self.height, self.mime, self.bytes)
        ):
            raise ValueError("invalid image")
        return self


class Interaction(Strict):
    interaction_id: Id
    kind: Literal["permission", "question", "form", "plan"]
    title: Label
    state: Literal["open", "answered", "denied", "expired", "withdrawn"]
    expires_at: At


class Guidance(Strict):
    queue_item_id: Id
    answer_offset: Nat
    delivery: Literal["accepted", "observed"]


class Notice(Strict):
    level: Literal["info", "warning", "error"]
    code: str
    label: Label


class Turn(Strict):
    type: Literal["turn.started", "turn.updated", "turn.finished", "turn.visibility"]


class TextDelta(Key):
    type: Literal["text.delta"]
    body: Append


class TextChange(Key):
    type: Literal["text.replace", "text.closed"]
    body: Text


class ToolChange(Key):
    type: Literal["tool.started", "tool.updated", "tool.finished"]
    body: Tool


class PlanChange(Key):
    type: Literal["plan.updated"]
    body: Plan


class JobChange(Key):
    type: Literal["agent.updated", "background.updated"]
    body: Job


class ImageChange(Key):
    type: Literal["image.pending", "image.available", "image.unavailable"]
    body: Image


class InteractionChange(Key):
    type: Literal["interaction.requested", "interaction.resolved"]
    body: Interaction


class GuidanceChange(Key):
    type: Literal["guidance.accepted"]
    body: Guidance


class NoticeChange(Key):
    type: Literal["notice.updated"]
    body: Notice


Change = Annotated[
    Turn
    | TextDelta
    | TextChange
    | ToolChange
    | PlanChange
    | JobChange
    | ImageChange
    | InteractionChange
    | GuidanceChange
    | NoticeChange,
    Field(discriminator="type"),
]


class Batch(Strict):
    type: Literal["timeline.batch"]
    v: Literal[1]
    execution_id: Id
    epoch: Id
    from_cursor: Nat
    to_cursor: Pos
    committed_at: At
    head: Head
    changes: Annotated[list[Change], Field(min_length=1)]

    @model_validator(mode="after")
    def sequence(self) -> Self:
        if self.from_cursor + 1 != self.to_cursor:
            raise ValueError("cursor gap")
        for event in self.changes:
            if event.type == "turn.finished" and self.head.phase != "ended":
                raise ValueError("premature finish")
            if (
                isinstance(event, TextChange)
                and event.type == "text.closed"
                and not event.body.closed
            ):
                raise ValueError("text not closed")
        return self


class Invalidate(Strict):
    type: Literal["timeline.invalidate"]
    v: Literal[1]
    branch_id: Id
    execution_id: Id
    epoch: Id
    to_cursor: Nat
    reason: Literal["oversize", "compacted", "epoch_changed", "resync"]


frames = TypeAdapter(Annotated[Batch | Invalidate, Field(discriminator="type")])
