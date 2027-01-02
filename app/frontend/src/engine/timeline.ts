import { isPreviewImageMime } from '@/engine/attachmentRules';
import type { Batch, Head, Item, Snapshot, ToolBody } from '@/types/timeline';

const kinds = [
  'tool',
  'plan',
  'agent',
  'background',
  'image',
  'notice',
  'interaction',
  'text',
  'guidance',
];
const statuses = [
  'queued',
  'running',
  'cancelling',
  'completed',
  'failed',
  'cancelled',
  'interrupted',
];
function check(condition: unknown): asserts condition {
  if (!condition) throw new Error('执行记录需要重新同步');
}

function checkHead(h: Head, cursor: number) {
  check(['answer', 'summary', 'compression', 'title'].includes(h.purpose));
  check(
    [h.duration_ms, h.required_count, h.background_count].every(
      (n) => Number.isSafeInteger(n) && n >= 0,
    ),
  );
  check(h.run_seq === null || (Number.isSafeInteger(h.run_seq) && h.run_seq >= 0));
  check(
    Number.isSafeInteger(cursor) &&
      cursor >= 0 &&
      statuses.includes(h.status) &&
      statuses.includes(h.visible_status),
  );
  check(
    [
      'queued',
      'starting',
      'active',
      'waiting_user',
      'settling',
      'collecting',
      'cancelling',
      'ended',
    ].includes(h.phase),
  );
  check(
    (h.purpose === 'answer') === !!h.run_id &&
      (h.purpose === 'answer') === Number.isSafeInteger(h.run_seq),
  );
  check((h.phase === 'ended') === statuses.indexOf(h.status) >= 3);
  if (h.phase === 'ended') check(h.finished_at && !h.ticking);
  check(!!h.completed_version_id === (h.purpose === 'answer' && h.visible_status === 'completed'));
}

function validate(item: Item) {
  if (item.kind === 'tool')
    check(
      ['read', 'search', 'fetch', 'edit', 'delete', 'move', 'execute', 'other'].includes(
        item.body.kind,
      ) && Number.isSafeInteger(item.body.detail_revision),
    );
  if (item.kind === 'image')
    check(
      ['pending', 'available', 'missing', 'expired', 'rejected'].includes(item.body.state) &&
        ['tool', 'assistant', 'generated'].includes(item.body.origin),
    );
  if (item.kind === 'interaction')
    check(
      ['open', 'answered', 'denied', 'expired', 'withdrawn'].includes(item.body.state) &&
        ['permission', 'question', 'form', 'plan'].includes(item.body.kind),
    );
  if (item.kind === 'background' || item.kind === 'agent')
    check(
      ['required', 'independent', 'checking'].includes(item.body.role) &&
        [
          'running',
          'waiting_user',
          'stopping',
          'completed',
          'failed',
          'cancelled',
          'interrupted',
          'unconfirmed',
        ].includes(item.body.state),
    );
  if (item.kind === 'plan')
    check(
      item.body.entries.every((e) =>
        ['pending', 'in_progress', 'completed', 'skipped', 'failed'].includes(e.state),
      ),
    );
  check(
    kinds.includes(item.kind) &&
      item.item_id &&
      Number.isSafeInteger(item.position) &&
      item.position > 0 &&
      Number.isSafeInteger(item.revision) &&
      item.revision > 0,
  );
  if (item.kind === 'tool')
    check(
      [
        'pending',
        'in_progress',
        'completed',
        'failed',
        'cancelled',
        'interrupted',
        'unconfirmed',
      ].includes(item.body.state),
    );
  if (item.kind === 'image' && item.body.state === 'available')
    check(
      item.body.width &&
        item.body.height &&
        item.body.bytes &&
        isPreviewImageMime(item.body.mime),
    );
  if (item.kind === 'text')
    check(
      typeof item.body.text === 'string' && ['assistant', 'summary'].includes(item.body.channel),
    );
}

export function snapshotPage(s: Snapshot) {
  checkHead(s.head, s.cursor);
  let last = 0;
  const keys = new Set<string>();
  for (const item of s.items) {
    validate(item);
    check(
      !keys.has(item.item_id) &&
        item.position > last &&
        (!item.parent_item_id || keys.has(item.parent_item_id)),
    );
    last = item.position;
    keys.add(item.item_id);
  }
  return s;
}

/** Commit only after checking all revisions and relationships. */
export function applyBatch(prev: Snapshot | undefined, batch: Batch): Snapshot {
  const { execution_id, epoch, head, from_cursor, to_cursor, changes } = batch;
  checkHead(head, to_cursor);
  check(
    batch.v === 1 &&
      changes.length &&
      from_cursor === (prev?.cursor ?? 0) &&
      to_cursor === from_cursor + 1,
  );
  if (prev) {
    check(
      prev.execution_id === execution_id &&
        prev.epoch === epoch &&
        prev.head.branch_id === head.branch_id,
    );
    if (prev.head.phase === 'ended') check(head.status === prev.head.status && !head.ticking);
  } else check(changes[0].type === 'turn.started');
  const items = new Map(prev?.items.map((i) => [i.item_id, i]));
  for (const change of changes) {
    if (!('item_id' in change)) {
      check(
        ['turn.started', 'turn.updated', 'turn.finished', 'turn.visibility'].includes(change.type),
      );
      if (change.type === 'turn.finished') check(head.phase === 'ended');
      continue;
    }
    check(
      [
        'text.delta',
        'text.closed',
        'text.replace',
        'tool.started',
        'tool.updated',
        'tool.finished',
        'agent.updated',
        'background.updated',
        'plan.updated',
        'interaction.requested',
        'interaction.resolved',
        'guidance.accepted',
        'image.pending',
        'image.available',
        'image.unavailable',
        'notice.updated',
      ].includes(change.type),
    );
    const { item_id, position, revision, parent_item_id, agent_id } = change;
    const existing = items.get(item_id);
    const kind = change.type.split('.')[0];
    if (existing)
      check(
        existing.kind === kind &&
          existing.position === position &&
          existing.parent_item_id === parent_item_id &&
          existing.agent_id === agent_id,
      );
    if (!existing && prev?.before && position < prev.before && kind !== 'interaction') continue;
    check(revision === (existing?.revision ?? 0) + 1);
    let body: Item['body'];
    if (change.type === 'text.delta') {
      check(
        change.body.append && (!existing || (existing.kind === 'text' && !existing.body.closed)),
      );
      body = {
        channel: change.body.channel,
        closed: false,
        text: (existing?.kind === 'text' ? existing.body.text : '') + change.body.append,
      };
    } else body = change.body;
    const item = { kind, body, item_id, position, revision, parent_item_id, agent_id } as Item;
    if (item.kind === 'text') {
      if (change.type === 'text.closed') check(item.body.closed);
      item.range = existing?.kind === 'text' ? existing.range : null;
    }
    validate(item);
    items.set(item_id, item);
  }
  const result = [...items.values()].sort((a, b) => a.position - b.position);
  let offset = 0;
  for (const [index, item] of result.entries()) {
    if (item.kind !== 'text' || item.body.channel !== 'assistant' || item.agent_id) continue;
    if (!offset && prev?.before && item.range) offset = item.range.start_cp;
    const original = prev?.items[index];
    const end =
      offset +
      (original === item && item.range
        ? item.range.end_cp - item.range.start_cp
        : Array.from(item.body.text).length);
    if (item.range?.start_cp !== offset || item.range.end_cp !== end)
      result[index] = { ...item, range: { start_cp: offset, end_cp: end } };
    offset = end;
  }
  return snapshotPage({
    execution_id,
    epoch,
    cursor: to_cursor,
    head,
    mode: 'snapshot',
    items: result,
    before: prev?.before ?? null,
  });
}

export interface Block {
  id: string;
  answer_offset: number;
  items: Item[];
}

export function blocks(timeline?: Snapshot): Block[] {
  const rows: Block[] = [];
  let offset = 0,
    group: Block | undefined;
  for (const item of timeline?.items ?? []) {
    if (item.kind === 'text' && item.body.channel === 'assistant' && !item.agent_id) {
      offset = item.range?.end_cp ?? offset + Array.from(item.body.text).length;
      group = undefined;
      continue;
    }
    if (item.kind === 'guidance') {
      group = undefined;
      continue;
    }
    const grouped = item.kind === 'tool';
    if (!grouped || !group || group.items[0].agent_id !== item.agent_id) {
      group = { id: item.item_id, answer_offset: offset, items: [] };
      rows.push(group);
    }
    group.items.push(item);
    if (!grouped) group = undefined;
  }
  return rows;
}

// Offsets are relative to the execution clock. Legacy snapshots only have individual durations.
export function toolSummary(items: Item[], ended: boolean) {
  const first = items[0];
  if (first?.kind !== 'tool') return;
  let start = Infinity;
  let end = 0;
  let timed = true;
  let current: ToolBody | undefined;
  for (const item of items) {
    if (item.kind !== 'tool') return;
    const tool = item.body;
    if (tool.start_ms == null) timed = false;
    else start = Math.min(start, tool.start_ms);

    if (!ended && (tool.state === 'in_progress' || tool.state === 'pending')) {
      if (tool.state === 'in_progress' || current?.state !== 'in_progress') current = tool;
    } else if (tool.end_ms == null) timed = false;
    else end = Math.max(end, tool.end_ms);
  }
  return {
    current,
    duration(elapsed: number) {
      if (!timed) return items.length === 1 ? first.body.duration_ms : null;
      return (current ? elapsed : end) - start;
    },
  };
}
