import type {
  AnswerIndex,
  BranchChanges,
  BranchDetail,
  BranchHead,
  BranchRead,
  BranchSyncResponse,
  BranchTarget,
  BranchTurn,
  SyncTurn,
} from '@/types/api';

export const PAGE_SIZE = 20;
export type Direction = 'before' | 'after';

export function turnCount(detail?: BranchDetail) {
  return detail?.total_turns ?? detail?.turns.length ?? 0;
}

export function versionsOf(turn: BranchTurn): AnswerIndex[] {
  return turn.versions ?? turn.answer_versions;
}

export function hasPreviewEnds(detail: BranchDetail) {
  return (
    detail.total_turns === undefined ||
    !detail.total_turns ||
    (detail.turns[0]?.position === 1 && detail.turns.at(-1)?.position === detail.total_turns)
  );
}

/** A gap is never a visual adjacency, even when both sides are in memory. */
export function visibleRange(detail: BranchDetail, focus?: string): BranchTurn[] {
  const { turns, total_turns } = detail;
  if (total_turns === undefined || turns.length === total_turns) return turns;
  const index = focus ? turns.findIndex((t) => t.question_version_id === focus) : -1;
  let start = index < 0 ? turns.length - 1 : index;
  let end = start;
  while (start > 0 && turns[start - 1].position! + 1 === turns[start].position) start--;
  while (end + 1 < turns.length && turns[end].position! + 1 === turns[end + 1].position) end++;
  return turns.slice(start, end + 1);
}

export class InvalidBranchSync extends Error {
  constructor() {
    super('对话加载不完整，请刷新重试');
  }
}

export interface Baseline {
  readonly token: string;
  readonly library: string;
  readonly branch: string;
  readonly head: BranchHead;
  readonly rows: ReadonlyMap<string, SyncTurn>;
  readonly questions: ReadonlyMap<string, string>;
  readonly answers: ReadonlyMap<string, BranchChanges['answers'][number]>;
  readonly detail: BranchDetail;
}

function check(value: unknown): asserts value {
  if (!value) throw new InvalidBranchSync();
}
function id(value: unknown): value is string {
  return typeof value === 'string' && value.length > 0;
}
function unique<T>(items: T[] | undefined, key: (t: T) => string) {
  const found = new Set<string>();
  check(items === undefined || Array.isArray(items));
  for (const item of items ?? []) {
    check(item && id(key(item)) && !found.has(key(item)));
    found.add(key(item));
  }
  return found;
}

function validateRange(detail: BranchDetail, read: BranchRead, target: BranchTarget | null) {
  const positions = new Set(detail.turns.map((t) => t.position));
  const total = turnCount(detail);
  const covered = (start: number, end: number) => {
    for (let i = Math.max(1, start); i <= Math.min(end, total); i++) check(positions.has(i));
  };
  covered(total - PAGE_SIZE + 1, total);
  if (read.mode === 'locate') {
    check(target && target.version_id === read.at && id(target.question_version_id));
    const turn = detail.turns.find((t) => t.question_version_id === target.question_version_id);
    const current =
      turn && (turn.question_version_id === read.at || turn.active_answer_version_id === read.at);
    if (target.view === 'history') {
      check(!current);
    } else {
      check(target.view === 'current' && current && turn?.position);
      const start = Math.floor((turn.position - 1) / PAGE_SIZE) * PAGE_SIZE + 1;
      covered(start, start + PAGE_SIZE - 1);
    }
  } else {
    check(target === null);
    if (read.mode === 'tail') return;
    const p = detail.turns.find((t) => t.question_version_id === read.at)?.position;
    check(p);
    if (read.mode === 'before') covered(p - PAGE_SIZE, p);
    else covered(p, p + PAGE_SIZE);
  }
}

function validateHead(head: BranchHead) {
  check(
    head &&
      id(head.tree_id) &&
      typeof head.title === 'string' &&
      Number.isInteger(head.total_turns) &&
      head.total_turns >= 0 &&
      (head.total_turns
        ? id(head.first_question_version_id)
        : head.first_question_version_id === null) &&
      (head.parent_branch_id === null || id(head.parent_branch_id)) &&
      (head.current_tip_version_id === null || id(head.current_tip_version_id)) &&
      Number.isInteger(head.revision) &&
      Number.isInteger(head.session_generation) &&
      Number.isInteger(head.preference_revision) &&
      (id(head.harness_id) ||
        (head.harness_id === null &&
          head.parent_branch_id === null &&
          head.total_turns === 0 &&
          head.current_tip_version_id === null &&
          head.next_model === null &&
          head.next_effort === null)) &&
      (head.next_model === null || typeof head.next_model === 'string') &&
      (head.next_effort === null || typeof head.next_effort === 'string'),
  );
}

function merge(
  old: Baseline | undefined,
  data: BranchSyncResponse,
  read: BranchRead,
  library: string,
  branch: string,
): Baseline {
  check(
    data &&
      data.library_id === library &&
      data.branch_id === branch &&
      id(data.token) &&
      data.base === (old?.token ?? null) &&
      (!old || (old.library === library && old.branch === branch)),
  );
  if (data.kind === 'same') {
    check(old && data.token === old.token && !('changes' in data));
    validateRange(old.detail, read, data.target);
    return old;
  }
  const reset = data.kind === 'reset';
  check((reset || (data.kind === 'delta' && old)) && data.token !== data.base && data.changes);
  const prior = reset ? undefined : old;
  const c = data.changes;
  if (reset)
    check(
      ['head', 'source', 'turns', 'questions', 'answers', 'removed', 'active_run'].every((k) =>
        Object.hasOwn(c, k),
      ) && c.removed?.length === 0,
    );
  const head = 'head' in c ? c.head : prior?.head;
  check(head);
  validateHead(head);
  if (old)
    check(
      head.tree_id === old.head.tree_id &&
        head.revision >= old.head.revision &&
        head.preference_revision >= old.head.preference_revision,
    );
  const source = 'source' in c ? c.source : prior?.detail.source;
  check(source !== undefined);
  check(
    source === null
      ? head.parent_branch_id === null
      : source &&
          source.parent_branch_id === head.parent_branch_id &&
          source.anchor.child_branch_id === branch &&
          id(source.anchor.message_version_id),
  );
  const run = 'active_run' in c ? c.active_run : prior?.detail.active_run;
  check(
    run === null ||
      (run &&
        run.branch_id === branch &&
        id(run.run_id) &&
        id(run.message_id) &&
        id(run.answer_version_id) &&
        typeof run.text === 'string' &&
        Number.isInteger(run.seq) &&
        ['queued', 'running', 'cancelling'].includes(run.status)),
  );
  const previousRun = prior?.detail.active_run;
  if (run && previousRun?.run_id === run.run_id) check(run.seq >= previousRun.seq);

  const rows = new Map(prior?.rows);
  const questions = new Map(prior?.questions);
  const answers = new Map(prior?.answers);
  const removed = unique(c.removed, (q) => q);
  for (const q of removed) {
    check(rows.delete(q));
    questions.delete(q);
  }
  unique(c.turns, (t) => t.question_version_id);
  unique(c.questions, (q) => q.question_version_id);
  const incoming = unique(c.answers, (a) => a.id);
  for (const t of c.turns ?? []) {
    check(!removed.has(t.question_version_id) && !('question_text' in t || 'answer_versions' in t));
    rows.set(t.question_version_id, t);
  }
  for (const q of c.questions ?? []) {
    check(rows.has(q.question_version_id) && typeof q.question_text === 'string');
    questions.set(q.question_version_id, q.question_text);
  }
  for (const a of c.answers ?? []) {
    check(typeof a.raw_text === 'string' && typeof a.normalized_text === 'string');
    answers.set(a.id, a);
  }
  const positions = new Set<number>(),
    messages = new Set<string>(),
    versions = new Set<string>(),
    shown = new Set<string>();
  const turns: BranchTurn[] = [];
  for (const [q, row] of rows) {
    const { display, ...turn } = row;
    const p = turn.position;
    const question = questions.get(q);
    check(
      Number.isInteger(p) &&
        p > 0 &&
        p <= head.total_turns &&
        !positions.has(p) &&
        (p === 1) === (q === head.first_question_version_id) &&
        typeof question === 'string' &&
        id(turn.question_message_id) &&
        !messages.has(turn.question_message_id) &&
        typeof turn.question_created_at === 'string' &&
        typeof turn.can_regenerate === 'boolean' &&
        (turn.regenerate_disabled_reason === null ||
          typeof turn.regenerate_disabled_reason === 'string') &&
        turn.question_files?.question_version_id === q &&
        Array.isArray(turn.versions),
    );
    positions.add(p);
    messages.add(turn.question_message_id);
    for (const version of turn.versions) {
      check(
        id(version.id) &&
          !versions.has(version.id) &&
          (version.question_version_id === undefined || id(version.question_version_id)) &&
          Number.isInteger(version.version_index) &&
          version.version_index > 0 &&
          (version.run_id === null || id(version.run_id)) &&
          [
            'queued',
            'running',
            'cancelling',
            'completed',
            'failed',
            'interrupted',
            'cancelled',
          ].includes(version.status),
      );
      versions.add(version.id);
    }
    const active = run?.message_id === turn.question_message_id ? run : null;
    if (active)
      check(
        active.answer_version_id === turn.active_answer_version_id &&
          (!active.question_files || active.question_files.question_version_id === q),
      );
    if (display === null) {
      check(turn.active_answer_version_id === null && !turn.versions.length);
      turns.push({ ...turn, question_text: question, answer_versions: [] });
      continue;
    }
    const index = turn.versions.find((v) => v.id === display.id);
    check(
      index &&
        display.id === turn.active_answer_version_id &&
        display.branch_id === branch &&
        display.role === 'assistant' &&
        index.run_id === display.run_id &&
        index.status === display.status &&
        index.version_index === display.version_index &&
        !('raw_text' in display || 'normalized_text' in display) &&
        Array.isArray(display.anchors) &&
        display.anchors.every((a) => a.message_version_id === display.id),
    );
    const body = active ? { raw_text: active.text, normalized_text: '' } : answers.get(display.id);
    check(body);
    if (active) check(display.run_id === active.run_id && !incoming.has(display.id));
    else {
      check(!['queued', 'running', 'cancelling'].includes(display.status));
      shown.add(display.id);
    }
    turns.push({ ...turn, question_text: question, answer_versions: [{ ...display, ...body }] });
  }
  if (
    run &&
    (rows.size === head.total_turns ||
      versions.has(run.answer_version_id) ||
      (run.question_files && rows.has(run.question_files.question_version_id)))
  ) {
    check(messages.has(run.message_id));
  }
  for (const key of answers.keys()) {
    if (!shown.has(key)) {
      check(!incoming.has(key));
      answers.delete(key);
    }
  }
  turns.sort((a, b) => a.position! - b.position!);
  const detail: BranchDetail = { ...head, id: branch, source, active_run: run, turns };
  validateRange(detail, read, data.target);
  return { token: data.token, library, branch, head, rows, questions, answers, detail };
}

/** Build a detached candidate. The caller atomically publishes it only while still authorized. */
export function mergeBranch(
  old: Baseline | undefined,
  data: BranchSyncResponse,
  read: BranchRead,
  library: string,
  branch: string,
) {
  try {
    return merge(old, data, read, library, branch);
  } catch {
    throw new InvalidBranchSync();
  }
}
