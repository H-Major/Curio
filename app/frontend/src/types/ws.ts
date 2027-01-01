import type {
  ActiveRunBrief,
  Guidance,
  ApiErrorPayload,
  ContextUsage,
  QuotaUsage,
  RunExecutionStatus,
  UnreadKind,
  VisibleRunStatus,
} from './api';

export interface WsProof {
  session_id: string;
  csrf_token: string;
  library_id: string;
}

export type WsAuthMessage = WsProof & { type: 'auth'; machine_activity?: 1 };
export type WsAuthOk = { type: 'auth.ok'; library_id: string; question_queue?: 1; branch_viewing?: 1 };

export interface WsSubscribeMessage {
  type: 'subscribe';
  question_queue?: 1;
  branch_ids: string[];
}

export interface WsUnsubscribeMessage {
  type: 'unsubscribe';
  branch_ids: string[];
}

export interface WsBranchViewingMessage {
  type: 'branch.viewing';
  branch_ids: string[];
}

export type WsClientMessage = WsSubscribeMessage | WsUnsubscribeMessage | WsBranchViewingMessage;

export interface WsSubscribedEvent {
  type: 'subscribed';
  branch_ids: string[];
}

export interface WsRunReplaceEvent {
  type: 'run.replace';
  branch_id: string;
  run_id: string;
  seq: number;
  text: string;
}

export interface WsRunDeltaEvent {
  type: 'run.delta';
  branch_id: string;
  run_id: string;
  seq: number;
  delta: string;
}

export interface WsRunStatusEvent {
  accepting_guidance?: boolean;
  resolved_approval_id?: string;
  tool_activity?: 'search' | 'attachment' | null;
  type: 'run.status';
  can_cancel?: boolean;
  compression?: import('./api').Compression | null;
  branch_id: string;
  run_id: string;
  seq: number;
  status: RunExecutionStatus;
  visible_status: VisibleRunStatus;
  completed_version_id?: string | null;
  error?: ApiErrorPayload | null;
}

export interface WsApprovalRequestedEvent {
  persistent?: boolean;
  type: 'approval.requested';
  can_approve?: boolean;
  branch_id: string;
  run_id: string;
  seq: number;
  approval_id: string;
  capability: string;
  description?: string;
  expires_at: string;
}

export interface WsTreeChangedEvent {
  type: 'tree.changed';
  tree_id: string;
  revision: number;
  reason?: string;
}

export interface WsUsageUpdatedEvent {
  type: 'usage.updated';
  branch_id: string;
  generation: number;
  context: ContextUsage;
  quota: QuotaUsage;
}

export interface QueueChanged {
  type: 'queue.changed';
  branch_id: string;
  queue_revision: number;
  has_queue_items: boolean;
  moved_to_branch_id?: string;
  item_id?: string;
}

export type WsTaskEvent =
  | { type: 'run.guidance'; branch_id: string; run_id: string; seq: number; guidance: Guidance }
  | WsRunDeltaEvent
  | WsRunReplaceEvent
  | WsRunStatusEvent
  | WsApprovalRequestedEvent;

export interface WsCatalogChangedEvent {
  type: 'catalog.changed';
  library_id: string;
  catalog_revision: number;
  project_ids: string[];
  tree_ids: string[];
}

export interface WsBranchUnreadEvent {
  type: 'branch.unread';
  library_id: string;
  project_id: string;
  tree_id: string;
  branch_id: string;
  event_version: number;
  unread: UnreadKind | null;
  project_unread_danger: number;
  project_unread_completed: number;
  tree_unread_descendant_danger: number;
  tree_unread_descendant_completed: number;
  last_visible_status?: VisibleRunStatus | null;
  active_run?: ActiveRunBrief | null;
}

export interface WsSidebarUsedEvent {
  type: 'sidebar.used';
  project_id: string;
  tree_id: string;
  item_id: string | null;
  used_at: string;
}

export type WsServerEvent =
  | import('./timeline').Batch
  | import('./timeline').Invalidate
  | ({ type: 'machine.activity'; library_id: string } & import('@/remote/scope').Activity)
  | WsSidebarUsedEvent
  | { type: 'client_update.capability_changed' }
  | { type: 'client_update.changed'; revision: number }
  | { type: 'service.restart_prepare'; request_id: string; expires_at: string }
  | { type: 'service.restart_cancelled'; request_id: string }
  | { type: 'approval_mode.changed'; settings_revision: number }
  | { type: 'capabilities.changed' }
  | QueueChanged
  | WsCatalogChangedEvent
  | WsBranchUnreadEvent
  | WsSubscribedEvent
  | WsTaskEvent
  | WsTreeChangedEvent
  | WsUsageUpdatedEvent;

export type WsConnectionState = 'disconnected' | 'connecting' | 'connected' | 'reconnecting';
