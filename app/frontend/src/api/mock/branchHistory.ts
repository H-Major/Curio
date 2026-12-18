import { ApiError, DEFAULT_ERROR_MESSAGES } from '@/api/errors';
import type { CreateChildBranchRequest, ModelCapability } from '@/types/api';
import { collectQuestionChainUpTo } from './mockAttachments';
import type { MockBranchRecord, MockDbState } from './seedData';

// Only the mock transport estimates a prompt. The real client always asks the server.
export function mockSummaryTurns(
  db: MockDbState,
  parent: MockBranchRecord,
  request: CreateChildBranchRequest,
  model: ModelCapability,
  files: string[],
) {
  const encoder = new TextEncoder();
  const size = (text: string) => encoder.encode(text).length;
  const anchor = request.anchor;
  const source = parent.turns.find(
    (t) => t.active_answer_version_id === anchor.message_version_id,
  )!;
  const turns = collectQuestionChainUpTo(db, parent.id, source.question_version_id, null);
  const earlier = turns.slice(0, -1).map(({ branchId, questionVersionId }) => {
    const turn = db.branches[branchId].turns.find(
      (t) => t.question_version_id === questionVersionId,
    )!;
    const answer = db.versions[turn.active_answer_version_id!];
    return size(turn.question_text) + size(answer?.raw_text ?? '') + 22;
  });
  const budget = Math.min(200000, Math.floor((model.context_window ?? 258400) * 0.8));
  // Approximate the fixed instructions, separators, material labels and native images.
  let required =
    256 +
    size(request.question) +
    size(source.question_text) +
    size(db.versions[anchor.message_version_id].raw_text);
  if (anchor.kind !== 'answer') required += size(anchor.exact_text) + 15;
  let images = 0;
  for (const id of files) {
    const file = db.attachments[id];
    required += size(file.name) + 80;
    if (images < 4 && model.files?.native_image_extensions.includes(file.extension)) {
      required += 2048;
      images++;
    }
  }
  const room = budget - required;
  const total = earlier.reduce((a, b) => a + b, 0);
  if (total + (earlier.length ? 13 : 0) <= room) return 0;
  if (!earlier.length || room < 16) {
    throw new ApiError(422, {
      code: 'INPUT_TOO_LONG',
      message: DEFAULT_ERROR_MESSAGES.INPUT_TOO_LONG,
      retryable: false,
    });
  }
  let prefix = 0;
  for (let i = 0; i < earlier.length; i++) {
    prefix += earlier[i];
    if (15 + Math.ceil(prefix / 4) + 13 + total - prefix <= room)
      return Math.min(i + 2, earlier.length);
  }
  return earlier.length;
}
