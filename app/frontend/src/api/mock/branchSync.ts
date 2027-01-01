import { PAGE_SIZE } from '@/engine/branchSync';
import { generateUuid } from '@/lib/utils';
import type {
  BranchChanges,
  BranchDetail,
  BranchRead,
  BranchSyncResponse,
  BranchTarget,
} from '@/types/api';
import { failure } from './catalog';
import type { MockDbState } from './seedData';

/** A material source can point to a question that left the path on regeneration. */
export function historicalLocation(state: MockDbState, versionId: string) {
  for (const [parent, path] of Object.entries(state.historical_subsequent)) {
    for (const [index, turn] of path.entries()) {
      const question =
        turn.question_files?.question_version_id ?? `qv-hist-${turn.question_message_id}`;
      if (question !== versionId && turn.answer_version?.id !== versionId) continue;
      const branch = turn.answer_version?.branch_id ?? state.versions[parent]?.branch_id;
      if (branch) return { branch, question, turn, later: path.slice(index + 1) };
    }
  }
}

function changed(a: unknown, b: unknown) {
  return JSON.stringify(a) !== JSON.stringify(b);
}

function difference(next: BranchChanges, old: BranchChanges): Partial<BranchChanges> {
  const out: Partial<BranchChanges> = {};
  if (changed(next.head, old.head)) out.head = next.head;
  if (changed(next.source, old.source)) out.source = next.source;
  if (changed(next.active_run, old.active_run)) out.active_run = next.active_run;
  const byQuestion = (t: { question_version_id: string }) => t.question_version_id;
  function updates<T>(rows: T[], before: T[], key: (item: T) => string) {
    const prior = new Map(before.map((t) => [key(t), t]));
    return rows.filter((t) => changed(t, prior.get(key(t))));
  }
  const turns = updates(next.turns, old.turns, byQuestion);
  const questions = updates(next.questions, old.questions, byQuestion);
  const answers = updates(next.answers, old.answers, (v) => v.id);
  const keep = new Set(next.turns.map(byQuestion));
  const removed = old.turns.map(byQuestion).filter((q) => !keep.has(q));
  if (turns.length) out.turns = turns;
  if (questions.length) out.questions = questions;
  if (answers.length) out.answers = answers;
  if (removed.length) out.removed = removed;
  return out;
}

/** Test-only state. Deliberately separate from the persisted mock database. */
export class MockBranchSync {
  private entries = new Map<
    string,
    { library: string; branch: string; time: number; page: BranchChanges }
  >();
  clear() {
    this.entries.clear();
  }

  read(
    library: string,
    detail: BranchDetail,
    read: BranchRead,
    base?: string,
    historyQuestion?: string,
  ): BranchSyncResponse {
    const { id, turns, source, active_run, ...head } = detail;
    const saved = base ? this.entries.get(base) : undefined;
    const old =
      saved &&
      saved.library === library &&
      saved.branch === id &&
      performance.now() - saved.time < 900_000
        ? saved.page
        : undefined;
    const keep = new Set(old?.turns.map((t) => t.question_version_id));
    const include = (start: number, end: number) => {
      for (const t of turns.slice(Math.max(0, start), end)) keep.add(t.question_version_id);
    };
    include(turns.length - PAGE_SIZE, turns.length);
    let target: BranchTarget | null = null;
    const displayId = (t: BranchDetail['turns'][number]) =>
      active_run?.message_id === t.question_message_id
        ? active_run.answer_version_id
        : t.active_answer_version_id;
    if (read.mode !== 'tail') {
      const i = turns.findIndex(
        (t) =>
          t.question_version_id === read.at ||
          (read.mode === 'locate' && t.answer_versions.some((v) => v.id === read.at)),
      );
      const t = turns[i];
      if (!t && !historyQuestion) failure('NOT_FOUND');
      if (read.mode === 'locate') {
        const current = t && (t.question_version_id === read.at || displayId(t) === read.at);
        target = {
          version_id: read.at,
          question_version_id: t?.versions?.find(v => v.id === read.at)?.question_version_id
            ?? t?.question_version_id ?? historyQuestion!,
          view: current ? 'current' : 'history',
        };
        if (current) {
          const pos = Math.floor(i / PAGE_SIZE) * PAGE_SIZE;
          include(pos, pos + PAGE_SIZE);
        }
      } else {
        if (!t) failure('REVISION_CONFLICT');
        if (read.mode === 'before') include(i - PAGE_SIZE, i + 1);
        else include(i, i + 1 + PAGE_SIZE);
      }
    }
    const page: BranchChanges = {
      head: {
        ...head,
        harness_id: head.harness_id ?? null,
        next_model: head.next_model ?? null,
        next_effort: head.next_effort ?? null,
        preference_revision: head.preference_revision ?? 1,
        unread: head.unread ?? null,
        event_version: head.event_version ?? 0,
        total_turns: turns.length,
        first_question_version_id: turns[0]?.question_version_id ?? null,
      },
      source,
      active_run,
      turns: [],
      questions: [],
      answers: [],
      removed: [],
    };
    turns.forEach((t, i) => {
      if (!keep.has(t.question_version_id)) return;
      const { question_text, answer_versions, ...fields } = t;
      const answer = answer_versions.find((a) => a.id === displayId(t));
      const versions = t.versions ?? answer_versions.map(({ id, version_index, run_id, status }) => ({
        id,
        version_index,
        run_id,
        status,
      }));
      let display = null;
      if (answer) {
        const { raw_text, normalized_text, ...meta } = answer;
        display = meta;
        if (answer.id !== active_run?.answer_version_id)
          page.answers.push({ id: answer.id, raw_text, normalized_text });
      }
      page.questions.push({ question_version_id: t.question_version_id, question_text });
      page.turns.push({
        ...fields,
        active_answer_version_id: displayId(t),
        position: i + 1,
        display,
        versions,
      });
    });
    const envelope = { library_id: library, branch_id: id, base: base ?? null, target };
    const changes = old ? difference(page, old) : page;
    if (saved && old && !Object.keys(changes).length) {
      saved.time = performance.now();
      return { ...envelope, kind: 'same', token: base! };
    }
    const token = generateUuid();
    this.entries.set(token, {
      library,
      branch: id,
      time: performance.now(),
      page: structuredClone(page),
    });
    if (this.entries.size > 256) this.entries.delete(this.entries.keys().next().value!);
    return old
      ? { ...envelope, kind: 'delta', token, changes }
      : { ...envelope, kind: 'reset', token, changes: page };
  }
}
