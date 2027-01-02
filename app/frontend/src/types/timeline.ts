import type { PreviewImageMime } from '@/engine/attachmentRules';
import type { TraceDiff } from '@/lib/development';

// AC-58 · timeline_v1
export type Id = string;
export type At = string;
export type Nat = number;
export type Pos = number;
export type Purpose = 'answer' | 'title' | 'summary' | 'compression';
export type Status =
  'queued' | 'running' | 'cancelling' | 'completed' | 'failed' | 'cancelled' | 'interrupted';
export type Phase =
  | 'queued'
  | 'starting'
  | 'active'
  | 'waiting_user'
  | 'settling'
  | 'collecting'
  | 'cancelling'
  | 'ended';
export type Head = {
  branch_id: Id;
  request_id: Id;
  run_id: Id | null;
  parent_execution_id: Id | null;
  purpose: Purpose;
  harness_id: string;
  run_seq: Nat | null;
  status: Status;
  visible_status: Status;
  phase: Phase;
  started_at: At | null;
  finished_at: At | null;
  duration_ms: Nat;
  ticking: boolean;
  reason_code: string | null;
  completed_version_id: Id | null;
  required_count: Nat;
  background_count: Nat;
};
export type Batch = {
  type: 'timeline.batch';
  v: 1;
  execution_id: Id;
  epoch: Id;
  from_cursor: Nat;
  to_cursor: Pos;
  committed_at: At;
  head: Head;
  changes: Change[];
};
export type Invalidate = {
  type: 'timeline.invalidate';
  v: 1;
  branch_id: Id;
  execution_id: Id;
  epoch: Id;
  to_cursor: Nat;
  reason: 'oversize' | 'compacted' | 'epoch_changed' | 'resync';
};

export type Key = {
  item_id: Id;
  position: Pos;
  revision: Pos;
  parent_item_id: Id | null;
  agent_id: Id | null;
};
export type TextBody = { channel: 'assistant' | 'summary'; text: string; closed: boolean };
export type ToolDetail = {
  revision: number;
  text: string;
  command?: string | null;
  diffs: TraceDiff[];
  next: number | null;
  truncated: boolean;
};
export type ToolBody = {
  kind: 'read' | 'search' | 'fetch' | 'edit' | 'delete' | 'move' | 'execute' | 'other';
  label: string;
  state:
    | 'pending'
    | 'in_progress'
    | 'completed'
    | 'failed'
    | 'cancelled'
    | 'interrupted'
    | 'unconfirmed';
  exit_code: number | null;
  duration_ms: Nat | null;
  start_ms?: Nat | null;
  end_ms?: Nat | null;
  detail_revision: Nat;
  truncated: boolean;
};
export type PlanBody = {
  entries: {
    label: string;
    state: 'pending' | 'in_progress' | 'completed' | 'skipped' | 'failed';
  }[];
};
export type JobBody = {
  job_id: Id;
  label: string;
  role: 'required' | 'independent' | 'checking';
  state:
    | 'running'
    | 'waiting_user'
    | 'stopping'
    | 'completed'
    | 'failed'
    | 'cancelled'
    | 'interrupted'
    | 'unconfirmed';
  reason_code: string | null;
};
export type ImageBody = {
  media_id: Id;
  origin: 'tool' | 'assistant' | 'generated';
  slot: Nat;
  state: 'pending' | 'available' | 'missing' | 'expired' | 'rejected';
  mime: PreviewImageMime | null;
  width: Pos | null;
  height: Pos | null;
  bytes: Pos | null;
  has_thumbnail: boolean;
};
export type InteractionBody = {
  interaction_id: Id;
  kind: 'permission' | 'question' | 'form' | 'plan';
  title: string;
  state: 'open' | 'answered' | 'denied' | 'expired' | 'withdrawn';
  expires_at: At;
};
export type GuidanceBody = {
  queue_item_id: Id;
  answer_offset: Nat;
  delivery: 'accepted' | 'observed';
};
export type NoteBody = { level: 'info' | 'warning' | 'error'; code: string; label: string };
export type Write<T extends string, B> = Key & { type: T; body: B };
export type Change =
  | { type: 'turn.started' | 'turn.updated' | 'turn.finished' | 'turn.visibility' }
  | Write<'text.delta', { channel: TextBody['channel']; append: string }>
  | Write<'text.replace' | 'text.closed', TextBody>
  | Write<'tool.started' | 'tool.updated' | 'tool.finished', ToolBody>
  | Write<'plan.updated', PlanBody>
  | Write<'agent.updated' | 'background.updated', JobBody>
  | Write<'image.pending' | 'image.available' | 'image.unavailable', ImageBody>
  | Write<'interaction.requested' | 'interaction.resolved', InteractionBody>
  | Write<'guidance.accepted', GuidanceBody>
  | Write<'notice.updated', NoteBody>;

export type Ref = { execution_id: Id; epoch: Id; cursor: Nat; head: Head };
export type Item = Key &
  (
    | { kind: 'text'; body: TextBody; range: { start_cp: Nat; end_cp: Nat } | null }
    | { kind: 'tool'; body: ToolBody }
    | { kind: 'plan'; body: PlanBody }
    | { kind: 'agent' | 'background'; body: JobBody }
    | { kind: 'image'; body: ImageBody }
    | { kind: 'interaction'; body: InteractionBody }
    | { kind: 'guidance'; body: GuidanceBody }
    | { kind: 'notice'; body: NoteBody }
  );
export type Snapshot = Ref & { mode: 'snapshot'; items: Item[]; before: Pos | null };
export type Delta = {
  mode: 'delta';
  execution_id: Id;
  epoch: Id;
  after: Nat;
  through: Nat;
  head_cursor: Nat;
  batches: Batch[];
};
export type Page = Ref & { mode: 'older'; items: Item[]; before: Pos | null };
export type Field = {
  id: string;
  label: string;
  kind: 'single' | 'multiple' | 'text';
  required: boolean;
  choices: { id: string; label: string }[];
};
export type InteractionDetail = {
  state: InteractionBody['state'];
  expires_at: At;
  can_reply: boolean;
  prompt: string;
  fields: Field[];
};
export type Reply = { operation_id: Id; answers: Record<string, string | string[]> };
