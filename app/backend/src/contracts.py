from typing import Annotated, Any, Literal, TypedDict

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


ApiErrorCode = str
RunExecutionStatus = Literal[
    "queued", "running", "cancelling", "completed", "failed", "cancelled", "interrupted"
]
VisibleRunStatus = RunExecutionStatus
ResponseVerbosity = Literal["default", "concise", "balanced", "detailed"]


class UsageFields(Contract):
    context: bool
    five_hour: bool
    week: bool
    monthly: bool = False


class Combo(Contract):
    model: str
    effort: str | None


class NodePreference(Combo):
    development_id: str | None = Field(default=None, exclude_if=lambda v: v is None)
    preference_revision: int
    harness_id: str | None = None


class Defaults(Contract):
    model: str | None
    effort: str | None
    hidden_models: list[str] = Field(default_factory=list)
    visible_models: dict[str, list[str]] = Field(default_factory=dict)


class TitleConfig(Combo):
    harness_id: str
    source: str | None = None
    connection_id: str | None = None


class SummaryConfig(Contract):
    harness_id: str
    model: str
    # Keep the two-field representation for 0013 account settings and fixed models.
    effort: str | None = Field(default=None, exclude_if=lambda value: value is None)


class Compression(Contract):
    phase: Literal["batch", "merge", "validate"]
    completed_batches: int
    total_batches: int
    calls_used: int
    elapsed_ms: int
    progress: int


class HarnessOverride(Contract):
    development_id: str | None = Field(default=None, exclude_if=lambda v: v is None)
    harness_id: str | None = None


class Preferences0013(Contract):
    """Stored account preferences read only by the 0013 migration."""

    title_config: TitleConfig | None = None
    branch_summary: SummaryConfig | None = None
    harness_preferences: dict[str, Defaults] = Field(default_factory=dict)
    hidden_models: list[Annotated[str, Field(min_length=1)]] = Field(
        default_factory=list
    )
    auxiliary_model: str | None = None
    auxiliary_effort: str | None = None
    model: str | None = None
    effort: str | None = None
    first_use_confirmed: bool = False
    search_enabled: bool = True
    response_verbosity: ResponseVerbosity = "default"


class ApiErrorPayload(Contract):
    code: ApiErrorCode
    message: str
    retryable: bool
    details: dict | None = None


def error_responses(*extra: int) -> dict[int | str, dict[str, Any]]:
    """Register the common error component once per route for OpenAPI.

    FastAPI builds a separate field for each supplementary 'model'. These
    fields describe errors, while the boundary validates the actual responses.
    """
    result: dict[int | str, dict[str, Any]] = {401: {"model": ApiErrorPayload}}
    ref = f"#/components/schemas/{ApiErrorPayload.__name__}"
    for status in sorted({403, 404, 409, 413, 415, 422, 428, 429, 503, *extra}):
        result[status] = {"content": {"application/json": {"schema": {"$ref": ref}}}}
    return result


class ActiveRunBrief(Contract):
    run_id: str
    status: RunExecutionStatus
    visible_status: VisibleRunStatus
    has_pending_approval: bool


UnreadKind = Literal["completed", "danger"]


class SessionModel(Contract):
    native_id: str = Field(max_length=256)
    label: str | None = Field(default=None, max_length=256, exclude_if=lambda v: v is None)


class BranchNodeSummary(Contract):
    sidebar_model_info: SessionModel | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    sidebar_model: str | None = None
    draft_harness_id: str | None = Field(default=None, exclude_if=lambda v: v is None)
    harness_id: str | None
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
    todo: bool = Field(default=False, exclude_if=lambda v: not v)
    unread: UnreadKind | None = None
    event_version: int = 0


class CatalogSnapshot(Contract):
    library_id: str
    catalog_revision: int
    server_time: str


class WorkingDirectory(Contract):
    id: str
    path: str
    environment: str


class QuestionChoices(Contract):
    last_harness_id: str
    by_harness: dict[str, Combo]


IconColor = Annotated[str, Field(pattern=r"^#[0-9A-Fa-f]{6}$")]


class Project(Contract):
    used_at: str | None = Field(default=None, exclude_if=lambda v: v is None)
    icon_color: IconColor
    question_choices: QuestionChoices | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    has_terminals: bool = Field(default=False, exclude_if=lambda v: not v)
    development: WorkingDirectory | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    id: str
    title: str
    state: Literal["active", "archived"]
    archived_at: str | None
    tree_count: int
    branch_count: int
    unread_danger_count: int = 0
    unread_completed_count: int = 0
    created_at: str
    updated_at: str


class CatalogOperation(Contract):
    id: str
    kind: Literal["archive_project", "delete_project", "delete_tree"]
    target_id: str
    project_id: str
    target_title: str | None
    state: Literal["open", "superseded", "expired", "undone", "finalized"]
    created_at: str
    expires_at: str


class ArchivedChat(Contract):
    id: str
    title: str
    revision: int


class VoiceHint(Contract):
    ready: bool
    settings_revision: int
    enabled: bool
    downloading: bool


class TreeSummary(Contract):
    used_at: str | None = Field(default=None, exclude_if=lambda v: v is None)
    project_id: str
    root: BranchNodeSummary
    id: str
    title: str
    root_branch_id: str
    revision: int
    branch_count: int
    unread_descendant_danger: int = 0
    unread_descendant_completed: int = 0
    created_at: str
    updated_at: str


class SidebarRow(Contract):
    used_at: str | None = Field(default=None, exclude_if=lambda v: v is None)
    tree_id: str
    branch_id: str
    draft_id: str | None


class FlatPage(Contract):
    total: int
    rows: list[SidebarRow]
    branches: list[BranchNodeSummary]


class Trees(CatalogSnapshot):
    flat: FlatPage | None
    project_id: str
    trees: list[TreeSummary]
    chat_draft: TreeSummary | None
    root_child_draft_tree_ids: list[str]


class SidebarPage(Trees):
    partial: bool


class Projects(CatalogSnapshot):
    voice: VoiceHint | None = None
    projects: list[Project]
    has_chats: bool
    archived_chats: list[ArchivedChat]
    operations: list[CatalogOperation]
    pending_delete_count: int
    sidebar: list[SidebarPage] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )


class LegacyTitles(Contract):
    tree_title: str | None
    root_title: str | None


class Impact(CatalogSnapshot):
    terminal_count: int = Field(default=0, exclude_if=lambda v: not v)
    development: bool = Field(default=False, exclude_if=lambda v: not v)
    action: Literal["archive_project", "delete_project", "delete_tree"]
    project_id: str
    project_title: str
    tree_id: str | None
    tree_title: str | None
    tree_revision: int | None
    tree_count: int
    branch_count: int
    draft_count: int
    attachment_count: int
    active_run_count: int
    impact_digest: str


class ProjectBinding(Contract):
    project_id: str
    development_id: str


class CatalogResult(CatalogSnapshot):
    imported_projects: dict[str, ProjectBinding] = Field(
        default_factory=dict, exclude_if=lambda value: not value
    )
    reused: bool = False
    replayed: bool
    target_id: str
    project: Project | None
    tree: TreeSummary | None
    root_branch: BranchNodeSummary | None
    operation: CatalogOperation | None


class ProjectOrder(Contract):
    project_ids: list[str]
    moved_project_id: str | None = None


class MoveTree(Contract):
    source_project_id: str
    target_project_id: str


class ProjectTitle(Contract):
    title: str = Field(pattern=r"\S")


class ProjectColor(Contract):
    icon_color: IconColor | Literal["random"]


class NewProject(ProjectTitle):
    import_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    working_directory: str | None = Field(default=None, min_length=1, max_length=4096)


class ProjectImport(ProjectTitle):
    import_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    working_directory: str = Field(min_length=1, max_length=4096)


class ImportProjects(Contract):
    imports: list[ProjectImport] = Field(min_length=1, max_length=64)


class TreeDetail(CatalogSnapshot):
    project_id: str
    id: str
    title: str
    root_branch_id: str
    revision: int
    created_at: str
    updated_at: str
    branches: list[BranchNodeSummary]


class CreateTreeRequest(Contract):
    project_id: str
    harness_id: str | None
    title: str = Field(pattern=r"\S")
    reuse_blank: bool = False


class RenameRequest(Contract):
    title: str = Field(pattern=r"\S")
    revision: int


class RenameBranchResponse(Contract):
    id: str
    tree_id: str
    title: str
    revision: int
    updated_at: str


class AnswerAnchor(Contract):
    kind: Literal["answer"]
    message_version_id: str


class SelectionAnchor(Contract):
    kind: Literal["selection"] = "selection"
    message_version_id: str
    start_offset: int
    end_offset: int
    exact_text: str
    prefix: str
    suffix: str
    normalization_version: int


AnchorInput = AnswerAnchor | SelectionAnchor


class AnchorInfo(Contract):
    id: str
    child_branch_id: str
    child_branch_title: str
    created_at: str


class AnswerAnchorRecord(AnchorInfo, AnswerAnchor):
    pass


class SelectionAnchorRecord(AnchorInfo, SelectionAnchor):
    pass


AnchorRecord = AnswerAnchorRecord | SelectionAnchorRecord


class PendingApproval(Contract):
    can_approve: bool | None = Field(default=None, exclude_if=lambda v: v is None)
    approval_id: str
    run_id: str
    branch_id: str
    capability: str
    persistent: bool = False
    description: str | None = None
    expires_at: str


class Attachment(Contract):
    attachment_id: str
    name: str
    extension: str
    media_type: str
    size_bytes: int
    availability: Literal["available", "missing"]
    preview_kind: Literal["image", "text", "pdf", "none"]


class Material(Attachment):
    source_guidance_item_id: str | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    source_run_id: str | None = Field(default=None, exclude_if=lambda v: v is None)
    source_answer_version_id: str | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    origin: Literal["new", "inherited", "generated"]
    source_branch_id: str
    source_question_message_id: str
    source_question_version_id: str


class SessionDevice(Contract):
    library: str
    machine: str


class ConnectedDevices(Contract):
    peers: list[SessionDevice] = Field(max_length=32)


class SessionIdentity(Contract):
    name: str
    model: SessionModel | None = Field(default=None, exclude_if=lambda v: v is None)
    directory_name: str | None = Field(default=None, exclude_if=lambda v: v is None)


class SessionCandidate(SessionIdentity):
    machine: str | None = Field(default=None, exclude_if=lambda v: v is None)
    address: str
    device: str
    project: str
    project_id: str
    tree_id: str
    # Older peers may omit the color. Keep explicit null on output for chats.
    icon_color: str | None = None
    updated_at: str
    reference: str | None = Field(default=None, exclude_if=lambda v: v is None)


class SessionLabel(SessionIdentity):
    project: str | None = Field(default=None, exclude_if=lambda v: v is None)
    icon_color: str | None = Field(default=None, exclude_if=lambda v: v is None)
    remote_device: str | None = Field(default=None, exclude_if=lambda v: v is None)


class SessionMessage(SessionLabel):
    direction: Literal["shared", "sent", "received", "failure"]
    content: str
    references: list[str]
    reference_sessions: list[SessionLabel] = Field(
        default_factory=list, exclude_if=lambda v: not v
    )


class QuestionFiles(Contract):
    session_message: SessionMessage | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    question_version_id: str
    attachments: list[Attachment]
    focus_attachment_ids: list[str]


class UploadRecord(Contract):
    upload_id: str
    name: str
    size_bytes: int
    state: Literal["reserved", "uploading", "ready", "failed"]
    attachment: Attachment | None
    error: ApiErrorPayload | None


class ChildDraftSummary(Contract):
    draft_id: str
    branch_id: str
    draft_revision: int
    updated_at: str


class PathSpan(Contract):
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    kind: Literal["file", "directory"]


def validate_spans(text: str, spans: list[PathSpan]):
    last = 0
    for span in spans:
        if not last <= span.start < span.end <= len(text):
            raise ValueError("invalid path_spans")
        last = span.end


class PathFields(Contract):
    path_spans: list[PathSpan] = Field(default_factory=list, exclude_if=lambda v: not v)


class DraftRecord(PathFields):
    harness_id: str | None = None
    draft_id: str
    branch_id: str
    kind: Literal["question", "child"]
    anchor: AnchorInput | None
    question: str
    title: str
    model: str | None
    effort: str | None
    focus_attachment_ids: list[str]
    uploads: list[UploadRecord]
    draft_revision: int
    updated_at: str
    preparing_request_id: str | None
    is_stale: bool


class CreateDraftRequest(Contract):
    kind: Literal["question", "child"]
    anchor: AnchorInput | None = None


class PatchDraftRequest(Contract):
    path_spans: list[PathSpan] = Field(default_factory=list)
    harness_id: str | None = None
    question: str | None = None
    title: str | None = None
    model: str | None = None
    effort: str | None = None
    focus_attachment_ids: list[str] | None = None


class ReserveUploadRequest(Contract):
    name: str
    size_bytes: int


class BranchAttachmentsResponse(Contract):
    branch_id: str
    tip_version_id: str | None
    items: list[Material]
    available_count: int


class ItemFiles(Contract):
    attachments: list[Attachment]
    focus_attachment_ids: list[str]


class Guidance(PathFields):
    session_message: SessionMessage | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    item_id: str
    ordinal: int
    question: str
    question_files: ItemFiles
    delivery: Literal["accepted", "observed"]
    answer_offset: int = Field(default=0, ge=0)
    created_at: str


class RunSnapshot(PathFields):
    guidance: list[Guidance] = Field(default_factory=list, exclude_if=lambda v: not v)
    accepting_guidance: bool = Field(default=False, exclude_if=lambda v: not v)
    can_cancel: bool | None = Field(default=None, exclude_if=lambda v: v is None)
    tool_activity: Literal["search", "attachment"] | None = None
    compression: Compression | None = None
    harness_id: str | None = None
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
    question_files: QuestionFiles
    updated_at: str


class TraceFileSummary(Contract):
    path: str
    additions: int
    deletions: int
    created: bool = False


class MessageDisplay(Contract):
    execution_id: str | None = Field(default=None, exclude_if=lambda v: v is None)
    execution_summary: dict[str, int] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    sent_messages: list[SessionMessage] = Field(
        default_factory=list, exclude_if=lambda v: not v
    )
    changed_files: list[TraceFileSummary] = Field(
        default_factory=list, exclude_if=lambda v: not v
    )
    guidance: list[Guidance] = Field(default_factory=list, exclude_if=lambda v: not v)
    answer_files: list[Attachment] = Field(
        default_factory=list, exclude_if=lambda v: not v
    )
    file_warnings: list[str] = Field(default_factory=list, exclude_if=lambda v: not v)
    harness_id: str | None = None
    id: str
    message_id: str
    branch_id: str
    role: Literal["user", "assistant"]
    version_index: int
    normalization_version: int
    model: str | None
    effort: str | None
    search_enabled: bool
    status: VisibleRunStatus
    error: ApiErrorPayload | None
    run_id: str | None
    created_at: str
    anchors: list[AnchorRecord]


class MessageVersionDetail(MessageDisplay, PathFields):
    raw_text: str
    normalized_text: str


class TurnFields(PathFields):
    question_message_id: str
    question_version_id: str
    question_created_at: str
    question_files: QuestionFiles
    can_regenerate: bool
    regenerate_disabled_reason: str | None
    active_answer_version_id: str | None


class BranchTurn(TurnFields):
    question_text: str
    answer_versions: list[MessageVersionDetail]


class BranchSourceInfo(Contract):
    origin: Literal["harness_switch"] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    parent_harness_id: str | None = Field(default=None, exclude_if=lambda v: v is None)
    parent_branch_id: str
    parent_branch_title: str
    anchor: AnchorRecord


class SwitchTurn(PathFields):
    branch_id: str
    harness_id: str
    question_message_id: str
    question_version_id: str
    question_created_at: str
    question_text: str
    question_files: QuestionFiles
    answer: MessageVersionDetail
    source: BranchSourceInfo | None


class SwitchPage(Contract):
    library_id: str
    branch_id: str
    revision: int
    items: list[SwitchTurn]
    has_before: bool
    has_after: bool


class BranchFields(Contract):
    harness_id: str | None
    next_model: str | None
    next_effort: str | None
    preference_revision: int
    tree_id: str
    parent_branch_id: str | None
    title: str
    revision: int
    session_generation: int
    current_tip_version_id: str | None
    unread: UnreadKind | None = None
    event_version: int = 0


class BranchTodo(Contract):
    todo: bool


class BranchTodoResponse(CatalogSnapshot, BranchTodo):
    project_id: str
    tree_id: str


class MarkBranchReadRequest(Contract):
    event_version: int = Field(ge=0)


class MarkBranchReadResponse(Contract):
    branch_id: str
    event_version: int
    read_version: int
    unread: UnreadKind | None


class QueueMeta(Contract):
    queue_revision: int = 0
    has_queue_items: bool = False


class BranchDetail(BranchFields, QueueMeta):
    id: str
    source: BranchSourceInfo | None
    turns: list[BranchTurn]
    active_run: RunSnapshot | None


class BranchHead(BranchFields):
    total_turns: int = Field(ge=0)
    first_question_version_id: str | None


class AnswerIndex(Contract):
    question_version_id: str | None = Field(default=None, exclude_if=lambda v: v is None)
    id: str
    version_index: int
    run_id: str | None
    status: VisibleRunStatus


class SyncTurn(TurnFields):
    position: int = Field(ge=1)
    versions: list[AnswerIndex]
    display: MessageDisplay | None


class SyncQuestion(Contract):
    question_version_id: str
    question_text: str


class SyncAnswer(Contract):
    id: str
    raw_text: str
    normalized_text: str


class BranchResetChanges(Contract):
    head: BranchHead
    source: BranchSourceInfo | None
    turns: list[SyncTurn]
    questions: list[SyncQuestion]
    answers: list[SyncAnswer]
    removed: list[str]
    active_run: RunSnapshot | None


# Omitted keys preserve the previous value. Only source and active_run can be cleared.
class BranchDeltaChanges(TypedDict, total=False):
    head: BranchHead
    source: BranchSourceInfo | None
    turns: list[SyncTurn]
    questions: list[SyncQuestion]
    answers: list[SyncAnswer]
    removed: list[str]
    active_run: RunSnapshot | None


class BranchSyncTarget(Contract):
    version_id: str
    question_version_id: str
    view: Literal["current", "history"]


class BranchActivityResponse(QueueMeta):
    library_id: str
    branch_id: str
    active_run: RunSnapshot | None


class BranchSyncEnvelope(QueueMeta):
    auto_workspace: dict | None = Field(default=None, exclude_if=lambda v: v is None)
    timelines: list[dict] | None = Field(default=None, exclude_if=lambda v: v is None)
    timeline_snapshots: list[dict] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    library_id: str
    branch_id: str
    base: str | None
    token: str
    target: BranchSyncTarget | None
    drafts_empty: bool | None = None


class BranchReset(BranchSyncEnvelope):
    kind: Literal["reset"]
    changes: BranchResetChanges


class BranchDelta(BranchSyncEnvelope):
    kind: Literal["delta"]
    changes: BranchDeltaChanges


class BranchSame(BranchSyncEnvelope):
    kind: Literal["same"]


BranchSyncResponse = Annotated[
    BranchReset | BranchDelta | BranchSame, Field(discriminator="kind")
]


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


class HistoricalTurn(PathFields):
    question_message_id: str
    question_text: str
    question_created_at: str
    question_files: QuestionFiles
    answer_version: MessageVersionDetail | None


class VersionLookupResponse(PathFields):
    version: MessageVersionDetail
    branch_id: str
    tree_id: str
    is_historical: bool
    question_message_id: str | None
    question_text: str | None
    question_created_at: str | None
    question_files: QuestionFiles
    subsequent_turns: list[HistoricalTurn]


class SubmittedText(PathFields):
    question: str = Field(pattern=r"\S")

    @model_validator(mode="after")
    def _validate_spans(self):
        validate_spans(self.question, self.path_spans)
        return self


class _DraftTupleMixin(SubmittedText):
    draft_id: str | None = None
    draft_revision: int | None = None
    attachment_ids: list[str] | None = None
    focus_attachment_ids: list[str] | None = None

    @model_validator(mode="after")
    def _validate_draft_tuple(self):
        vals = (
            self.draft_id,
            self.draft_revision,
            self.attachment_ids,
            self.focus_attachment_ids,
        )
        present = sum(v is not None for v in vals)
        if present not in (0, 4):
            raise ValueError(
                "draft_id, draft_revision, attachment_ids, focus_attachment_ids must all be provided together"
            )
        if present == 4:
            assert (
                self.attachment_ids is not None
                and self.focus_attachment_ids is not None
            )
            if len(self.attachment_ids) != len(set(self.attachment_ids)):
                raise ValueError("duplicate attachment_ids")
            if len(self.focus_attachment_ids) != len(set(self.focus_attachment_ids)):
                raise ValueError("duplicate focus_attachment_ids")
        return self


class CreateChildBranchRequest(_DraftTupleMixin):
    references: list[str] = Field(
        default_factory=list, max_length=20, exclude_if=lambda v: not v
    )
    origin: Literal["harness_switch"] | None = None
    development_id: str | None = Field(default=None, exclude_if=lambda v: v is None)
    harness_id: str | None = None
    revision: int
    title: str = ""
    anchor: AnchorInput
    model: str | None = None
    effort: str | None = None
    response_verbosity: ResponseVerbosity | None = None


class CreateChildBranchAccepted(Contract):
    request_id: str
    status: Literal["preparing"]


class AsyncRequestStatus(Contract):
    can_cancel: bool | None = Field(default=None, exclude_if=lambda v: v is None)
    seq: int = 0
    compression: Compression | None = None
    request_id: str
    status: Literal["preparing", "ready", "failed"]
    stage_message: str | None = None
    tree_id: str | None = None
    branch_id: str | None = None
    run_id: str | None = None
    revision: int | None = None
    error: ApiErrorPayload | None = None


class SubmitQuestionRequest(_DraftTupleMixin):
    references: list[str] = Field(
        default_factory=list, max_length=20, exclude_if=lambda v: not v
    )
    development_id: str | None = Field(default=None, exclude_if=lambda v: v is None)
    harness_id: str | None = None
    tip_version_id: str | None
    model: str | None = None
    effort: str | None = None
    response_verbosity: ResponseVerbosity | None = None


class SubmitQuestionAccepted(Contract):
    run_id: str
    branch_id: str
    question_message_id: str
    question_version_id: str
    answer_version_id: str


class RegenerateMessageRequest(Contract):
    development_id: str | None = Field(default=None, exclude_if=lambda v: v is None)
    harness_id: str | None = None
    answer_version_id: str
    model: str | None = None
    effort: str | None = None
    response_verbosity: ResponseVerbosity | None = None


class RegenerateAccepted(Contract):
    run_id: str
    branch_id: str
    answer_version_id: str


class QuestionEdit(SubmittedText):
    # An explicit empty list removes formatting without changing the question.
    path_spans: list[PathSpan] = Field(default_factory=list)
    removed_attachment_ids: list[str] = Field(default_factory=list, max_length=10)


class RetryRunRequest(HarnessOverride):
    edit: QuestionEdit | None = None


class RetryRunAccepted(Contract):
    run_id: str
    branch_id: str
    answer_version_id: str


QueueOperation = Literal[
    "queue_add",
    "queue_steer",
    "queue_withdraw",
    "queue_restore",
    "queue_resume",
    "queue_resolve",
]


class QueueAdd(_DraftTupleMixin):
    references: list[str] = Field(
        default_factory=list, max_length=20, exclude_if=lambda v: not v
    )
    development_id: str | None = None
    tip_version_id: str | None
    effort: str | None = None
    response_verbosity: ResponseVerbosity | None = None
    queue_revision: int = Field(ge=0)
    expected_run_id: str | None
    prefer_steer: bool = Field(default=False, exclude_if=lambda v: not v)
    harness_id: str
    model: str


class QueueChange(Contract):
    queue_revision: int = Field(ge=0)


class QueueSteer(QueueChange):
    expected_run_id: str


class QueueResume(QueueChange):
    after_run_id: str | None
    tip_version_id: str | None


class QueueResolve(QueueChange):
    restore_if_empty: bool = True
    decision: Literal["skip", "recover_draft"]


class QueueWithdraw(QueueChange):
    restore_if_empty: bool = False


class QueueItem(PathFields):
    item_id: str
    position: int
    state: Literal["waiting", "withdrawn", "preparing", "steering", "uncertain"]
    question: str
    harness_id: str
    model: str
    effort: str | None
    response_verbosity: ResponseVerbosity
    question_files: ItemFiles
    can_withdraw: bool
    can_steer: bool
    can_control: bool
    steer_unavailable_reason: str | None
    target_run_id: str | None
    preparation_request_id: str | None


class QueueSnapshot(Contract):
    branch_id: str
    library_id: str
    queue_revision: int
    paused: bool
    reason: str | None
    after_run_id: str | None
    tip_version_id: str | None
    items: list[QueueItem]
    withdrawn: list[QueueItem]


class QueueReceipt(Contract):
    operation: QueueOperation
    request_id: str
    branch_id: str
    queue_revision: int
    item_id: str | None = None
    target_run_id: str | None = None
    draft_id: str | None = None
    draft_revision: int | None = None


class QueueProgress(Contract):
    state: str
    current_branch_id: str
    item_id: str | None
    run_id: str | None
    answer_version_id: str | None
    preparation_request_id: str | None
    reason: str | None


class QueueCommandReceipt(Contract):
    status: Literal["accepted"]
    receipt: QueueReceipt
    progress: QueueProgress


class ReceiptQuery(Contract):
    operation: Literal["questions", "children", "regenerate", "retry"] | QueueOperation
    close_if_missing: bool = False


class CommandReceipt(Contract):
    status: Literal["accepted"]
    receipt: SubmitQuestionAccepted | CreateChildBranchAccepted | RegenerateAccepted


class UnacceptedCommand(Contract):
    status: Literal["missing", "closed"]


class CancelRunRequest(Contract):
    displayed_seq: int = Field(ge=0)


class ApprovalReplyRequest(Contract):
    decision: Literal["allow_once", "allow_always", "deny"]


class ApprovalReplyResponse(Contract):
    approval_id: str
    decision: Literal["allow_once", "allow_always", "deny"]
    resolved_at: str


class ModelChoice(Combo):
    harness_id: str


class HarnessPreferences(Contract):
    default: Combo | None
    hidden_models: list[str]


class HarnessUpdate(Contract):
    default: Combo | None = None
    hidden_models: list[str] = Field(default_factory=list)


ApprovalMode = Literal["auto", "manual"]


class PersonalSettingsV2(Contract):
    approval_mode: ApprovalMode = "auto"
    voice_input: bool | None = None
    preferences_version: Literal[2]
    settings_revision: int = Field(ge=1)
    first_use_confirmed: bool
    last_root_harness_id: str | None
    last_root_combo: Combo | None = None
    search_enabled: bool
    response_verbosity: ResponseVerbosity = "default"
    harness_preferences: dict[str, HarnessPreferences]
    title_config: ModelChoice | None
    branch_summary: ModelChoice | None
    configuration_model: ModelChoice | None = None


class ComposerChoice(Contract):
    project_id: str
    harness_id: str
    model: str | None
    effort: str | None


class PersonalPatchV2(Contract):
    composer_choice: ComposerChoice | None = None
    approval_mode: ApprovalMode = "auto"
    voice_input: bool | None = None
    search_enabled: bool = True
    response_verbosity: ResponseVerbosity = "default"
    harness_preferences: dict[str, HarnessUpdate] = Field(default_factory=dict)
    title_config: ModelChoice | None = None
    branch_summary: ModelChoice | None = None
    configuration_model: ModelChoice | None = None
    confirm_selection: ModelChoice | None = None


class EffortOption(Contract):
    value: str
    label: str


class FilesCapability(Contract):
    enabled: bool
    max_new_files: int
    max_file_bytes: int
    reader_ready: bool
    ocr_ready: bool
    read_events: bool
    extensions: list[str]
    source_extensions: list[str]


class CatalogPage(Contract):
    revision: str
    next_cursor: str | None
    complete: bool


CatalogState = Literal["ready", "refreshing", "loading", "stale", "failed"]


class PersonalModel(Contract):
    equivalent_model: str | None = Field(default=None, exclude_if=lambda v: v is None)
    catalog_state: CatalogState = "ready"
    catalog_error: str | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    default_effort: str | None = None
    catalog_status: Literal["listed", "unconfirmed", "observed"] = "listed"
    native: bool = Field(default=False, exclude_if=lambda value: not value)
    id: str
    label: str
    supports_effort: bool
    efforts: list[EffortOption]
    effort_source: Literal["imported", "native", "fallback", "manual"] | None = None
    original_efforts: list[str] | None = None
    effort_disabled_reason: str | None = None
    available: bool
    connection_id: str | None = None
    connection_label: str | None = None
    source: str | None = None
    native_id: str | None = None
    billing: str | None = None
    pool_id: str | None = None
    supported_usage_fields: UsageFields | None = None
    context_window: int | None = None


class HarnessFields(Contract):
    harness_id: str
    search_available: bool = True
    supports_logout: bool = False
    connection_status: Literal["connected", "disconnected", "error"]
    connection_message: str | None
    auth_status: Literal["authenticated", "unauthenticated", "unknown"]
    auth_account: str | None
    default_model: str | None
    default_effort: str | None
    supported_usage_fields: UsageFields
    files: FilesCapability | None = None
    checked_at: str


class HarnessFeatures(Contract):
    connections: Literal["single", "multiple"]
    group_by: Literal["flat", "provider", "connection"]
    methods: list[str]
    custom_endpoint: bool
    edit_efforts: bool
    verify_tools: bool


class ModelV2(PersonalModel):
    supports_summary: bool
    supports_title: bool


class AccountHarnessV2(HarnessFields):
    discovery_pending: bool = Field(default=False, exclude_if=lambda v: not v)
    discovery_attempt: int | None = Field(default=None, exclude_if=lambda v: v is None)
    discovery_limit: int | None = Field(default=None, exclude_if=lambda v: v is None)
    program_detected: bool | None = Field(default=None, exclude_if=lambda v: v is None)
    connection_labels: list[str] = Field(default_factory=list, exclude_if=lambda v: not v)
    automatic_setup: bool = Field(default=False, exclude_if=lambda v: not v)
    development_available: bool = Field(default=False, exclude_if=lambda v: not v)
    development_files: FilesCapability | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    catalog_state: CatalogState = "ready"
    catalog: CatalogPage | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    models: list[ModelV2]
    global_enabled: bool
    personal_enabled: bool
    available: bool
    reason: str | None
    display_name: str
    icon_key: str
    features: HarnessFeatures


class ProgramPreview(Contract):
    version: str
    source: Literal["managed", "host"]
    desktop: bool


class ConnectionPreview(Contract):
    alias: str
    enabled: bool
    needs_reauth: bool


class NativePreview(Contract):
    alias: str
    state: str
    models: int


class ModelPreview(Contract):
    id: str
    label: str
    native_id: str | None = None
    connection_label: str | None = None
    source: str | None = None
    supports_effort: bool
    efforts: list[EffortOption]


class HarnessPreview(Contract):
    program: ProgramPreview | None
    connections: list[ConnectionPreview]
    native: list[NativePreview] = Field(default_factory=list)
    models: list[ModelPreview] = Field(default_factory=list)


class CapabilitiesV2(Contract):
    queue_prefer_steer: bool = True
    settings_previews: dict[str, HarnessPreview] = Field(default_factory=dict, exclude_if=lambda v: not v)
    progressive_discovery: bool = Field(default=False, exclude_if=lambda value: not value)
    activation_pending: bool = Field(default=False, exclude_if=lambda value: not value)
    native_enabled: bool = Field(default=False, exclude_if=lambda value: not value)
    harnesses: list[AccountHarnessV2]


class PersonalConnection(Contract):
    id: str
    revision: int
    alias: str
    kind: str
    provider: str
    enabled: bool
    remote_allowed: Literal[True] = True  # Read-only compatibility for older clients.
    needs_reauth: bool
    pending_approval: bool
    endpoint_id: str | None


class PersonalPage(Contract):
    harness_id: str
    enabled: bool
    revision: int
    connections: list[PersonalConnection]


class ContextUsage(Contract):
    initial: bool = False
    last_remaining_percent: int | None = None
    seq: int
    remaining_percent: int | None


class QuotaQuery(Contract):
    harness_id: str = Field(min_length=1, max_length=64)
    model: str = Field(min_length=1, max_length=4096)


class QuotaUsage(Contract):
    supported_usage_fields: UsageFields | None = None
    pool_id: str
    seq: int
    five_hour_percent: float | None
    week_percent: float | None
    monthly_percent: float | None = None
    fresh_until: dict[str, int] = Field(default_factory=dict)
    resets_at: dict[str, int] = Field(default_factory=dict)
    expires_at: dict[str, int] = Field(default_factory=dict)


class UsageSnapshot(Contract):
    branch_id: str
    generation: int
    context: ContextUsage
    quota: QuotaUsage


class BackupRecord(Contract):
    id: str
    created_at: str
    schema_version: str
    compatible: bool
    format: Literal["bundle_v2"]
    attachment_count: int
    missing_count: int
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
    attachment_count: int
    missing_count: int


class WsAuthMessage(Contract):
    machine_activity: Literal[1] | None = None
    type: Literal["auth"]
    session_id: str
    csrf_token: str
    library_id: str


class WsAuthOk(Contract):
    branch_viewing: Literal[1] = 1
    question_queue: Literal[1] = 1
    type: Literal["auth.ok"] = "auth.ok"
    library_id: str


class WsSubscribeMessage(Contract):
    question_queue: Literal[1] | None = None
    type: Literal["subscribe"]
    branch_ids: list[str]


class WsUnsubscribeMessage(Contract):
    type: Literal["unsubscribe"]
    branch_ids: list[str]


class WsBranchViewingMessage(Contract):
    type: Literal["branch.viewing"]
    branch_ids: list[str] = Field(max_length=2)


class WsSubscribedEvent(Contract):
    type: Literal["subscribed"]
    branch_ids: list[str]


class WsRunDeltaEvent(Contract):
    type: Literal["run.delta"]
    branch_id: str
    run_id: str
    seq: int
    delta: str


class WsRunReplaceEvent(Contract):
    type: Literal["run.replace"]
    branch_id: str
    run_id: str
    seq: int
    text: str


class WsQueueChanged(QueueMeta):
    type: Literal["queue.changed"]
    branch_id: str
    moved_to_branch_id: str | None = None
    item_id: str | None = None


class WsRunGuidance(Contract):
    type: Literal["run.guidance"]
    branch_id: str
    run_id: str
    seq: int
    guidance: Guidance


class WsRunStatusEvent(Contract):
    accepting_guidance: bool = False
    resolved_approval_id: str | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    can_cancel: bool | None = Field(default=None, exclude_if=lambda v: v is None)
    tool_activity: Literal["search", "attachment"] | None = None
    compression: Compression | None = None
    type: Literal["run.status"]
    branch_id: str
    run_id: str
    seq: int
    status: RunExecutionStatus
    visible_status: VisibleRunStatus
    completed_version_id: str | None = None
    error: ApiErrorPayload | None = None


class WsApprovalRequestedEvent(Contract):
    can_approve: bool | None = Field(default=None, exclude_if=lambda v: v is None)
    type: Literal["approval.requested"]
    branch_id: str
    run_id: str
    seq: int
    approval_id: str
    capability: str
    persistent: bool = False
    description: str | None = None
    expires_at: str


class WsApprovalModeChangedEvent(Contract):
    type: Literal["approval_mode.changed"]
    settings_revision: int


class WsClientUpdate(Contract):
    type: Literal["client_update.changed"]
    revision: int


class WsUpdateCapability(Contract):
    type: Literal["client_update.capability_changed"]


class WsRestartPrepare(Contract):
    type: Literal["service.restart_prepare"]
    request_id: str
    expires_at: str


class WsRestartCancel(Contract):
    type: Literal["service.restart_cancelled"]
    request_id: str


class WsCapabilitiesChangedEvent(Contract):
    type: Literal["capabilities.changed"]


class WsCatalogChangedEvent(Contract):
    type: Literal["catalog.changed"]
    library_id: str
    catalog_revision: int
    project_ids: list[str]
    tree_ids: list[str]


class WsTreeChangedEvent(Contract):
    type: Literal["tree.changed"]
    tree_id: str
    revision: int
    reason: str | None = None


class WsBranchUnreadEvent(Contract):
    type: Literal["branch.unread"]
    library_id: str
    project_id: str
    tree_id: str
    branch_id: str
    event_version: int
    unread: UnreadKind | None
    project_unread_danger: int
    project_unread_completed: int
    tree_unread_descendant_danger: int
    tree_unread_descendant_completed: int
    last_visible_status: VisibleRunStatus | None = None
    active_run: ActiveRunBrief | None = None


class WsUsageUpdatedEvent(Contract):
    type: Literal["usage.updated"]
    branch_id: str
    generation: int
    context: ContextUsage
    quota: QuotaUsage


client_events = TypeAdapter(
    Annotated[
        WsSubscribeMessage | WsUnsubscribeMessage | WsBranchViewingMessage,
        Field(discriminator="type"),
    ]
)
class WsSidebarUsed(Contract):
    type: Literal["sidebar.used"]
    project_id: str
    tree_id: str
    item_id: str | None
    used_at: str


class WsBranchActivity(Contract):
    project_id: str
    pending_approval: bool


class WsMachineActivity(Contract):
    running: dict[str, WsBranchActivity] = Field(default_factory=dict)
    type: Literal["machine.activity"]
    library_id: str
    revision: int
    pending_approval: bool
    generating: bool
    unread_failed: bool
    unread_completed: bool


server_events = TypeAdapter(
    Annotated[
        WsSubscribedEvent
        | WsMachineActivity
        | WsSidebarUsed
        | WsRunDeltaEvent
        | WsRunReplaceEvent
        | WsRunStatusEvent
        | WsRunGuidance
        | WsQueueChanged
        | WsApprovalRequestedEvent
        | WsTreeChangedEvent
        | WsCatalogChangedEvent
        | WsBranchUnreadEvent
        | WsApprovalModeChangedEvent
        | WsClientUpdate
        | WsUpdateCapability
        | WsRestartPrepare
        | WsRestartCancel
        | WsCapabilitiesChangedEvent
        | WsUsageUpdatedEvent,
        Field(discriminator="type"),
    ]
)
