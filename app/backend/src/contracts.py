from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


ApiErrorCode = str
RunExecutionStatus = Literal[
    "queued", "running", "cancelling", "completed", "failed", "cancelled", "interrupted"
]
VisibleRunStatus = RunExecutionStatus


class UsageFields(Contract):
    context: bool
    five_hour: bool
    week: bool


class Patch(Contract):
    auxiliary_model: str | None = None
    auxiliary_effort: str | None = None
    model: str | None = None
    effort: str | None = None
    first_use_confirmed: bool = False
    search_enabled: bool = True
    codex_path: str = ""
    acp_adapter_path: str = ""


class ApiErrorPayload(Contract):
    code: ApiErrorCode
    message: str
    retryable: bool
    details: dict | None = None


class TreeSummary(Contract):
    id: str
    title: str
    root_branch_id: str
    revision: int
    branch_count: int
    created_at: str
    updated_at: str


class ActiveRunBrief(Contract):
    run_id: str
    status: RunExecutionStatus
    visible_status: VisibleRunStatus
    has_pending_approval: bool


class BranchNodeSummary(Contract):
    id: str
    tree_id: str
    parent_branch_id: str | None
    source_message_version_id: str | None
    title: str
    depth: int
    created_at: str
    updated_at: str
    active_run: ActiveRunBrief | None
    last_visible_status: VisibleRunStatus | None


class TreeDetail(Contract):
    id: str
    title: str
    root_branch_id: str
    revision: int
    created_at: str
    updated_at: str
    branches: list[BranchNodeSummary]


class CreateTreeRequest(Contract):
    title: str = Field(pattern=r"\S")


class CreateTreeResponse(Contract):
    tree: TreeSummary
    root_branch: BranchNodeSummary


class RenameRequest(Contract):
    title: str = Field(pattern=r"\S")
    revision: int


class RenameTreeResponse(Contract):
    id: str
    title: str
    revision: int
    updated_at: str


class RenameBranchResponse(Contract):
    id: str
    tree_id: str
    title: str
    revision: int
    updated_at: str


class AnchorInput(Contract):
    message_version_id: str
    start_offset: int
    end_offset: int
    exact_text: str
    prefix: str
    suffix: str
    normalization_version: int


class AnchorRecord(AnchorInput):
    id: str
    child_branch_id: str
    child_branch_title: str
    created_at: str


class PendingApproval(Contract):
    approval_id: str
    run_id: str
    branch_id: str
    capability: str
    description: str | None = None
    expires_at: str


class RunSnapshot(Contract):
    branch_id: str
    run_id: str
    message_id: str
    answer_version_id: str
    seq: int
    status: RunExecutionStatus
    visible_status: VisibleRunStatus
    text: str
    completed_version_id: str | None
    pending_approval: PendingApproval | None
    error: ApiErrorPayload | None
    model: str | None
    effort: str | None
    updated_at: str


class MessageVersionDetail(Contract):
    id: str
    message_id: str
    branch_id: str
    role: Literal["user", "assistant"]
    version_index: int
    raw_text: str
    normalized_text: str
    normalization_version: int
    model: str | None
    effort: str | None
    search_enabled: bool
    status: VisibleRunStatus
    error: ApiErrorPayload | None
    run_id: str | None
    created_at: str
    anchors: list[AnchorRecord]


class BranchTurn(Contract):
    question_message_id: str
    question_version_id: str
    question_text: str
    question_created_at: str
    can_regenerate: bool
    regenerate_disabled_reason: str | None
    active_answer_version_id: str | None
    answer_versions: list[MessageVersionDetail]


class BranchSourceInfo(Contract):
    parent_branch_id: str
    parent_branch_title: str
    anchor: AnchorRecord


class BranchDetail(Contract):
    id: str
    tree_id: str
    parent_branch_id: str | None
    title: str
    revision: int
    session_generation: int
    current_tip_version_id: str | None
    source: BranchSourceInfo | None
    turns: list[BranchTurn]
    active_run: RunSnapshot | None


class Excerpt(Contract):
    text: str
    truncated: bool


class PreviewTurn(Contract):
    question_message_id: str
    question: Excerpt
    answer: Excerpt | None
    visible_status: VisibleRunStatus
    run_id: str
    seq: int


class BranchPreview(Contract):
    branch_id: str
    tree_id: str
    revision: int
    source_quote: Excerpt | None
    first_turn: PreviewTurn | None
    latest_turn: PreviewTurn | None


class HistoricalTurn(Contract):
    question_message_id: str
    question_text: str
    question_created_at: str
    answer_version: MessageVersionDetail | None


class VersionLookupResponse(Contract):
    version: MessageVersionDetail
    branch_id: str
    tree_id: str
    is_historical: bool
    question_message_id: str | None
    question_text: str | None
    question_created_at: str | None
    subsequent_turns: list[HistoricalTurn]


class CreateChildBranchRequest(Contract):
    revision: int
    title: str = ""
    anchor: AnchorInput
    question: str = Field(pattern=r"\S")
    model: str | None
    effort: str | None


class CreateChildBranchAccepted(Contract):
    request_id: str
    status: Literal["preparing"]


class AsyncRequestStatus(Contract):
    request_id: str
    status: Literal["preparing", "ready", "failed"]
    stage_message: str | None = None
    tree_id: str | None = None
    branch_id: str | None = None
    run_id: str | None = None
    revision: int | None = None
    error: ApiErrorPayload | None = None


class SubmitQuestionRequest(Contract):
    question: str = Field(pattern=r"\S")
    tip_version_id: str | None
    model: str | None
    effort: str | None


class SubmitQuestionAccepted(Contract):
    run_id: str
    branch_id: str
    question_message_id: str
    question_version_id: str
    answer_version_id: str


class RegenerateMessageRequest(Contract):
    answer_version_id: str
    model: str | None = None
    effort: str | None = None


class RegenerateAccepted(Contract):
    run_id: str
    branch_id: str
    answer_version_id: str


class RetryRunAccepted(Contract):
    run_id: str
    branch_id: str
    answer_version_id: str


class CancelRunRequest(Contract):
    displayed_seq: int = Field(ge=0)


class ApprovalReplyRequest(Contract):
    decision: Literal["allow_once", "deny"]


class ApprovalReplyResponse(Contract):
    approval_id: str
    decision: Literal["allow_once", "deny"]
    resolved_at: str


class GlobalSettings(Contract):
    auxiliary_model: str | None
    auxiliary_effort: str | None
    model: str | None
    effort: str | None
    first_use_confirmed: bool
    search_enabled: bool
    codex_path: str
    acp_adapter_path: str


class EffortOption(Contract):
    value: str
    label: str


class ModelCapability(Contract):
    id: str
    label: str
    supports_effort: bool
    efforts: list[EffortOption]
    effort_disabled_reason: str | None = None
    available: bool


class CapabilitiesResponse(Contract):
    connection_status: Literal["connected", "disconnected", "error"]
    connection_message: str | None
    auth_status: Literal["authenticated", "unauthenticated", "unknown"]
    auth_account: str | None
    default_model: str | None
    default_effort: str | None
    models: list[ModelCapability]
    supported_usage_fields: UsageFields
    checked_at: str


class ContextUsage(Contract):
    last_remaining_percent: int | None = None
    seq: int
    remaining_percent: int | None


class QuotaUsage(Contract):
    pool_id: str
    seq: int
    five_hour_percent: float | None
    week_percent: float | None


class UsageSnapshot(Contract):
    branch_id: str
    generation: int
    context: ContextUsage
    quota: QuotaUsage


class ExportBranch(Contract):
    id: str
    parent_branch_id: str | None
    title: str
    source_anchor: AnchorRecord | None
    turns: list[BranchTurn]
    summary: str
    active_tip_id: str | None
    versions: list[dict]


class TreeExportPayload(Contract):
    export_version: int
    exported_at: str
    tree: TreeSummary
    branches: list[ExportBranch]


class BackupRecord(Contract):
    id: str
    created_at: str
    schema_version: str
    compatible: bool
    tree_count: int
    branch_count: int
    size_bytes: int
    note: str | None = None


class RestoreBackupRequest(Contract):
    confirm: Literal[True]


class RestoreBackupResponse(Contract):
    restored_backup_id: str
    restored_at: str
    tree_count: int


class WsSubscribeMessage(Contract):
    type: Literal["subscribe"]
    branch_ids: list[str]


class WsUnsubscribeMessage(Contract):
    type: Literal["unsubscribe"]
    branch_ids: list[str]


class WsSubscribedEvent(Contract):
    type: Literal["subscribed"]
    branch_ids: list[str]


class WsRunDeltaEvent(Contract):
    type: Literal["run.delta"]
    branch_id: str
    run_id: str
    seq: int
    delta: str


class WsRunStatusEvent(Contract):
    type: Literal["run.status"]
    branch_id: str
    run_id: str
    seq: int
    status: RunExecutionStatus
    visible_status: VisibleRunStatus
    completed_version_id: str | None = None
    error: ApiErrorPayload | None = None


class WsApprovalRequestedEvent(Contract):
    type: Literal["approval.requested"]
    branch_id: str
    run_id: str
    seq: int
    approval_id: str
    capability: str
    description: str | None = None
    expires_at: str


class WsTreeChangedEvent(Contract):
    type: Literal["tree.changed"]
    tree_id: str
    revision: int
    reason: str | None = None


class WsUsageUpdatedEvent(Contract):
    type: Literal["usage.updated"]
    branch_id: str
    generation: int
    context: ContextUsage
    quota: QuotaUsage


client_events = TypeAdapter(
    Annotated[WsSubscribeMessage | WsUnsubscribeMessage, Field(discriminator="type")]
)
server_events = TypeAdapter(
    Annotated[
        WsSubscribedEvent
        | WsRunDeltaEvent
        | WsRunStatusEvent
        | WsApprovalRequestedEvent
        | WsTreeChangedEvent
        | WsUsageUpdatedEvent,
        Field(discriminator="type"),
    ]
)
