import type { PathSpan } from '@/lib/pathSpans';
import type { OpenCodeSource } from './opencode';

/**
 * Curio HTTP API 契约类型（严格遵循 接口设计 V1.0 snake_case 约定）
 */

export type ApiErrorCode =
  | 'GUIDANCE_UNAVAILABLE'
  | 'QUEUE_CHANGED'
  | 'RUN_CHANGED'
  | 'DIRECTORY_CHANGED'
  | 'DEVELOPMENT_ACCOUNT'
  | 'DEVELOPMENT_ADAPTER'
  | 'DEVELOPMENT_PLATFORM'
  | 'DEVELOPMENT_UNAVAILABLE'
  | 'DEVELOPMENT_PROTOCOL'
  | 'DELIVERY_FAILED'
  | 'DEVELOPMENT_EXITED'
  | 'DEVELOPMENT_INTERACTION'
  | 'TERMINAL_EXITED'
  | 'REQUEST_RESOLVED'
  | 'PATH_UNAVAILABLE'
  | 'INVALID_PATH'
  | 'OUTSIDE_PROJECT'
  | 'SOURCE_CHANGED'
  | 'SOURCE_FORMAT'
  | 'PRECONDITION_REQUIRED'
  | 'ACCESS_EXPIRED'
  | 'SESSION_INVALID'
  | 'LOGIN_FAILED'
  | 'REAUTH_REQUIRED'
  | 'CSRF_INVALID'
  | 'REFRESH_RACE'
  | 'UPDATE_BUSY'
  | 'UPDATE_CHANGED'
  | 'UPDATE_UNAVAILABLE'
  | 'CONFIRMATION_EXPIRED'
  | 'STATE_CONFLICT'
  | 'CONNECTION_BUSY'
  | 'CONNECTION_CHECK_TIMEOUT'
  | 'CONNECTION_CATALOG_TIMEOUT'
  | 'CUSTOM_MODELS_UNAVAILABLE'
  | 'CONNECTION_REFRESH_TIMEOUT'
  | 'CONNECTION_PROGRAM_TIMEOUT'
  | 'CODEX_DNS_FAILED'
  | 'ENDPOINT_DNS_FAILED'
  | 'ENDPOINT_NOT_PUBLIC'
  | 'INTRANET_PROXY'
  | 'INTRANET_CHANGED'
  | 'PROXY_UNAVAILABLE'
  | 'LOGIN_BUSY'
  | 'LOGIN_EXPIRED'
  | 'LOGIN_REQUIRED'
  | 'CAPACITY_EXCEEDED'
  | 'WORKSPACE_BUSY'
  | 'WORKSPACE_UNAVAILABLE'
  | 'SESSION_LOST'
  | 'INSTALL_CHECK_FAILED'
  | 'INSTALL_UNSUPPORTED'
  | 'PROGRAM_UNQUALIFIED'
  | 'VERSION_DATA'
  | 'VERSION_STORAGE'
  | 'SETUP_FAILED'
  | 'RATE_LIMITED'
  | 'STORAGE_LIMIT'
  | 'PAYLOAD_TOO_LARGE'
  | 'SERVICE_UNAVAILABLE'
  | 'DEMO_UNAVAILABLE'
  | 'DEMO_SWITCH_REQUIRED'
  | 'LIBRARY_CHANGED'
  | 'PUBLIC_DOMAINS_CHANGED'
  | 'PUBLIC_DOMAINS_SAVE_FAILED'
  | 'TUNNEL_PORT_CHANGED'
  | 'TUNNEL_PORT_SAVE_FAILED'
  | 'TUNNEL_PORT_CONFLICT'
  | 'TUNNEL_PORT_ENV_OVERRIDE'
  | 'VALIDATION_ERROR'
  | 'CATALOG_CONFLICT'
  | 'IMPACT_CHANGED'
  | 'PROJECT_ORDER_MANAGED'
  | 'INVALID_ORDER'
  | 'LAST_ACTIVE_PROJECT'
  | 'INVALID_PROJECT_STATE'
  | 'PROJECT_ARCHIVED'
  | 'PENDING_DELETE'
  | 'PENDING_DELETIONS'
  | 'OPERATION_CLOSED'
  | 'UNDO_EXPIRED'
  | 'HISTORICAL_VERSION_READ_ONLY'
  | 'QUESTION_CONTEXT_CHANGED'
  | 'BRANCH_BUSY'
  | 'HAS_DESCENDANT_ANCHOR'
  | 'REVISION_CONFLICT'
  | 'KEY_CONFLICT'
  | 'INVALID_ANCHOR'
  | 'INPUT_TOO_LONG'
  | 'UNSUPPORTED_EFFORT'
  | 'HARNESS_UNAVAILABLE'
  | 'MODEL_VISIBILITY_CONFLICT'
  | 'MODEL_UNAVAILABLE'
  | 'LOGOUT_FAILED'
  | 'DSH_MISSING'
  | 'DSH_VERSION'
  | 'DSH_UNAVAILABLE'
  | 'DSH_RECONFIRM'
  | 'DSH_IMPORT_CHANGED'
  | 'DSH_DUPLICATE'
  | 'DSH_BUSY'
  | 'DSH_POLICY_UNAVAILABLE'
  | 'DSH_AUTH'
  | 'DSH_QUOTA'
  | 'DSH_RATE_LIMIT'
  | 'DSH_TIMEOUT'
  | 'DSH_NO_MODELS'
  | 'DSH_STORAGE'
  | 'DSH_TOOLS'
  | 'DSH_READ_SEARCH_UNVERIFIED'
  | 'ANTIGRAVITY_MISSING'
  | 'ANTIGRAVITY_VERSION'
  | 'ANTIGRAVITY_UNAVAILABLE'
  | 'ANTIGRAVITY_ACCESS'
  | 'ANTIGRAVITY_AUTH'
  | 'ANTIGRAVITY_LIMIT'
  | 'ANTIGRAVITY_CHANGED'
  | 'ANTIGRAVITY_NO_MODELS'
  | 'ANTIGRAVITY_ISOLATION'
  | 'ANTIGRAVITY_LOGIN_ISOLATION'
  | 'ANTIGRAVITY_BUSY'
  | 'ANTIGRAVITY_DUPLICATE'
  | 'ANTIGRAVITY_STORAGE'
  | 'ANTIGRAVITY_TOOLS'
  | 'OPENCODE_MISSING'
  | 'LOCAL_CONNECTION_CHANGED'
  | 'LOCAL_CONNECTION_UNAVAILABLE'
  | 'OPENCODE_LOCAL_READ'
  | 'OPENCODE_LOCAL_CHANGED'
  | 'OPENCODE_UNAVAILABLE'
  | 'OPENCODE_VERSION'
  | 'OPENCODE_INSTALL'
  | 'OPENCODE_PLATFORM'
  | 'OPENCODE_ISOLATION'
  | 'SANDBOX_CHECK_FAILED'
  | 'OPENCODE_ENDPOINT'
  | 'OPENCODE_CHANGED'
  | 'OPENCODE_CONNECT'
  | 'OPENCODE_AUTH'
  | 'OPENCODE_EMPTY'
  | 'OPENCODE_ACCESS'
  | 'OPENCODE_LIMIT'
  | 'OPENCODE_BALANCE'
  | 'OPENCODE_BUSY'
  | 'OPENCODE_EFFORT_IN_USE'
  | 'PROGRAM_MISSING'
  | 'PROGRAM_INCOMPATIBLE'
  | 'PROGRAM_CHANGED'
  | 'PROGRAM_PERMISSION'
  | 'PROGRAM_TIMEOUT'
  | 'PROGRAM_SETTINGS'
  | 'VERSION_CHANGED'
  | 'VERSION_BUSY'
  | 'VERSION_REVOKED'
  | 'INSTALL_INTEGRITY'
  | 'CODEX_UNREACHABLE'
  | 'OUTPUT_INCOMPLETE'
  | 'UNCONFIRMED_COMPLETION'
  | 'MODEL_REFUSED'
  | 'PROVIDER_ACCESS_DENIED'
  | 'PROVIDER_BALANCE'
  | 'PROVIDER_LIMIT'
  | 'MODEL_REQUIRES_AGENT'
  | 'MODEL_REQUIRES_AUDIO'
  | 'MODEL_TOOLS_UNSUPPORTED'
  | 'PROVIDER_NO_ROUTE'
  | 'PROVIDER_REQUEST_REJECTED'
  | 'PROVIDER_UNAVAILABLE'
  | 'EMPTY_RESPONSE'
  | 'HARNESS_CANCELLED'
  | 'HARNESS_INIT_TIMEOUT'
  | 'NETWORK_TIMEOUT'
  | 'TOOL_AUTH_TIMEOUT'
  | 'RUN_IDLE_TIMEOUT'
  | 'EXECUTION_RESOURCE_LIMIT'
  | 'TOOL_EXECUTION_UNAVAILABLE'
  | 'AGENT_CHANGED'
  | 'CATALOG_LOADING'
  | 'CATALOG_UNAVAILABLE'
  | 'CATALOG_CHANGED'
  | 'SEARCH_UNAVAILABLE'
  | 'PREFERENCE_CONFLICT'
  | 'HARNESS_REQUIRED'
  | 'MODEL_CONFIRMATION_REQUIRED'
  | 'CLIENT_REFRESH_REQUIRED'
  | 'HARNESS_MISMATCH'
  | 'SUMMARY_NOT_CONFIGURED'
  | 'SUMMARY_UNAVAILABLE'
  | 'SUMMARY_CALL_LIMIT'
  | 'SUMMARY_TIMEOUT'
  | 'SUMMARY_NO_PROGRESS'
  | 'SUMMARY_CANCELLED'
  | 'SUMMARY_FAILED'
  | 'PERMISSION_DENIED'
  | 'NOT_FOUND'
  | 'DRAFT_CONFLICT'
  | 'DRAFT_LOCKED'
  | 'UPLOAD_CONFLICT'
  | 'ATTACHMENT_NOT_READY'
  | 'ATTACHMENT_MISSING'
  | 'FILE_TOO_LARGE'
  | 'UNSUPPORTED_FILE_TYPE'
  | 'PREVIEW_UNAVAILABLE'
  | 'TOO_MANY_FILES'
  | 'EMPTY_FILE'
  | 'INVALID_FILE'
  | 'ENCRYPTED_FILE'
  | 'SIZE_MISMATCH'
  | 'INVALID_ATTACHMENT_INPUT'
  | 'INVALID_BACKUP'
  | 'FILE_READER_UNAVAILABLE'
  | 'VIDEO_INPUT_UNAVAILABLE'
  | 'STORAGE_FULL'
  | 'UPLOAD_INTERRUPTED'
  | 'NETWORK_ERROR'
  | 'UNKNOWN_ERROR';

export interface ApiErrorPayload {
  code: ApiErrorCode;
  message: string;
  retryable: boolean;
  details?: Record<string, unknown>;
}

export type RunExecutionStatus =
  'queued' | 'running' | 'cancelling' | 'completed' | 'failed' | 'cancelled' | 'interrupted';

export type VisibleRunStatus = RunExecutionStatus;

export interface CatalogSnapshot {
  library_id: string;
  catalog_revision: number;
  server_time: string;
}
export interface WorkingDirectory {
  // Only set on a window-local developer tools view, never in the project store.
  view_id?: string;
  id: string;
  path: string;
  environment: string;
}

export interface Project {
  used_at?: string;
  /** Missing on older remote hosts. */
  icon_color?: string;
  question_choices?: {
    last_harness_id: string;
    by_harness: Record<string, ModelChoice>;
  };
  development?: WorkingDirectory;
  has_terminals?: boolean;
  id: string;
  title: string;
  state: 'active' | 'archived';
  archived_at: string | null;
  tree_count: number;
  branch_count: number;
  unread_danger_count?: number;
  unread_completed_count?: number;
  created_at: string;
  updated_at: string;
}
export type ImpactKind = 'archive_project' | 'delete_project' | 'delete_tree';
export interface CatalogOperation {
  id: string;
  kind: ImpactKind;
  target_id: string;
  project_id: string;
  target_title: string | null;
  state: 'open' | 'undone' | 'expired' | 'superseded' | 'finalized';
  created_at: string;
  expires_at: string;
}
export type ArchivedChat = Pick<TreeSummary, 'id' | 'title' | 'revision'>;
export interface Directory extends CatalogSnapshot {
  sidebar?: (TreeList & { partial: boolean })[];
  voice?: { ready: boolean; settings_revision: number; enabled: boolean; downloading: boolean } | null;
  /** Negotiated from the successful active directory response, never persisted. */
  branchSync?: boolean;
  projects: Project[];
  has_chats?: boolean;
  archived_chats?: ArchivedChat[];
  operations: CatalogOperation[];
  pending_delete_count: number;
}
export interface Impact extends CatalogSnapshot {
  terminal_count?: number;
  development?: boolean;
  action: ImpactKind;
  project_id: string;
  project_title: string;
  tree_id: string | null;
  tree_title: string | null;
  tree_revision: number | null;
  tree_count: number;
  branch_count: number;
  draft_count: number;
  attachment_count: number;
  active_run_count: number;
  impact_digest: string;
}
export interface ProjectBinding {
  project_id: string;
  development_id: string;
}
export interface CatalogResult extends CatalogSnapshot {
  imported_projects?: Record<string, ProjectBinding>;
  reused?: boolean;
  target_id: string;
  replayed: boolean;
  project: Project | null;
  tree: TreeSummary | null;
  root_branch: BranchNodeSummary | null;
  operation: CatalogOperation | null;
}
export interface ProjectImport {
  import_id: string;
  working_directory: string;
  title: string;
}
export type CatalogCommand =
  | { kind: 'import_projects'; imports: ProjectImport[] }
  | { kind: 'create_project'; title: string; working_directory?: string; import_id?: string }
  | { kind: 'color_project'; id: string; icon_color: string }
  | { kind: 'rename_project'; id: string; title: string }
  | { kind: 'project_order'; ids: string[]; moved_project_id?: string }
  | { kind: 'move_tree'; id: string; from: string; to: string; revision: number }
  | { kind: 'create_tree'; body: CreateTreeRequest }
  | { kind: 'rename_tree'; id: string; body: RenameRequest }
  | { kind: 'confirm'; impact: Impact }
  | { kind: 'restore_project' | 'undo'; id: string };
export interface CatalogConditions {
  revision: number;
  library: string;
  key: string;
}
export interface SidebarRow {
  used_at?: string;
  tree_id: string;
  branch_id: string;
  draft_id: string | null;
}
export interface FlatPage {
  total: number;
  rows: SidebarRow[];
  branches: BranchNodeSummary[];
}
export interface TreeList extends CatalogSnapshot {
  flat?: FlatPage | null;
  project_id: string;
  trees: TreeSummary[];
  chat_draft?: TreeSummary | null;
  root_child_draft_tree_ids: string[];
}
export interface LegacyTitles {
  tree_title: string | null;
  root_title: string | null;
}
export type UnreadKind = 'completed' | 'danger';

export interface TreeSummary {
  used_at?: string;
  project_id:string;
  root:BranchNodeSummary;
  id: string;
  title: string;
  root_branch_id: string;
  revision: number;
  branch_count: number;
  unread_descendant_danger?: number;
  unread_descendant_completed?: number;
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
  todo?: boolean;
  sidebar_model?: string | null;
  sidebar_model_info?: SessionLabel['model'];
  draft_harness_id?: string | null;
  harness_id?: string | null;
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
  unread?: UnreadKind | null;
  event_version?: number;
}

export interface TreeDetail extends CatalogSnapshot {
  project_id:string;
  id: string;
  title: string;
  root_branch_id: string;
  revision: number;
  created_at: string;
  updated_at: string;
  branches: BranchNodeSummary[];
}

export interface CreateTreeRequest {
  project_id:string;
  reuse_blank?: boolean;
  harness_id: string | null;
  title: string;
}

export interface CreateTreeResponse {
  reused?: boolean;
  tree: TreeSummary;
  root_branch: BranchNodeSummary;
}

export interface RenameRequest {
  title: string;
  revision: number;
}

export interface BranchTodoResponse extends CatalogSnapshot {
  todo: boolean;
  project_id: string;
  tree_id: string;
}

export interface RenameBranchResponse {
  id: string;
  tree_id: string;
  title: string;
  revision: number;
  updated_at: string;
}

export interface AnswerAnchor {
  kind: 'answer';
  message_version_id: string;
}

export interface SelectionAnchor {
  kind?: 'selection';
  message_version_id: string;
  start_offset: number;
  end_offset: number;
  exact_text: string;
  prefix: string;
  suffix: string;
  normalization_version: number;
}

export type AnchorInput = AnswerAnchor | SelectionAnchor;

export type AnchorRecord = AnchorInput & {
  id: string;
  child_branch_id: string;
  child_branch_title: string;
  created_at: string;
};

export type SelectionAnchorRecord = AnchorRecord & SelectionAnchor;

export interface PendingApproval {
  persistent?: boolean;
  can_approve?: boolean;
  approval_id: string;
  run_id: string;
  branch_id: string;
  capability: string;
  description?: string;
  expires_at: string;
}

export interface SessionLabel {
  name: string;
  model?: { native_id: string; label?: string } | null;
  project?: string;
  icon_color?: string | null;
  directory_name?: string;
  remote_device?: string;
}

export interface SessionCandidate extends SessionLabel {
  address: string;
  reference?: string;
  project: string;
  project_id: string;
  device: string;
  tree_id: string;
  updated_at: string;
}

export interface SessionMessage extends SessionLabel {
  direction: 'received' | 'sent' | 'shared' | 'failure';
  content: string;
  references: string[];
  reference_sessions?: SessionLabel[];
}

export interface Guidance {
  path_spans?: PathSpan[];
  session_message?: SessionMessage;
  item_id: string;
  ordinal: number;
  question: string;
  question_files: Pick<QuestionFiles, 'attachments' | 'focus_attachment_ids'>;
  delivery: 'accepted' | 'observed';
  answer_offset?: number;
  created_at: string;
}

export interface QueueItem extends Pick<Guidance, 'item_id' | 'question' | 'question_files' | 'path_spans'> {
  position: number;
  state: 'waiting' | 'withdrawn' | 'preparing' | 'steering' | 'uncertain';
  harness_id: string;
  model: string;
  effort: string | null;
  response_verbosity: ResponseVerbosity;
  can_steer: boolean;
  can_withdraw: boolean;
  can_control: boolean;
  steer_unavailable_reason: string | null;
  target_run_id: string | null;
  preparation_request_id: string | null;
}

export interface QueueMeta {
  queue_revision?: number;
  has_queue_items?: boolean;
}

export interface QueueSnapshot {
  library_id: string;
  branch_id: string;
  queue_revision: number;
  paused: boolean;
  reason: string | null;
  after_run_id: string | null;
  tip_version_id: string | null;
  items: QueueItem[];
  withdrawn: QueueItem[];
}

export type QueueCommand =
  | {
      action: 'add';
      body: SubmitQuestionRequest & { expected_run_id: string | null; prefer_steer?: boolean };
    }
  | { action: 'resume'; body: { after_run_id: string | null; tip_version_id: string | null } }
  | { action: 'steer'; item: string; body: { expected_run_id: string } }
  | {
      action: 'resolve';
      item: string;
      body: { decision: 'skip' | 'recover_draft'; restore_if_empty?: boolean };
    }
  | { action: 'withdraw'; item: string; body: { restore_if_empty: boolean } }
  | { action: 'restore'; item: string; body: Record<string, never> };

export interface QueueReceipt {
  operation: `queue_${QueueCommand['action']}`;
  request_id: string;
  item_id?: string | null;
  branch_id: string;
  queue_revision: number;
  draft_id?: string | null;
  draft_revision?: number | null;
  target_run_id?: string | null;
}
export type QueueResult =
  | {
      status: 'accepted';
      receipt: QueueReceipt;
      progress: { state: string; current_branch_id: string; run_id: string | null };
    }
  | { status: 'missing' | 'closed' };

export interface RunSnapshot {
  path_spans?: PathSpan[];
  guidance?: Guidance[];
  accepting_guidance?: boolean;
  can_cancel?: boolean;
  tool_activity?: 'search' | 'attachment' | null;
  compression?: Compression | null;
  harness_id?: string | null;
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
  question_files?: QuestionFiles;
}

export interface TraceFileSummary {
  path: string;
  additions: number;
  deletions: number;
  created?: boolean;
}

export interface MessageVersionDetail {
  path_spans?: PathSpan[];
  sent_messages?: SessionMessage[];
  execution_id?: string;
  execution_summary?: { total_steps?: number; duration_ms?: number };
  changed_files?: TraceFileSummary[];
  guidance?: Guidance[];
  answer_files?: Attachment[];
  file_warnings?: string[];
  harness_id?: string | null;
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

export type AnswerIndex = Pick<MessageVersionDetail, 'id' | 'version_index' | 'run_id' | 'status'> & {
  /** Only present for attempts made before the question was edited. */
  question_version_id?: string;
};

export interface BranchTurn {
  path_spans?: PathSpan[];
  /** Present on paged details. Only the displayed answer has a materialized body. */
  position?: number;
  versions?: AnswerIndex[];
  question_message_id: string;
  question_version_id: string;
  question_text: string;
  question_created_at: string;
  can_regenerate: boolean;
  regenerate_disabled_reason: string | null;
  active_answer_version_id: string | null;
  answer_versions: MessageVersionDetail[];
  question_files?: QuestionFiles;
}

export interface BranchOrigin {
  parent_branch_id: string;
  parent_branch_title: string;
  anchor: AnchorInput | AnchorRecord;
}

export interface SwitchTurn {
  path_spans?: PathSpan[];
  branch_id: string;
  harness_id: string;
  question_message_id: string;
  question_version_id: string;
  question_created_at: string;
  question_text: string;
  question_files?: QuestionFiles;
  answer: MessageVersionDetail;
  source: BranchSourceInfo | null;
}
export interface SwitchPage {
  library_id: string;
  branch_id: string;
  revision: number;
  items: SwitchTurn[];
  has_before: boolean;
  has_after: boolean;
}
export interface BranchSourceInfo extends BranchOrigin {
  origin?: 'harness_switch';
  parent_harness_id?: string;
  parent_branch_id: string;
  parent_branch_title: string;
  anchor: AnchorRecord;
}

export interface BranchDetail extends QueueMeta {
  total_turns?: number;
  first_question_version_id?: string | null;
  next_model?: string | null;
  next_effort?: string | null;
  preference_revision?: number;
  harness_id?: string | null;
  id: string;
  tree_id: string;
  parent_branch_id: string | null;
  title: string;
  revision: number;
  session_generation: number;
  current_tip_version_id: string | null;
  unread?: UnreadKind | null;
  event_version?: number;
  source: BranchSourceInfo | null;
  turns: BranchTurn[];
  active_run: RunSnapshot | null;
}

export interface MarkBranchReadRequest {
  event_version: number;
}

export interface MarkBranchReadResponse {
  branch_id: string;
  event_version: number;
  read_version: number;
  unread: UnreadKind | null;
}

export type BranchRead = { mode: 'tail' } | { mode: 'before' | 'after' | 'locate'; at: string };
export type BranchHead = Required<
  Omit<BranchDetail, 'id' | 'source' | 'turns' | 'active_run' | keyof QueueMeta>
>;
export type SyncTurn = Omit<BranchTurn, 'question_text' | 'answer_versions'> & {
  position: number;
  versions: AnswerIndex[];
  display: Omit<MessageVersionDetail, 'raw_text' | 'normalized_text'> | null;
};

export interface BranchChanges {
  head: BranchHead;
  source: BranchSourceInfo | null;
  turns: SyncTurn[];
  questions: Pick<BranchTurn, 'question_version_id' | 'question_text'>[];
  answers: Pick<MessageVersionDetail, 'id' | 'raw_text' | 'normalized_text'>[];
  removed: string[];
  active_run: RunSnapshot | null;
}

export interface BranchTarget {
  version_id: string;
  question_version_id: string;
  view: 'current' | 'history';
}

export interface BranchActivityResponse extends QueueMeta {
  library_id: string;
  branch_id: string;
  active_run: RunSnapshot | null;
}

export type BranchSyncResponse = QueueMeta & {
  auto_workspace?: WorkingDirectory & { project_id: string };
  timelines?: import('./timeline').Ref[];
  timeline_snapshots?: import('./timeline').Snapshot[];
  drafts_empty?: boolean | null;
  library_id: string;
  branch_id: string;
  base: string | null;
  token: string;
  target: BranchTarget | null;
} & (
    | { kind: 'reset'; changes: BranchChanges }
    | { kind: 'delta'; changes: Partial<BranchChanges> }
    | { kind: 'same' }
  );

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
  path_spans?: PathSpan[];
  question_message_id: string;
  question_text: string;
  question_created_at: string;
  answer_version: MessageVersionDetail | null;
  question_files?: QuestionFiles;
}

export interface VersionLookupResponse {
  path_spans?: PathSpan[];
  version: MessageVersionDetail;
  branch_id: string;
  tree_id: string;
  is_historical: boolean;
  question_message_id: string | null;
  question_text: string | null;
  question_created_at: string | null;
  subsequent_turns: HistoricalTurn[];
  question_files?: QuestionFiles;
}

export interface CreateChildBranchRequest {
  path_spans?: PathSpan[];
  references?: string[];
  origin?: 'harness_switch';
  development_id?: string;
  harness_id?: string;
  revision: number;
  title?: string;
  anchor: AnchorInput;
  question: string;
  model: string | null;
  effort: string | null;
  response_verbosity?: ResponseVerbosity | null;
  draft_id?: string;
  draft_revision?: number;
  attachment_ids?: string[];
  focus_attachment_ids?: string[];
}

export interface CreateChildBranchAccepted {
  request_id: string;
  status: 'preparing';
}

export type CommandOperation = 'questions' | 'children' | 'regenerate' | 'retry';
export type CommandReceipt = SubmitQuestionAccepted | RegenerateAccepted | CreateChildBranchAccepted;
export type ReceiptResult =
  | { status: 'accepted'; receipt: CommandReceipt }
  | { status: 'missing' | 'closed' };

export interface AsyncRequestStatus {
  can_cancel?: boolean;
  compression?: Compression | null;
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
  path_spans?: PathSpan[];
  references?: string[];
  development_id?: string;
  harness_id?: string;
  question: string;
  tip_version_id: string | null;
  model: string | null;
  effort: string | null;
  response_verbosity?: ResponseVerbosity | null;
  draft_id?: string;
  draft_revision?: number;
  attachment_ids?: string[];
  focus_attachment_ids?: string[];
}

export interface SubmitQuestionAccepted {
  run_id: string;
  branch_id: string;
  question_message_id: string;
  question_version_id: string;
  answer_version_id: string;
}

export interface RegenerateMessageRequest {
  development_id?: string;
  answer_version_id: string;
  model?: string | null;
  effort?: string | null;
  response_verbosity?: ResponseVerbosity | null;
}

export interface RegenerateAccepted {
  run_id: string;
  branch_id: string;
  answer_version_id: string;
}

export interface QuestionEdit {
  path_spans?: PathSpan[];
  question: string;
  removed_attachment_ids: string[];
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
  decision: 'allow_once' | 'allow_always' | 'deny';
}

export interface ApprovalReplyResponse {
  approval_id: string;
  decision: 'allow_once' | 'allow_always' | 'deny';
  resolved_at: string;
}

export type ResponseVerbosity = 'default' | 'concise' | 'balanced' | 'detailed';

export interface Compression {
  phase: 'batch' | 'merge' | 'validate';
  completed_batches: number;
  total_batches: number;
  calls_used: number;
  elapsed_ms: number;
  progress: number;
}
export interface NodePreference {
  development_id?: string;
  harness_id?: string;
  model: string;
  effort: string | null;
  preference_revision: number;
}
export interface TitleConfig {
  harness_id: string;
  model: string;
  effort: string | null;
  source?: ModelCapability['source'];
  connection_id?: string | null;
}

export interface ModelChoice { model: string; effort: string | null }
export interface AccountPreference { default: ModelChoice | null; hidden_models: string[] }
export type ApprovalMode = 'auto' | 'manual';
export interface AccountSettings {
  approval_mode?: ApprovalMode;
  voice_input?: boolean | null;
  first_use_confirmed: boolean;
  search_enabled: boolean;
  response_verbosity: ResponseVerbosity;
  preferences_version: 2;
  settings_revision: number;
  last_root_harness_id: string | null;
  last_root_combo: ModelChoice | null;
  harness_preferences: Record<string, AccountPreference>;
  title_config: (ModelChoice & { harness_id: string }) | null;
  branch_summary: (ModelChoice & { harness_id: string }) | null;
  configuration_model?: TitleConfig | null;
}
export type PersonalPatch = Partial<Pick<AccountSettings,
  'approval_mode' | 'voice_input' | 'search_enabled' | 'response_verbosity' | 'title_config' | 'branch_summary' | 'configuration_model'>> & {
    harness_preferences?: Record<string, Partial<AccountPreference>>;
    composer_choice?: { project_id: string; harness_id: string; model: string | null; effort: string | null };
    confirm_selection?: ModelChoice & { harness_id: string };
  };
export interface HarnessFeatures {
  connections: 'single' | 'multiple';
  group_by: 'flat' | 'connection' | 'provider';
  methods: string[];
  custom_endpoint: boolean;
  edit_efforts: boolean;
  verify_tools: boolean;
}

export interface EffortOption {
  value: string;
  label: string;
}

export interface ModelFilesCapability {
  vision: boolean;
  native_image_extensions: string[];
  readable_extensions: string[];
}

export interface FilesCapability {
  enabled: boolean;
  max_new_files: number;
  max_file_bytes: number;
  reader_ready: boolean;
  ocr_ready: boolean;
  read_events: boolean;
  /** Known formats for display. Uploads also accept unlisted and extensionless files. */
  extensions: string[];
  source_extensions: string[];
}

export type AttachmentAvailability = 'available' | 'missing';
export type AttachmentPreviewKind = 'image' | 'text' | 'pdf' | 'none';

export interface Attachment {
  attachment_id: string;
  name: string;
  extension: string;
  media_type: string;
  size_bytes: number;
  availability: AttachmentAvailability;
  preview_kind: AttachmentPreviewKind;
}

export interface QuestionFiles {
  session_message?: SessionMessage;
  question_version_id: string;
  attachments: Attachment[];
  focus_attachment_ids: string[];
}

export type DraftKind = 'question' | 'child';
export type UploadState = 'reserved' | 'uploading' | 'ready' | 'failed';

export interface UploadRecord {
  upload_id: string;
  name: string;
  size_bytes: number;
  state: UploadState;
  attachment: Attachment | null;
  error: ApiErrorPayload | null;
}

export type ChildDraftSummary = Pick<
  DraftRecord,
  'draft_id' | 'branch_id' | 'draft_revision' | 'updated_at'
>;

export interface DraftRecord {
  path_spans?: PathSpan[];
  harness_id?: string | null;
  draft_id: string;
  branch_id: string;
  kind: DraftKind;
  anchor: AnchorInput | null;
  question: string;
  title: string;
  model: string | null;
  effort: string | null;
  focus_attachment_ids: string[];
  uploads: UploadRecord[];
  draft_revision: number;
  updated_at: string;
  preparing_request_id: string | null;
  is_stale: boolean;
}

export interface CreateDraftRequest {
  kind: DraftKind;
  anchor: AnchorInput | null;
}

export interface PatchDraftRequest {
  path_spans?: PathSpan[];
  harness_id?: string | null;
  question?: string;
  title?: string;
  model?: string | null;
  effort?: string | null;
  focus_attachment_ids?: string[];
}

export interface ReserveUploadRequest {
  name: string;
  size_bytes: number;
}

export type MaterialOrigin = 'new' | 'inherited' | 'generated';

export interface MaterialRecord extends Attachment {
  origin: MaterialOrigin;
  source_branch_id: string;
  source_question_message_id: string;
  source_question_version_id: string;
  source_guidance_item_id?: string;
  source_run_id?: string;
  source_answer_version_id?: string;
}

export interface BranchAttachmentsResponse {
  branch_id: string;
  tip_version_id: string | null;
  items: MaterialRecord[];
  available_count: number;
}

export type AttachmentContextQuery =
  | { run_id: string; version_id?: never; fork_version_id?: never; draft_id?: never }
  | { queue_item_id: string; version_id?: never; fork_version_id?: never; draft_id?: never }
  | { version_id: string; fork_version_id?: never; draft_id?: never }
  | { fork_version_id: string; version_id?: never; draft_id?: never }
  | { draft_id: string; version_id?: never; fork_version_id?: never }
  | { version_id?: undefined; fork_version_id?: undefined; draft_id?: undefined };

export interface ModelCatalogPage {
  revision: string;
  next_cursor: string | null;
  complete: boolean;
}

export interface ModelSlice<T> {
  models: T[];
  catalog: ModelCatalogPage;
}
export type CatalogState = 'ready' | 'loading' | 'refreshing' | 'stale' | 'failed';
export interface ModelQuery {
  recover?: string;
  prepare?: boolean;
  q?: string;
  ids?: string[];
  cursor?: string;
  limit?: number;
}
export interface ModelCapability {
  equivalent_model?: string;
  catalog_state?: CatalogState;
  catalog_error?: ApiErrorCode | null;
  default_effort?: string | null;
  catalog_status?: 'listed' | 'unconfirmed' | 'observed';
  native?: boolean;
  supports_summary?: boolean;
  supports_title?: boolean;
  effort_source?: 'imported' | 'native' | 'fallback' | 'manual' | null;
  original_efforts?: string[] | null;
  supported_usage_fields?: CapabilitiesResponse['supported_usage_fields'] | null;
  connection_id?: string | null;
  connection_label?: string | null;
  native_id?: string | null;
  billing?: 'free' | 'paid' | 'account' | 'unknown' | 'provider' | null;
  source?: OpenCodeSource | 'google' | 'gemini_key' | 'account' | 'api_key' | null;
  pool_id?: string | null;
  context_window?: number | null;
  id: string;
  label: string;
  supports_effort: boolean;
  efforts: EffortOption[];
  effort_disabled_reason?: string | null;
  available: boolean;
  files?: ModelFilesCapability;
}

export interface CapabilitiesResponse {
  catalog_state?: CatalogState;
  catalog?: ModelCatalogPage;
  search_available?: boolean;
  harness_id: string;
  connection_status: 'connected' | 'disconnected' | 'error';
  connection_message: string | null;
  auth_status: 'authenticated' | 'unauthenticated' | 'unknown';
  supports_logout?: boolean;
  auth_account: string | null;
  default_model: string | null;
  default_effort: string | null;
  models: ModelCapability[];
  supported_usage_fields: {
    context: boolean;
    five_hour: boolean;
    week: boolean;
    monthly?: boolean;
  };
  files?: FilesCapability;
  checked_at: string;
}

export interface AccountHarness extends Omit<
  CapabilitiesResponse,
  'models' | 'files'
> {
  development_available?: boolean;
  development_files?: FilesCapability;
  automatic_setup?: boolean;
  discovery_pending?: boolean;
  discovery_attempt?: number;
  discovery_limit?: number;
  program_detected?: boolean;
  connection_labels?: string[];
  global_enabled: boolean;
  personal_enabled: boolean;
  available: boolean;
  reason: string | null;
  files: FilesCapability | null;
  models: Array<Omit<ModelCapability, 'files'> & { files?: ModelFilesCapability | null }>;
}

export interface AccountHarnessV2 extends AccountHarness {
  display_name: string;
  icon_key: string;
  features: HarnessFeatures;
  models: Array<AccountHarness['models'][number] & { supports_summary: boolean; supports_title: boolean }>;
}

/** Settings-only projection. No action IDs or authority to send a question. */
export interface HarnessPreview {
  program: { version: string; source: 'managed' | 'host'; desktop: boolean } | null;
  connections: Pick<PersonalConnection, 'alias' | 'enabled' | 'needs_reauth'>[];
  native: { alias: string; state: string; models: number }[];
  models: Pick<ModelCapability,
    'id' | 'label' | 'native_id' | 'connection_label' | 'source' | 'supports_effort' | 'efforts'
  >[];
}

export interface AccountCapabilities {
  queue_prefer_steer?: boolean;
  settings_previews?: Record<string, HarnessPreview>;
  progressive_discovery?: boolean;
  activation_pending?: boolean;
  native_enabled?: boolean;
  harnesses: AccountHarnessV2[];
}

export interface LoginTransaction {
  state: 'pending' | 'ready' | 'complete' | 'failed' | 'expired';
  failure_reason: 'UNSUPPORTED_REGION' | 'PROXY_UNAVAILABLE' | null;
  login_id: string;
  url: string | null;
  device_code: string | null;
  expires_at: string;
  masked_identity: string | null;
}

export interface ConnectionModel {
  id: string;
  label?: string | null;
  context_window?: number | null;
  efforts?: string[];
}

export interface PersonalConnection {
  catalog?: ModelCatalogPage;
  id: string;
  revision: number;
  alias: string;
  kind: string;
  provider: string;
  enabled: boolean;
  readonly remote_allowed: true;
  needs_reauth: boolean;
  pending_approval: boolean;
  endpoint_id: string | null;
  base_url?: string | null;
  intranet_url?: string | null;
  method: 'oauth' | 'api_key' | 'anonymous' | 'host';
  masked_identity: string | null;
  protocol: 'openai_chat' | 'anthropic_messages' | null;
  models: ConnectionModel[];
  balance: { amount: string; currency: string; checked_at: string } | null;
  verified: boolean;
  error: string | null;
}

export interface PersonalPage {
  harness_id: string;
  revision: number;
  enabled: boolean;
  connections: PersonalConnection[];
  global_enabled: boolean;
  login_supported: boolean;
  key_supported: boolean;
  local_supported?: boolean;
  reader_ready: boolean;
  providers: Record<string, string>;
  reason: string | null;
  login: LoginTransaction | null;
}

export interface ContextUsage {
  initial?: boolean;
  last_remaining_percent?: number | null;
  seq: number;
  remaining_percent: number | null;
}

export interface QuotaUsage {
  supported_usage_fields?: CapabilitiesResponse['supported_usage_fields'] | null;
  pool_id: string;
  seq: number;
  five_hour_percent: number | null;
  week_percent: number | null;
  monthly_percent?: number | null;
  fresh_until?: Record<string, number>;
  resets_at?: Record<string, number>;
  expires_at?: Record<string, number>;
}

export interface UsageSnapshot {
  branch_id: string;
  generation: number;
  context: ContextUsage;
  quota: QuotaUsage;
}

export interface TreeExportVersion {
  answer_files?: Attachment[];
  id: string;
  message_id: string;
  role: 'user' | 'assistant';
  version_index: number;
  raw_text: string;
  created_at: string;
  branch_id: string;
  normalized_text: string;
  normalization_version: number;
  predecessor_version_id: string | null;
  status: VisibleRunStatus;
  harness_id: string | null;
  model: string | null;
  effort: string | null;
  search_enabled: boolean | null;
  question_files: QuestionFiles | null;
}

export interface ProjectExport {
  export_version: 4;
  kind: 'project';
  exported_at: string;
  project: Pick<Project, 'id' | 'title'>;
  trees: ExportedTree[];
}
export interface ExportedTree {
  id:string
  title:string
  root_branch_id:string
  branches: Array<{
    id: string;
    parent_branch_id: string | null;
    title: string;
    source_anchor: AnchorRecord | null;
    summary: string;
    summary_turns?: number | null;
    active_tip_id:string|null;
    versions: TreeExportVersion[];
  }>;
}

export type BackupFormat = 'bundle_v2';

export interface BackupRecord {
  id: string;
  created_at: string;
  schema_version: string;
  compatible: boolean;
  tree_count: number;
  branch_count: number;
  size_bytes: number;
  format?: BackupFormat;
  attachment_count?: number;
  missing_count?: number;
  note?: string | null;
}

export interface RestoreBackupRequest {
  confirm: true;
}

export interface RestoreBackupResponse {
  restored_backup_id: string;
  restored_at: string;
  tree_count: number;
  attachment_count?: number;
  missing_count?: number;
}
