import type { MockCurioServer } from '@/api/mock/mockServer';

export const branchId = 'b-root';

/** Unique strings make duplicated bodies visible in protocol assertions. */
export function seedTurns(server: MockCurioServer, total = 100, multi = 5) {
  const { branches, versions } = server.state;
  const branch = branches[branchId];
  const first = branch.turns[0];
  const example = versions[first.answer_version_ids[0]];
  branch.turns = Array.from({ length: total }, (_, i) => {
    const n = i + 1;
    const indices = Array.from({ length: n === multi ? 5 : 1 }, (_, index) => {
      const id = `answer-${n}-${index + 1}`;
      const text = `独有回答【${n}-${index + 1}】`;
      versions[id] = {
        ...example,
        id,
        message_id: 'a' + n,
        version_index: index + 1,
        run_id: 'run-' + id,
        raw_text: text,
        normalized_text: text,
        anchors: [],
      };
      return id;
    });
    return {
      ...first,
      question_message_id: 'm' + n,
      question_version_id: 'q' + n,
      question_text: `提问【${n}】`,
      active_answer_version_id: indices.at(-1)!,
      answer_version_ids: indices,
    };
  });
  return branch;
}
