import { describe, expect, it } from 'vitest';
import { MockCurioServer } from '@/api/mock/mockServer';
import {
  InvalidBranchSync,
  hasPreviewEnds,
  mergeBranch,
  versionsOf,
  visibleRange,
} from '@/engine/branchSync';
import type { BranchSyncResponse } from '@/types/api';
import { branchId as id, seedTurns } from '../branchSyncFixture';

const tail = { mode: 'tail' } as const;
async function sample(n = 100) {
  const mock = new MockCurioServer({ persist: false, branchSync: true });
  const branch = seedTurns(mock, n);
  const api = mock.api;
  const { library_id: library } = await api.listProjects();
  api.setLibrary(library);
  const reset = await api.syncBranch(id, tail);
  if (reset.kind !== 'reset') throw new Error('expected reset');
  const initial = mergeBranch(undefined, reset, tail, library, id);
  return { mock, branch, api, library, reset, initial };
}

describe('branch projections and validation', () => {
  it.each([0, 1, 19, 20, 21, 100])('opens %i turns with current bodies only', async (n) => {
    const { initial, reset } = await sample(n);
    expect(initial.detail.total_turns).toBe(n);
    expect(initial.detail.turns).toHaveLength(Math.min(n, 20));
    expect(hasPreviewEnds(initial.detail)).toBe(n <= 20);
    expect(JSON.stringify(reset)).not.toContain('独有回答【5-1】');
    expect(reset.changes.answers).toHaveLength(Math.min(n, 20));
    expect(reset.changes.questions).toHaveLength(Math.min(n, 20));
  });
  it('locates across gaps, merges overlap, isolates versions and distinguishes explicit empty text', async () => {
    const { mock, api, library, initial } = await sample();
    let view = initial;
    const read = async (mode: 'locate' | 'before' | 'after', at: string) => {
      const request = { mode, at };
      const data = await api.syncBranch(id, request, view.token);
      view = mergeBranch(view, data, request, library, id);
      return data;
    };
    await read('before', 'q81');
    await read('locate', 'answer-5-5');
    expect(view.detail.turns).toHaveLength(60);
    expect(hasPreviewEnds(view.detail)).toBe(true);
    expect(visibleRange(view.detail, 'q5')).toHaveLength(20);
    expect(visibleRange(view.detail)).toHaveLength(40);
    expect(versionsOf(view.detail.turns[4])).toHaveLength(5);
    expect(view.detail.turns[4].answer_versions).toHaveLength(1);
    const previous = view;
    expect(await read('locate', 'answer-5-1')).toMatchObject({
      kind: 'same',
      target: { view: 'history' },
    });
    expect(view).toBe(previous);
    await read('after', 'q20');
    await read('after', 'q40');
    expect(visibleRange(view.detail, 'q5')).toHaveLength(100);
    expect((await read('after', 'q40')).kind).toBe('same');
    mock.state.versions['answer-5-5'].raw_text = '';
    expect(await read('locate', 'q5')).toMatchObject({
      kind: 'delta',
      changes: { answers: [{ raw_text: '' }] },
    });
    expect(view.detail.turns[4].answer_versions[0].raw_text).toBe('');
    expect(previous.detail.turns[4].answer_versions[0].raw_text).not.toBe('');
    mock.syncIndex.clear();
    expect((await read('before', 'q41')).kind).toBe('reset');
    expect(visibleRange(view.detail, 'q41').map((t) => t.position)).toEqual(
      Array.from({ length: 21 }, (_, i) => 21 + i),
    );
  });

  it('fails atomically on missing bodies, inconsistent identities, positions, targets or base', async () => {
    const { reset, initial, library } = await sample(2);
    const invalid = (wire: BranchSyncResponse) =>
      expect(() => mergeBranch(undefined, wire, tail, library, id)).toThrow(InvalidBranchSync);
    const c = reset.changes;
    for (const change of [
      { turns: [c.turns[0]] },
      { turns: [c.turns[0], { ...c.turns[1], position: 1 }] },
      { questions: [] },
      { questions: [...c.questions, c.questions[0]] },
      { answers: [] },
      { head: { ...c.head, total_turns: 5 } },
      { head: { ...c.head, harness_id: null, next_model: null, next_effort: null } },
      { head: { ...c.head, first_question_version_id: 'wrong' } },
      {
        turns: [
          { ...c.turns[0], active_answer_version_id: c.turns[1].active_answer_version_id },
          c.turns[1],
        ],
      },
      { active_run: undefined },
      { source: undefined },
      { removed: ['q2'] },
      {
        active_run: {
          branch_id: id,
          run_id: 'r',
          message_id: 'not-on-path',
          answer_version_id: 'absent',
          seq: 1,
          status: 'running',
          text: '',
          question_files: c.turns[0].question_files,
        },
      },
    ])
      invalid({ ...reset, changes: { ...c, ...change } } as BranchSyncResponse);
    invalid({ ...reset, branch_id: 'other' });
    invalid({ ...reset, library_id: 'other' });
    invalid({ ...reset, base: 'stale' });
    const same = { ...reset, kind: 'same', token: initial.token, base: initial.token } as const;
    expect(() => mergeBranch(initial, same, tail, library, id)).toThrow(InvalidBranchSync);
    expect(() =>
      mergeBranch(
        initial,
        {
          ...reset,
          base: initial.token,
          token: 'new',
          kind: 'delta',
          changes: { active_run: null },
        },
        { mode: 'locate', at: 'q1' },
        library,
        id,
      ),
    ).toThrow(InvalidBranchSync);
    expect(initial.detail.turns.map((t) => t.position)).toEqual([1, 2]);
  });
});
