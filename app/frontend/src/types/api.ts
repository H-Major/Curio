/**
 * CurioTree HTTP API 契约类型（严格遵循 接口设计 V1.0 snake_case 约定）
 */

export type ApiErrorCode =
  | 'HISTORICAL_VERSION_READ_ONLY'
  | 'BRANCH_BUSY'
  | 'HAS_DESCENDANT_ANCHOR'
  | 'REVISION_CONFLICT'
  | 'KEY_CONFLICT'
  | 'INVALID_ANCHOR'
  | 'INPUT_TOO_LONG'
  | 'UNSUPPORTED_EFFORT'
  | 'MODEL_UNAVAILABLE'
  | 'CODEX_UNREACHABLE'
  | 'SEARCH_UNAVAILABLE'
  | 'SUMMARY_FAILED'
  | 'PERMISSION_DENIED'
  | 'NOT_FOUND'
  | 'NETWORK_ERROR'
  | 'UNKNOWN_ERROR';

export interface ApiErrorPayload {
  code: ApiErrorCode;
  message: string;
  retryable: boolean;
  details?: Record<string, unknown>;
}

export type RunExecutionStatus =
  | 'queued'
  | 'running'
  | 'cancelling'
  | 'completed'
  | 'failed'
  | 'cancelled'
  | 'interrupted';

export type VisibleRunStatus = RunExecutionStatus;

export interface TreeSummary {
  id: string;
  title: string;
  root_branch_id: string;
  revision: number;
  branch_count: number;
  created_at: string;
  updated_at: string;
}

export interface ActiveRunBrief {
  run_id: string;
  status: RunExecutionStatus;
  visible_status: VisibleRunStatus;
  has_pending_approval: boolean;
}

export interface BranchNodeSummary {
  id: string;
  tree_id: string;
  parent_branch_id: string | null;
  source_message_version_id: string | null;
  title: string;
  depth: number;
  created_at: string;
  updated_at: string;
  active_run: ActiveRunBrief | null;
  last_visible_status: VisibleRunStatus | null;
}

export interface TreeDetail {
  id: string;
  title: string;
  root_branch_id: string;
  revision: number;
  created_at: string;
  updated_at: string;
  branches: BranchNodeSummary[];
}

export interface CreateTreeRequest {
  title: string;
}

export interface CreateTreeResponse {
  tree: TreeSummary;
  root_branch: BranchNodeSummary;
}

export interface RenameRequest {
  title: string;
  revision: number;
}

export interface RenameTreeResponse {
  id: string;
  title: string;
  revision: number;
  updated_at: string;
}

export interface RenameBranchResponse {
  id: string;
  tree_id: string;
  title: string;
  revision: number;
  updated_at: string;
}

export interface AnchorInput {
  message_version_id: string;
  start_offset: number;
  end_offset: number;
  exact_text: string;
  prefix: string;
  suffix: string;
  normalization_version: number;
}

export interface AnchorRecord extends AnchorInput {
  id: string;
  child_branch_id: string;
  child_branch_title: string;
  created_at: string;
}

export interface PendingApproval {
  approval_id: string;
  run_id: string;
  branch_id: string;
  capability: string;
  description?: string;
  expires_at: string;
}

export interface RunSnapshot {
  branch_id: string;
  run_id: string;
  message_id: string;
  answer_version_id: string;
  seq: number;
  status: RunExecutionStatus;
  visible_status: VisibleRunStatus;
  text: string;
  completed_version_id: string | null;
  pending_approval: PendingApproval | null;
  error: ApiErrorPayload | null;
  model: string | null;
  effort: string | null;
  updated_at: string;
}

export interface MessageVersionDetail {
  id: string;
  message_id: string;
  branch_id: string;
  role: 'user' | 'assistant';
  version_index: number;
  raw_text: string;
  normalized_text: string;
  normalization_version: number;
  model: string | null;
  effort: string | null;
  search_enabled: boolean;
  status: VisibleRunStatus;
  error: ApiErrorPayload | null;
  run_id: string | null;
  created_at: string;
  anchors: AnchorRecord[];
}

export interface BranchTurn {
  question_message_id: string;
  question_version_id: string;
  question_text: string;
  question_created_at: string;
  can_regenerate: boolean;
  regenerate_disabled_reason: string | null;
  active_answer_version_id: string | null;
  answer_versions: MessageVersionDetail[];
}

export interface BranchSourceInfo {
  parent_branch_id: string;
  parent_branch_title: string;
  anchor: AnchorRecord;
}

export interface BranchDetail {
  id: string;
  tree_id: string;
  parent_branch_id: string | null;
  title: string;
  revision: number;
  session_generation: number;
  current_tip_version_id: string | null;
  source: BranchSourceInfo | null;
  turns: BranchTurn[];
  active_run: RunSnapshot | null;
}

export interface Excerpt {
  text: string;
  truncated: boolean;
}

export interface PreviewTurn {
  question_message_id: string;
  question: Excerpt;
  answer: Excerpt | null;
  visible_status: VisibleRunStatus;
  run_id: string;
  seq: number;
}

export interface BranchPreview {
  branch_id: string;
  tree_id: string;
  revision: number;
  source_quote: Excerpt | null;
  first_turn: PreviewTurn | null;
  latest_turn: PreviewTurn | null;
}

export interface HistoricalTurn {
  question_message_id: string;
  question_text: string;
  question_created_at: string;
  answer_version: MessageVersionDetail | null;
}

export interface VersionLookupResponse {
  version: MessageVersionDetail;
  branch_id: string;
  tree_id: string;
  is_historical: boolean;
  question_message_id: string | null;
  question_text: string | null;
  question_created_at: string | null;
  subsequent_turns: HistoricalTurn[];
}

export interface CreateChildBranchRequest {
  revision: number;
  title: string;
  anchor: AnchorInput;
  question: string;
  model: string | null;
  effort: string | null;
}

export interface CreateChildBranchAccepted {
  request_id: string;
  status: 'preparing';
}

export interface AsyncRequestStatus {
  request_id: string;
  status: 'preparing' | 'ready' | 'failed';
  stage_message?: string | null;
  tree_id?: string | null;
  branch_id?: string | null;
  run_id?: string | null;
  revision?: number | null;
  error?: ApiErrorPayload | null;
}

export interface SubmitQuestionRequest {
  question: string;
  tip_version_id: string | null;
  model: string | null;
  effort: string | null;
}

export interface SubmitQuestionAccepted {
  run_id: string;
  branch_id: string;
  question_message_id: string;
  question_version_id: string;
  answer_version_id: string;
}

export interface RegenerateMessageRequest {
  answer_version_id: string;
  model?: string | null;
  effort?: string | null;
}

export interface RegenerateAccepted {
  run_id: string;
  branch_id: string;
  answer_version_id: string;
}

export interface RetryRunAccepted {
  run_id: string;
  branch_id: string;
  answer_version_id: string;
}

export interface CancelRunRequest {
  displayed_seq: number;
}

export interface ApprovalReplyRequest {
  decision: 'allow_once' | 'deny';
}

export interface ApprovalReplyResponse {
  approval_id: string;
  decision: 'allow_once' | 'deny';
  resolved_at: string;
}

export interface GlobalSettings {
  auxiliary_model: string | null;
  auxiliary_effort: string | null;
  model: string | null;
  effort: string | null;
  first_use_confirmed: boolean;
  search_enabled: boolean;
  codex_path: string;
  acp_adapter_path: string;
}

export type PatchGlobalSettingsRequest = Partial<GlobalSettings>;

export interface EffortOption {
  value: string;
  label: string;
}

export interface ModelCapability {
  id: string;
  label: string;
  supports_effort: boolean;
  efforts: EffortOption[];
  effort_disabled_reason?: string | null;
  available: boolean;
}

export interface CapabilitiesResponse {
  connection_status: 'connected' | 'disconnected' | 'error';
  connection_message: string | null;
  auth_status: 'authenticated' | 'unauthenticated' | 'unknown';
  auth_account: string | null;
  default_model: string | null;
  default_effort: string | null;
  models: ModelCapability[];
  supported_usage_fields: {
    context: boolean;
    five_hour: boolean;
    week: boolean;
  };
  checked_at: string;
}

export interface ContextUsage {
  last_remaining_percent?: number | null;
  seq: number;
  remaining_percent: number | null;
}

export interface QuotaUsage {
  pool_id: string;
  seq: number;
  five_hour_percent: number | null;
  week_percent: number | null;
}

export interface UsageSnapshot {
  branch_id: string;
  generation: number;
  context: ContextUsage;
  quota: QuotaUsage;
}

export interface TreeExportPayload {
  export_version: number;
  exported_at: string;
  tree: TreeSummary;
  branches: Array<{
    id: string;
    parent_branch_id: string | null;
    title: string;
    source_anchor: AnchorRecord | null;
    turns: BranchTurn[];
  }>;
}

export interface BackupRecord {
  id: string;
  created_at: string;
  schema_version: string;
  compatible: boolean;
  tree_count: number;
  branch_count: number;
  size_bytes: number;
  note?: string | null;
}

export interface RestoreBackupRequest {
  confirm: true;
}

export interface RestoreBackupResponse {
  restored_backup_id: string;
  restored_at: string;
  tree_count: number;
}
