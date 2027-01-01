import { codePointLength } from '@/engine/textModel';
import { generateUuid } from '@/lib/utils';
import type { CurioApiClient } from '@/api/http';
import type {
  DraftRecord,
  QueueCommand,
  QueueItem,
  QueueReceipt,
  QueueSnapshot,
  RunSnapshot,
  SubmitQuestionRequest,
} from '@/types/api';
import type { WsServerEvent } from '@/types/ws';
import type { MockDbState } from './seedData';
import { directory, failure } from './catalog';

type StoredItem = QueueItem & { draft: DraftRecord; body: SubmitQuestionRequest };
type Queue = { revision: number; paused: string | null; after: string | null; items: StoredItem[] };
export type Queues = Record<string, Queue>;

export class MockQuestionQueue {
  private receipts = new Map<string, { hash: string; receipt: QueueReceipt }>();
  private pendingBreaks = new Set<string>();
  constructor(
    private state: () => MockDbState,
    private api: () => CurioApiClient,
    private emit: (event: WsServerEvent) => void,
    private save: () => void,
    private verbosity: (rid: string) => QueueItem['response_verbosity'],
  ) {}
  consumeBreak(runId: string): boolean {
    return this.pendingBreaks.delete(runId);
  }
  private get(id: string): Queue {
    const all = (this.state().queues ??= {});
    return (all[id] ??= { revision: 0, after: null, paused: null, items: [] });
  }
  meta(id: string) {
    const q = this.get(id);
    return { queue_revision: q.revision, has_queue_items: !!q.items.length };
  }
  private changed(id: string, moved?: { item_id: string; moved_to_branch_id: string }) {
    this.get(id).revision++;
    this.save();
    this.emit({ type: 'queue.changed', branch_id: id, ...this.meta(id), ...moved });
  }
  snapshot(id: string): QueueSnapshot {
    const q = this.get(id);
    const branch = this.state().branches[id];
    const run = branch.active_run_id ? this.state().runs[branch.active_run_id] : null;
    const rows = q.items.map(({ draft: _draft, body, ...item }) => {
      const same =
        !!run &&
        run.harness_id === item.harness_id &&
        run.model === body.model &&
        run.effort === body.effort &&
        this.verbosity(run.run_id) === item.response_verbosity;
      return {
        ...item,
        can_steer:
          same &&
          !q.paused &&
          item.state === 'waiting' &&
          run.status === 'running' &&
          !!run.accepting_guidance &&
          !run.pending_approval,
        can_withdraw: item.state === 'waiting',
        steer_unavailable_reason: same ? null : 'different_target',
      };
    });
    return structuredClone({
      library_id: directory(this.state()).library,
      branch_id: id,
      queue_revision: q.revision,
      after_run_id: q.after,
      tip_version_id: branch.turns.at(-1)?.active_answer_version_id ?? null,
      paused: !!q.paused,
      reason: q.paused,
      items: rows.filter((x) => x.state !== 'withdrawn'),
      withdrawn: rows.filter((x) => x.state === 'withdrawn'),
    });
  }
  lookup(key: string, id: string, op: QueueReceipt['operation']) {
    const r = this.receipts.get(key)?.receipt;
    if (!r) return { status: 'closed' as const };
    if (r.branch_id !== id || op !== r.operation) failure('KEY_CONFLICT');
    return {
      status: 'accepted' as const,
      receipt: r,
      progress: { state: 'accepted', current_branch_id: id, run_id: null },
    };
  }
  private steer(id: string, q: Queue, item: StoredItem, run: RunSnapshot) {
    const prev = run.guidance?.at(-1)?.answer_offset ?? 0;
    const answer_offset = Math.max(prev, codePointLength(run.text));
    if (run.text.trim()) this.pendingBreaks.add(run.run_id);
    const guidance = {
      item_id: item.item_id,
      question: item.question,
      path_spans: item.path_spans,
      ordinal: (run.guidance?.length ?? 0) + 1,
      delivery: 'observed' as const,
      answer_offset,
      created_at: new Date().toISOString(),
      question_files: item.question_files,
    };
    run.guidance = [...(run.guidance ?? []), guidance];
    this.state().versions[run.answer_version_id].guidance = run.guidance;
    this.emit({
      type: 'run.guidance',
      branch_id: id,
      run_id: run.run_id,
      seq: ++run.seq,
      guidance,
    });
    q.items.splice(q.items.indexOf(item), 1);
  }
  command(id: string, cmd: QueueCommand, rev: number, key: string) {
    const hash = JSON.stringify([id, cmd, rev]);
    const old = this.receipts.get(key);
    if (old) {
      if (hash !== old.hash) failure('KEY_CONFLICT');
      return old.receipt;
    }
    const q = this.get(id);
    const db = this.state();
    const branch = db.branches[id];
    const run = branch.active_run_id ? db.runs[branch.active_run_id] : undefined;
    if (q.revision !== rev) failure('QUEUE_CHANGED');
    const result: QueueReceipt = {
      branch_id: id,
      operation: `queue_${cmd.action}`,
      request_id: generateUuid(),
      queue_revision: rev + 1,
    };
    if (cmd.action === 'add') {
      const body = cmd.body;
      const draft = body.draft_id && db.drafts[body.draft_id];
      if (
        !draft ||
        draft.branch_id !== id ||
        draft.draft_revision !== body.draft_revision ||
        draft.question.trim() !== body.question.trim()
      )
        failure('DRAFT_CONFLICT');
      if ((run?.run_id ?? null) !== body.expected_run_id) failure('RUN_CHANGED');
      result.item_id = generateUuid();
      const item: StoredItem = {
        item_id: result.item_id,
        position: q.items.length + 1,
        state: 'waiting',
        question: body.question,
        path_spans: body.path_spans,
        draft,
        body: structuredClone(body),
        harness_id: body.harness_id!,
        model: body.model!,
        effort: body.effort,
        response_verbosity: body.response_verbosity ?? db.settings.response_verbosity,
        can_control: true,
        can_steer: false,
        can_withdraw: true,
        preparation_request_id: null,
        target_run_id: null,
        steer_unavailable_reason: null,
        question_files: {
          attachments: draft.uploads.flatMap((x) => (x.attachment ? [x.attachment] : [])),
          focus_attachment_ids: [...draft.focus_attachment_ids],
        },
      };
      q.items.push(item);
      delete db.drafts[draft.draft_id];
      if (run) q.after = run.run_id;
      if (run && body.prefer_steer && this.snapshot(id).items.at(-1)?.can_steer) {
        this.steer(id, q, item, run);
        result.target_run_id = run.run_id;
      }
    } else if (cmd.action === 'resume') {
      if (!q.paused || run) failure('QUEUE_CHANGED');
      q.paused = null;
    } else {
      const item = q.items.find((x) => x.item_id === cmd.item);
      if (!item) failure('QUEUE_CHANGED');
      result.item_id = item.item_id;
      if (cmd.action === 'steer') {
        if (
          !run ||
          run.run_id !== cmd.body.expected_run_id ||
          !this.snapshot(id).items.find((x) => x.item_id === cmd.item)?.can_steer
        )
          failure('GUIDANCE_UNAVAILABLE');
        this.steer(id, q, item, run);
        result.target_run_id = run.run_id;
      } else {
        const occupied = Object.values(db.drafts).some(
          (d) =>
            d.branch_id === id &&
            d.kind === 'question' &&
            (d.question || d.uploads.length || d.focus_attachment_ids.length),
        );
        if (cmd.action === 'restore' && occupied) failure('DRAFT_CONFLICT');
        if (
          cmd.action === 'restore' ||
          (cmd.action === 'withdraw' && cmd.body.restore_if_empty && !occupied)
        ) {
          const draft = item.draft;
          db.drafts[draft.draft_id] = draft;
          result.draft_id = draft.draft_id;
          result.draft_revision = draft.draft_revision;
          q.items.splice(q.items.indexOf(item), 1);
        } else item.state = 'withdrawn';
      }
    }
    this.receipts.set(key, { hash, receipt: result });
    this.changed(id);
    if (cmd.action === 'resume') void this.advance(id);
    return result;
  }
  finished(run: RunSnapshot) {
    this.pendingBreaks.delete(run.run_id);
    if (!this.get(run.branch_id).items.some((x) => x.state === 'waiting')) return;
    const q = this.get(run.branch_id);
    q.after = run.run_id;
    q.paused = run.status === 'completed' ? null : run.status;
    this.changed(run.branch_id);
    if (!q.paused) queueMicrotask(() => void this.advance(run.branch_id));
  }
  private async advance(id: string) {
    const db = this.state(),
      q = this.get(id),
      branch = db.branches[id];
    const item = q.items.find((x) => x.state !== 'withdrawn');
    if (!branch || branch.active_run_id || q.paused || item?.state !== 'waiting') return;
    const tip = branch.turns.at(-1)?.active_answer_version_id ?? null;
    const params = { ...item.body, response_verbosity: item.response_verbosity };
    const cross = item.harness_id !== (branch.harness_id ?? db.capabilities.harness_id);
    const draft = {
      ...item.draft,
      branch_id: id,
      harness_id: cross ? item.harness_id : null,
      question: item.question,
      path_spans: item.path_spans,
      model: item.model,
      effort: item.effort,
    };
    db.drafts[draft.draft_id] = draft;
    item.state = 'preparing';
    try {
      if (cross) {
        if (!tip) failure('INVALID_ANCHOR');
        const request = await this.api().createChildBranch(
          id,
          {
            ...params,
            revision: db.trees[branch.tree_id].summary.revision,
            origin: 'harness_switch',
            anchor: { kind: 'answer', message_version_id: tip },
          },
          generateUuid(),
        );
        item.preparation_request_id = request.request_id;
        this.changed(id);
        let result = await this.api().getRequest(request.request_id);
        while (result.status === 'preparing') {
          await new Promise((resolve) => setTimeout(resolve, 100));
          result = await this.api().getRequest(request.request_id);
        }
        if (!result.branch_id || !result.run_id) failure('QUEUE_CHANGED');
        const dest = this.get(result.branch_id);
        dest.after = result.run_id;
        dest.items = q.items.filter((x) => x !== item && x.state === 'waiting');
        q.items = q.items.filter((x) => x.state === 'withdrawn');
        this.changed(result.branch_id);
        this.changed(id, { moved_to_branch_id: result.branch_id, item_id: item.item_id });
        return;
      }
      const next = await this.api().submitQuestion(
        id,
        { ...params, tip_version_id: tip },
        generateUuid(),
      );
      q.items.splice(q.items.indexOf(item), 1);
      q.after = next.run_id;
    } catch {
      delete db.drafts[draft.draft_id];
      q.paused = 'preparation_failed';
      item.state = 'waiting';
    }
    this.changed(id);
  }
}
