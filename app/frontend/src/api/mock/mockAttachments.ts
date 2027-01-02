import { ApiError } from '@/api/errors';
import { buildChildDraftScopeKey, extractFileExtension } from '@/engine/attachmentRules';
import { sharedSessionMessage } from '@/lib/sessionMessages';
import type {
  Attachment,
  AttachmentContextQuery,
  AttachmentPreviewKind,
  BranchAttachmentsResponse,
  DraftRecord,
  MaterialRecord,
  QuestionFiles,
} from '@/types/api';
import type { MockBranchRecord, MockDbState, MockTurnRecord } from './seedData';

const TEXT_PREVIEW_EXTS = new Set([
  'txt',
  'md',
  'json',
  'xml',
  'yaml',
  'yml',
  'csv',
  'tsv',
  'py',
  'ts',
]);

export function resolveMediaAndPreview(ext: string): {
  media_type: string;
  preview_kind: AttachmentPreviewKind;
} {
  const lower = ext.toLowerCase();
  if (lower === 'png') return { media_type: 'image/png', preview_kind: 'image' };
  if (lower === 'jpg' || lower === 'jpeg') return { media_type: 'image/jpeg', preview_kind: 'image' };
  if (lower === 'gif') return { media_type: 'image/gif', preview_kind: 'image' };
  if (lower === 'webp') return { media_type: 'image/webp', preview_kind: 'image' };
  if (lower === 'zip') return { media_type: 'application/zip', preview_kind: 'none' };
  if (lower === 'mp4') return { media_type: 'video/mp4', preview_kind: 'none' };
  if (lower === 'mov') return { media_type: 'video/quicktime', preview_kind: 'none' };
  if (lower === 'pdf') return { media_type: 'application/pdf', preview_kind: 'pdf' };
  if (TEXT_PREVIEW_EXTS.has(lower)) return { media_type: 'text/plain', preview_kind: 'text' };
  if (lower === 'docx') {
    return {
      media_type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
      preview_kind: 'none',
    };
  }
  if (lower === 'doc') return { media_type: 'application/msword', preview_kind: 'none' };
  if (lower === 'pptx') {
    return {
      media_type: 'application/vnd.openxmlformats-officedocument.presentationml.presentation',
      preview_kind: 'none',
    };
  }
  if (lower === 'ppt') return { media_type: 'application/vnd.ms-powerpoint', preview_kind: 'none' };
  if (lower === 'xlsx') {
    return {
      media_type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
      preview_kind: 'none',
    };
  }
  if (lower === 'xls') return { media_type: 'application/vnd.ms-excel', preview_kind: 'none' };
  return { media_type: 'application/octet-stream', preview_kind: 'none' };
}

export function buildAttachmentDto(state: MockDbState, attachmentId: string): Attachment | null {
  const rec = state.attachments[attachmentId];
  if (!rec) return null;
  const blob = state.blobs[rec.blob_id];
  return {
    attachment_id: rec.attachment_id,
    name: rec.name,
    extension: rec.extension,
    media_type: rec.media_type,
    size_bytes: rec.size_bytes,
    availability: blob?.availability ?? 'missing',
    preview_kind: rec.preview_kind,
  };
}

export function buildQuestionFilesDto(state: MockDbState, questionVersionId: string): QuestionFiles {
  const references = state.sharedSessions?.[questionVersionId];
  const message = sharedSessionMessage(
    references?.map((item) => (typeof item === 'string' ? { name: item } : item)) ?? [],
  );
  const shared = message ? { session_message: message } : {};
  const binding = state.question_files_by_qv[questionVersionId];
  if (!binding) {
    return {
      ...shared,
      question_version_id: questionVersionId,
      attachments: [],
      focus_attachment_ids: [],
    };
  }
  const attachments: Attachment[] = [];
  for (const id of binding.attachment_ids) {
    const dto = buildAttachmentDto(state, id);
    if (dto) attachments.push(dto);
  }
  return {
    ...shared,
    question_version_id: questionVersionId,
    attachments,
    focus_attachment_ids: [...binding.focus_attachment_ids],
  };
}

export function isVersionOnBranchCurrentPath(branch: MockBranchRecord, versionId: string): boolean {
  return branch.turns.some(
    (t) => t.active_answer_version_id === versionId || t.question_version_id === versionId,
  );
}

interface TurnOriginRef {
  answer?: string | null;
  branchId: string;
  questionMessageId: string;
  questionVersionId: string;
  isTargetTurn: boolean;
}

/**
 * 收集分支从根祖先递归至指定截止轮次的有序问题链（按祖先到当前、从早到晚排序）。
 * 严格遵循数据库设计 §5.2：
 * - 若指定 cutoffQuestionVersionId，则包含该轮并截断其后轮次；
 * - 若为 null，表示截至当前分支最后一个有效轮次（空分支则继承父分支截至分叉来源轮）。
 */
export function collectQuestionChainUpTo(
  state: MockDbState,
  branchId: string,
  cutoffQuestionVersionId: string | null,
  includeHistoricalChainForVersionId: string | null,
  visited = new Set<string>(),
): TurnOriginRef[] {
  if (visited.has(branchId)) return [];
  visited.add(branchId);

  const branch = state.branches[branchId];
  if (!branch) return [];

  // 1. 先递归获取祖先链（截至本分支的来源锚点所在父轮，含来源轮）
  let ancestorChain: TurnOriginRef[] = [];
  if (branch.parent_branch_id && branch.source_anchor_id) {
    const anchor = state.anchors[branch.source_anchor_id];
    const parent = state.branches[branch.parent_branch_id];
    if (anchor && parent) {
      const parentSourceTurn = findTurnByAnswerVersion(state, parent, anchor.message_version_id);
      if (parentSourceTurn) {
        ancestorChain = collectQuestionChainUpTo(
          state,
          parent.id,
          parentSourceTurn.question_version_id,
          parentSourceTurn.isHistorical ? anchor.message_version_id : null,
          visited,
        );
      }
    }
  }

  // 2. 再拼接当前分支内截至 cutoff 的问题链
  const localTurns: TurnOriginRef[] = [];

  if (includeHistoricalChainForVersionId) {
    // 定位历史版本在当前分支的位置（可能是当前某轮的旧回答版本，或是某旧回答版本的 subsequent_turns 之一）
    const directTurnIdx = branch.turns.findIndex((t) =>
      t.answer_version_ids.includes(includeHistoricalChainForVersionId),
    );
    if (directTurnIdx >= 0) {
      for (let i = 0; i <= directTurnIdx; i += 1) {
        const t = branch.turns[i];
        localTurns.push({
          answer: i === directTurnIdx ? includeHistoricalChainForVersionId : t.active_answer_version_id,
          branchId: branch.id,
          questionMessageId: t.question_message_id,
          questionVersionId: t.question_version_id,
          isTargetTurn: false,
        });
      }
    } else {
      // 查找 historical_subsequent 中挂载该版本的父旧版本
      for (const [oldVerId, subTurns] of Object.entries(state.historical_subsequent)) {
        const subIdx = subTurns.findIndex(
          (st) =>
            st.answer_version?.id === includeHistoricalChainForVersionId ||
            st.question_files?.question_version_id === includeHistoricalChainForVersionId,
        );
        if (subIdx >= 0) {
          const baseIdx = branch.turns.findIndex((t) => t.answer_version_ids.includes(oldVerId));
          if (baseIdx >= 0) {
            for (let i = 0; i <= baseIdx; i += 1) {
              const t = branch.turns[i];
              localTurns.push({
                answer: i === baseIdx ? oldVerId : t.active_answer_version_id,
                branchId: branch.id,
                questionMessageId: t.question_message_id,
                questionVersionId: t.question_version_id,
                isTargetTurn: false,
              });
            }
          }
          for (let j = 0; j <= subIdx; j += 1) {
            const st = subTurns[j];
            const qvId = st.question_files?.question_version_id ?? `qv-hist-${st.question_message_id}`;
            localTurns.push({
              answer: st.answer_version?.id,
              branchId: branch.id,
              questionMessageId: st.question_message_id,
              questionVersionId: qvId,
              isTargetTurn: false,
            });
          }
          break;
        }
      }
    }
  } else {
    for (const t of branch.turns) {
      localTurns.push({
        answer: t.active_answer_version_id,
        branchId: branch.id,
        questionMessageId: t.question_message_id,
        questionVersionId: t.question_version_id,
        isTargetTurn: false,
      });
      if (cutoffQuestionVersionId && t.question_version_id === cutoffQuestionVersionId) {
        break;
      }
    }
  }

  return [...ancestorChain, ...localTurns];
}

function findTurnByAnswerVersion(
  state: MockDbState,
  branch: MockBranchRecord,
  versionId: string,
): { question_version_id: string; question_message_id: string; isHistorical: boolean } | null {
  const direct = branch.turns.find(
    (t) => t.answer_version_ids.includes(versionId) || t.question_version_id === versionId,
  );
  if (direct) {
    return {
      question_version_id: direct.question_version_id,
      question_message_id: direct.question_message_id,
      isHistorical:
        direct.question_version_id !== versionId && direct.active_answer_version_id !== versionId,
    };
  }
  for (const subTurns of Object.values(state.historical_subsequent)) {
    const found = subTurns.find(
      (st) =>
        st.answer_version?.id === versionId ||
        st.question_files?.question_version_id === versionId,
    );
    if (found) {
      return {
        question_version_id: found.question_files?.question_version_id ?? `qv-hist-${found.question_message_id}`,
        question_message_id: found.question_message_id,
        isHistorical: true,
      };
    }
  }
  return null;
}

export function resolveCurrentSuccessTipTurn(
  state: MockDbState,
  branch: MockBranchRecord,
): MockTurnRecord | null {
  for (let i = branch.turns.length - 1; i >= 0; i -= 1) {
    const turn = branch.turns[i];
    if (!turn.active_answer_version_id) continue;
    const ver = state.versions[turn.active_answer_version_id];
    if (ver && ver.status === 'completed') {
      return turn;
    }
  }
  return null;
}

export function computeAuthorizedMaterials(
  state: MockDbState,
  branchId: string,
  query?: AttachmentContextQuery,
): BranchAttachmentsResponse {
  const branch = state.branches[branchId];
  if (!branch) {
    throw new ApiError(404, { code: 'NOT_FOUND', message: '目标分支不存在。', retryable: false });
  }

  if (query && 'run_id' in query && query.run_id) {
    const run = state.runs[query.run_id];
    if (!run || run.branch_id !== branchId)
      throw new ApiError(404, { code: 'NOT_FOUND', message: '找不到这次回答', retryable: false });
    query = { version_id: run.answer_version_id };
  }
  // 校验互斥查询参数
  const paramKeys = [
    query && 'version_id' in query && query.version_id ? 'version_id' : null,
    query && 'fork_version_id' in query && query.fork_version_id ? 'fork_version_id' : null,
    query && 'draft_id' in query && query.draft_id ? 'draft_id' : null,
  ].filter(Boolean);
  if (paramKeys.length > 1) {
    throw new ApiError(422, {
      code: 'INVALID_ATTACHMENT_INPUT',
      message: 'version_id、fork_version_id 与 draft_id 参数互斥。',
      retryable: false,
    });
  }

  let tipVersionId: string | null = null;
  let chain: TurnOriginRef[] = [];
  let markTargetAsNew = false;

  if (query && 'version_id' in query && query.version_id) {
    const vId = query.version_id;
    const previous = branch.turns.find((t) =>
      Object.values(t.previous_questions ?? {}).some(q => q.question_version_id === vId));
    const found = findTurnByAnswerVersion(state, branch, previous?.question_version_id ?? vId);
    if (!found) {
      throw new ApiError(404, {
        code: 'NOT_FOUND',
        message: '指定版本不属于该分支。',
        retryable: false,
      });
    }
    tipVersionId = vId;
    chain = collectQuestionChainUpTo(
      state,
      branchId,
      found.question_version_id,
      found.isHistorical ? vId : null,
    );
    markTargetAsNew = true;
    if (chain.length > 0) {
      const last = chain[chain.length - 1];
      last.isTargetTurn = true;
      const revision = branch.turns.find(t => t.question_message_id === last.questionMessageId)
        ?.previous_questions?.[vId];
      if (previous || revision) last.questionVersionId = revision?.question_version_id ?? vId;
    }
  } else if (query && 'fork_version_id' in query && query.fork_version_id) {
    const fvId = query.fork_version_id;
    const ver = state.versions[fvId];
    if (!ver || ver.branch_id !== branchId) {
      throw new ApiError(404, {
        code: 'NOT_FOUND',
        message: '分叉来源回答版本不存在或不属于该父分支。',
        retryable: false,
      });
    }
    if (!isVersionOnBranchCurrentPath(branch, fvId) || ver.status !== 'completed') {
      throw new ApiError(409, {
        code: 'HISTORICAL_VERSION_READ_ONLY',
        message: '分叉来源回答不在当前有效路径上。',
        retryable: false,
      });
    }
    const found = findTurnByAnswerVersion(state, branch, fvId);
    tipVersionId = fvId;
    chain = found ? collectQuestionChainUpTo(state, branchId, found.question_version_id, null) : [];
  } else if (query && 'draft_id' in query && query.draft_id) {
    const draft = state.drafts[query.draft_id];
    if (!draft || draft.branch_id !== branchId) {
      throw new ApiError(404, {
        code: 'NOT_FOUND',
        message: '指定草稿不存在或不属于该分支。',
        retryable: false,
      });
    }
    if (draft.kind === 'child' && draft.anchor) {
      const fvId = draft.anchor.message_version_id;
      const found = findTurnByAnswerVersion(state, branch, fvId);
      tipVersionId = fvId;
      chain = found
        ? collectQuestionChainUpTo(
            state,
            branchId,
            found.question_version_id,
            found.isHistorical ? fvId : null,
          )
        : [];
    } else {
      const lastSuccess = resolveCurrentSuccessTipTurn(state, branch);
      tipVersionId = lastSuccess?.active_answer_version_id ?? null;
      chain = lastSuccess
        ? collectQuestionChainUpTo(state, branchId, lastSuccess.question_version_id, null)
        : collectQuestionChainUpTo(state, branchId, '__NONE__', null);
    }
  } else {
    // 无参数：当前成功末端的可继承集合（全为 inherited）
    const lastSuccess = resolveCurrentSuccessTipTurn(state, branch);
    tipVersionId = lastSuccess?.active_answer_version_id ?? null;
    chain = lastSuccess
      ? collectQuestionChainUpTo(state, branchId, lastSuccess.question_version_id, null)
      : collectQuestionChainUpTo(state, branchId, '__NONE__', null);
  }

  // 若分支无已成功轮次（如刚建完的子分支），collectQuestionChainUpTo 在 cutoff='__NONE__' 时会收集全部当前未成功轮次——需要排除未成功轮次！
  if (!query || (!('version_id' in query && query.version_id) && !('fork_version_id' in query && query.fork_version_id))) {
    const isChildDraft =
      Boolean(query && 'draft_id' in query && query.draft_id && state.drafts[query.draft_id]?.kind === 'child');
    if (!isChildDraft) {
      const lastSuccess = resolveCurrentSuccessTipTurn(state, branch);
      if (!lastSuccess) {
        // 只保留祖先链，不包含当前分支尚无成功回答的轮次
        chain = chain.filter((c) => c.branchId !== branchId);
      }
    }
  }

  const seen = new Set<string>();
  const items: MaterialRecord[] = [];
  for (const step of chain) {
    const answer = step.answer ? state.versions[step.answer] : null;
    if (answer?.status === 'completed' && tipVersionId !== step.questionVersionId) {
      for (const file of answer.answer_files ?? []) {
        items.push({
          ...file, origin: 'generated',
          source_branch_id: step.branchId,
          source_question_message_id: step.questionMessageId,
          source_question_version_id: step.questionVersionId,
        });
      }
    }
    if (answer && tipVersionId !== step.questionVersionId) {
      for (const note of answer.guidance ?? [])
        for (const file of note.question_files.attachments) {
          seen.add(file.attachment_id);
          items.push({
            ...file,
            origin: markTargetAsNew && step.isTargetTurn ? 'new' : 'inherited',
            source_guidance_item_id: note.item_id,
            source_answer_version_id: answer.id,
            source_branch_id: step.branchId,
            source_question_message_id: step.questionMessageId,
            source_question_version_id: step.questionVersionId,
          });
        }
    }
    const binding = state.question_files_by_qv[step.questionVersionId];
    if (!binding) continue;
    for (const attId of binding.attachment_ids) {
      if (seen.has(attId)) continue;
      const dto = buildAttachmentDto(state, attId);
      if (!dto) continue;
      seen.add(attId);
      items.push({
        ...dto,
        origin: markTargetAsNew && step.isTargetTurn ? 'new' : 'inherited',
        source_branch_id: step.branchId,
        source_question_message_id: step.questionMessageId,
        source_question_version_id: step.questionVersionId,
      });
    }
  }

  const available_count = items.filter((item) => item.availability === 'available').length;
  return {
    branch_id: branchId,
    tip_version_id: tipVersionId,
    items,
    available_count,
  };
}

export function reconcileDraftState(state: MockDbState, draft: DraftRecord): DraftRecord {
  const branch = state.branches[draft.branch_id];
  if (!branch) {
    draft.is_stale = true;
    return draft;
  }

  // 刷新各 ready upload 的最新 availability
  for (const up of draft.uploads) {
    if (up.state === 'ready' && up.attachment) {
      const latest = buildAttachmentDto(state, up.attachment.attachment_id);
      if (latest) up.attachment = latest;
    }
  }

  if (draft.kind === 'child') {
    const verId = draft.anchor?.message_version_id;
    const ver = verId ? state.versions[verId] : null;
    draft.is_stale =
      !ver ||
      ver.branch_id !== branch.id ||
      ver.status !== 'completed' ||
      !isVersionOnBranchCurrentPath(branch, ver.id);
    return draft;
  }

  draft.is_stale = false;
  // 普通草稿：核对 focus_attachment_ids 是否仍在「本草稿 ready ∪ 当前路径可继承」集合内
  const inherited = computeAuthorizedMaterials(state, branch.id, { draft_id: draft.draft_id });
  const allowedIds = new Set<string>(inherited.items.map((i) => i.attachment_id));
  for (const up of draft.uploads) {
    if (up.state === 'ready' && up.attachment) {
      allowedIds.add(up.attachment.attachment_id);
    }
  }
  const filtered = draft.focus_attachment_ids.filter((id) => allowedIds.has(id));
  if (filtered.length !== draft.focus_attachment_ids.length) {
    draft.focus_attachment_ids = filtered;
    draft.draft_revision += 1;
    draft.updated_at = new Date().toISOString();
  }
  return draft;
}

export function findDraftByScope(
  state: MockDbState,
  branchId: string,
  kind: 'question' | 'child',
  anchor: DraftRecord['anchor'],
): DraftRecord | null {
  if (kind === 'question') {
    return (
      Object.values(state.drafts).find((d) => d.branch_id === branchId && d.kind === 'question') ??
      null
    );
  }
  if (!anchor) return null;
  const targetKey = buildChildDraftScopeKey(branchId, anchor);
  return (
    Object.values(state.drafts).find(
      (d) =>
        d.branch_id === branchId &&
        d.kind === 'child' &&
        d.anchor !== null &&
        buildChildDraftScopeKey(branchId, d.anchor) === targetKey,
    ) ?? null
  );
}

export function cleanupOrphanAttachmentsAndBlobs(state: MockDbState): void {
  const referencedAttachments = new Set<string>();

  // 1. 仍在草稿中引用的附件
  for (const draft of Object.values(state.drafts)) {
    for (const up of draft.uploads) {
      if (up.attachment) referencedAttachments.add(up.attachment.attachment_id);
    }
    for (const fid of draft.focus_attachment_ids) {
      referencedAttachments.add(fid);
    }
  }

  // 2. 仍在有效分支或历史版本中绑定的问题附件
  const aliveQuestionVersionIds = new Set<string>();
  for (const branch of Object.values(state.branches)) {
    for (const turn of branch.turns) {
      aliveQuestionVersionIds.add(turn.question_version_id);
      for (const avId of turn.answer_version_ids) {
        const previous = turn.previous_questions?.[avId];
        if (previous) aliveQuestionVersionIds.add(previous.question_version_id);
        const subs = state.historical_subsequent[avId] ?? [];
        for (const st of subs) {
          if (st.question_files?.question_version_id) {
            aliveQuestionVersionIds.add(st.question_files.question_version_id);
          }
        }
      }
    }
  }

  for (const qvId of Object.keys(state.question_files_by_qv)) {
    if (!aliveQuestionVersionIds.has(qvId)) {
      delete state.question_files_by_qv[qvId];
      continue;
    }
    const qf = state.question_files_by_qv[qvId];
    for (const id of qf.attachment_ids) referencedAttachments.add(id);
    for (const id of qf.focus_attachment_ids) referencedAttachments.add(id);
  }

  for (const attId of Object.keys(state.attachments)) {
    if (!referencedAttachments.has(attId)) {
      delete state.attachments[attId];
    }
  }

  const referencedBlobs = new Set<string>();
  for (const att of Object.values(state.attachments)) {
    referencedBlobs.add(att.blob_id);
  }
  for (const blobId of Object.keys(state.blobs)) {
    if (!referencedBlobs.has(blobId)) {
      delete state.blobs[blobId];
    }
  }
}

export function countBackupAttachments(state: Omit<MockDbState, 'backups'>): {
  attachment_count: number;
  missing_count: number;
} {
  const blobIds = new Set<string>();
  for (const att of Object.values(state.attachments)) {
    blobIds.add(att.blob_id);
  }
  let missing = 0;
  for (const bid of blobIds) {
    if (!state.blobs[bid] || state.blobs[bid].availability === 'missing') {
      missing += 1;
    }
  }
  return {
    attachment_count: blobIds.size,
    missing_count: missing,
  };
}

export function normalizeMockExtension(name: string): string {
  return extractFileExtension(name);
}
