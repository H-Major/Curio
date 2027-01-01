import { sameSpans, type PathSpan } from '@/lib/pathSpans';
import { getActivePinia } from 'pinia';
import { ref, type Ref } from 'vue';
import { getApiClient } from '@/api/transport';
import { ApiError } from '@/api/errors';
import { interruptedRead, recoverRead } from '@/lib/readRecovery';
import {
  createEmptyQuestionDraftSlot,
  hasQuestionContent,
  mergeServerDraftIntoSlot,
  type DraftMergeMode,
  type DraftTarget,
  type QuestionDraftSlot,
} from '@/lib/attachmentHelpers';
import type { DraftRecord, PatchDraftRequest } from '@/types/api';

interface DraftRead {
  status: 'ready' | 'stale' | 'failed';
  questionDraft: DraftRecord | null;
  childDrafts: DraftRecord[];
  prunedFocusCount: number;
}
type DraftState = { status: 'loading' | 'ready' | 'failed'; started: number };

function matches(remote: DraftRecord, question: string, focus: string[], target?: DraftTarget, spans?: PathSpan[]) {
  return (
    remote.question === question && sameSpans(remote.path_spans, spans) &&
    (remote.harness_id ?? undefined) === target?.harnessId &&
    (!target || (remote.model === target.model && remote.effort === target.effort)) &&
    JSON.stringify(remote.focus_attachment_ids) === JSON.stringify(focus)
  );
}
function targetForSave(slot: QuestionDraftSlot) {
  return slot.target;
}
function dirty(slot: QuestionDraftSlot) {
  return slot.hasUnsyncedText || slot.hasUnsyncedFocus;
}

// One mutable slot per *instance* of a draft. A consumed draft and its successor
// may share a branch but must never share a pending save, read or error.
export function useQuestionDraftSync(
  slots: Ref<Record<string, QuestionDraftSlot>>,
  text: Ref<Record<string, string>>,
  slotFor: (id: string) => QuestionDraftSlot,
  refreshChildren: (id: string, drafts: DraftRecord[]) => void,
  frozen: (id: string) => boolean,
) {
  const pinia=getActivePinia();
  const draftReads = ref<Record<string, DraftState>>({});
  const reads = new Map<string, Promise<DraftRead>>();
  const creates = new Map<string, Promise<DraftRecord | null>>();
  const writes = new Map<string, Promise<void>>();
  const timers = new Map<string, ReturnType<typeof setTimeout>>();
  const current = (slot: QuestionDraftSlot) => slots.value[slot.branchId] === slot;

  function reset(id: string) {
    clearTimeout(timers.get(id));
    timers.delete(id);
    reads.delete(id);
    creates.delete(id);
    writes.delete(id);
    delete draftReads.value[id];
  }
  function resetAll() {
    for (const timer of timers.values()) clearTimeout(timer);
    timers.clear();
    reads.clear();
    creates.clear();
    writes.clear();
    draftReads.value = {};
  }

  function conflict(slot: QuestionDraftSlot, remote: DraftRecord | null) {
    slot.conflict = remote;
    slot.syncError = remote
      ? '草稿已在其他页面更新，本页输入已保留。'
      : '原有草稿已被发送或删除，本页输入已保留。';
    clearTimeout(timers.get(slot.branchId));
  }
  function merge(slot: QuestionDraftSlot, remote: DraftRecord, mode: DraftMergeMode = 'refresh') {
    if (!current(slot)) return;
    Object.assign(slot, mergeServerDraftIntoSlot(slot, remote, mode));
    text.value[slot.branchId] = slot.question;
  }
  function acknowledge(slot: QuestionDraftSlot, remote: DraftRecord, edit: number) {
    const newer = slot.edit !== edit;
    merge(slot, remote, newer ? 'refresh' : 'acknowledge');
    if (!newer) slot.dirtySince = undefined;
    slot.syncError = null;
  }
  function reconcile(slot: QuestionDraftSlot, remote: DraftRecord | null) {
    if (!current(slot)) return;
    if (slot.conflict !== undefined) return conflict(slot, remote);
    if (remote && slot.draftId === remote.draft_id && remote.draft_revision < slot.draftRevision)
      return;
    if (dirty(slot)) {
      if (!remote) {
        if (slot.draftId) conflict(slot, null);
        return;
      }
      if (
        (slot.draftId && remote.draft_id !== slot.draftId) ||
        !matches(remote, slot.savedQuestion, slot.savedFocus, slot.savedTarget, slot.savedSpans) ||
        (!slot.draftId && remote.uploads.length)
      ) {
        if (
          slot.draftId === remote.draft_id &&
          matches(remote, slot.question, slot.focusAttachmentIds, targetForSave(slot), slot.path_spans)
        ) {
          merge(slot, remote, 'acknowledge');
          slot.dirtySince = undefined;
          slot.syncError = null;
        } else conflict(slot, remote);
        return;
      }
    }
    if (remote) merge(slot, remote);
    else if (slot.draftId) {
      if (slot.uploads.some((f) => f.hasLocalFile && f.state !== 'ready'))
        return conflict(slot, null);
      slots.value[slot.branchId] = createEmptyQuestionDraftSlot(slot.branchId);
      text.value[slot.branchId] = '';
    }
  }
  function resolveConflict(id: string, keepLocal: boolean) {
    const slot = slotFor(id);
    const remote = slot.conflict;
    if (remote === undefined || frozen(id)) return;
    const local = slot.question;
    const spans = slot.path_spans;
    const target = slot.target;
    slot.conflict = undefined;
    slot.syncError = null;
    if (remote) merge(slot, remote, 'replace');
    else {
      slots.value[id] = createEmptyQuestionDraftSlot(id);
      text.value[id] = '';
    }
    const next = slotFor(id);
    next.dirtySince = undefined;
    if (keepLocal && (local !== next.question || !sameSpans(spans, next.path_spans) || target !== next.target)) {
      next.target = target;
      next.path_spans = spans;
      next.question = text.value[id] = local;
      next.hasUnsyncedText = true;
      scheduleQuestionDraftPatch(id, true);
    }
  }

  function loadBranchDrafts(
    id: string,
    fresh = false,
    prepared?: Promise<DraftRecord[]>,
    emptyAtSnapshot = false,
  ): Promise<DraftRead> {
    const pending = reads.get(id);
    if (!fresh && pending) return pending;
    const slot = slotFor(id);
    const revision = slot.draftRevision;
    if (
      emptyAtSnapshot &&
      !prepared &&
      draftReads.value[id]?.status === 'ready' &&
      !reads.has(id) &&
      !slot.draftId &&
      !dirty(slot) &&
      !creates.has(id) &&
      !writes.has(id) &&
      !frozen(id)
    ) {
      prepared = Promise.resolve([]);
    }
    const started = performance.now();
    if (draftReads.value[id]?.status !== 'ready')
      draftReads.value[id] = { status: 'loading', started };
    const empty: DraftRead = {
      status: 'stale',
      questionDraft: null,
      childDrafts: [],
      prunedFocusCount: 0,
    };
    const valid = () => current(slot) && reads.get(id) === request;
    const request: Promise<DraftRead> = recoverRead(() => {
      const initial = prepared;
      prepared = undefined;
      return initial ?? getApiClient(pinia).listBranchDrafts(id);
    }, valid)
      .then((drafts) => {
        if (!valid()) return empty;
        if (drafts.some((draft) => draft.branch_id !== id)) throw new Error('草稿归属异常');
        const remote = drafts.find((d) => d.kind === 'question') ?? null;
        const children = drafts.filter((d) => d.kind === 'child');
        refreshChildren(id, children);
        draftReads.value[id] = { status: 'ready', started };
        const previous = slot.focusAttachmentIds.length;
        // A response can describe our own in-flight PATCH. Only its acknowledgement
        // can advance the editable baseline, and a pending submission owns its draft.
        if (!frozen(id) && revision === slot.draftRevision && !writes.has(id) && !creates.has(id)) {
          reconcile(slot, remote);
        }
        return {
          status: 'ready' as const,
          questionDraft: remote,
          childDrafts: children,
          prunedFocusCount: Math.max(0, previous - slot.focusAttachmentIds.length),
        };
      })
      .catch(() => {
        if (!valid()) return empty;
        draftReads.value[id] = { status: 'failed', started };
        return { ...empty, status: 'failed' as const };
      })
      .finally(() => {
        if (reads.get(id) === request) reads.delete(id);
      });
    reads.set(id, request);
    return request;
  }

  async function ensureQuestionServerDraft(id: string): Promise<DraftRecord | null> {
    const slot = slotFor(id);
    if (slot.draftId) {
      return {
        draft_id: slot.draftId,
        branch_id: id,
        kind: 'question',
        anchor: null,
        question: slot.question,
        path_spans: slot.path_spans,
        title: '',
        model: null,
        effort: null,
        focus_attachment_ids: [...slot.focusAttachmentIds],
        uploads: [],
        draft_revision: slot.draftRevision,
        updated_at: slot.updatedAt ?? new Date().toISOString(),
        preparing_request_id: slot.preparingRequestId,
        is_stale: slot.isStale,
      };
    }
    const existing = creates.get(id);
    if (existing) return existing;
    const create = () => getApiClient(pinia).createBranchDraft(id, { kind: 'question', anchor: null });
    const request = create()
      .catch(async (err) => {
        if (!current(slot) || !interruptedRead(err)) throw err;
        // The server may have created the draft before its receipt was lost.
        const drafts = await recoverRead(
          () => getApiClient(pinia).listBranchDrafts(id),
          () => current(slot),
        );
        if (!current(slot)) throw err;
        const remote = drafts.find((d) => d.kind === 'question' && d.branch_id === id);
        return remote ?? create();
      })
      .then((created) => {
        if (!current(slot)) return null;
        // create_or_get_draft may have returned someone else's existing text/files.
        reconcile(slot, created);
        if (slot.conflict !== undefined) throw new Error(slot.syncError!);
        return created;
      })
      .catch((err) => {
        if (current(slot)) slot.syncError = err instanceof Error ? err.message : '创建草稿失败';
        throw err;
      })
      .finally(() => {
        if (creates.get(id) === request) creates.delete(id);
      });
    creates.set(id, request);
    return request;
  }

  function scheduleQuestionDraftPatch(id: string, immediate = false) {
    clearTimeout(timers.get(id));
    const slot = slotFor(id);
    slot.edit++;
    if (slot.conflict !== undefined || frozen(id)) return;
    if (!slot.draftId && !creates.has(id) && !slot.target && !hasQuestionContent(slot)) {
      slot.hasUnsyncedText = false;
      slot.hasUnsyncedFocus = false;
      slot.dirtySince = undefined;
      return;
    }
    slot.dirtySince ??= performance.now();
    if (immediate) void flushQuestionDraftSync(id);
    else
      timers.set(
        id,
        setTimeout(() => void flushQuestionDraftSync(id), 320),
      );
  }

  async function save(slot: QuestionDraftSlot) {
    const id = slot.branchId;
    if (!current(slot) || !dirty(slot) || slot.conflict !== undefined) return;
    try {
      while (current(slot) && draftReads.value[id]?.status === 'loading' && reads.has(id)) {
        await reads.get(id);
      }
      if (!current(slot) || slot.conflict !== undefined) return;
      if (draftReads.value[id]?.status === 'failed') throw new Error('请先刷新草稿状态');
      await ensureQuestionServerDraft(id);
      if (!current(slot) || !slot.draftId || slot.conflict !== undefined) return;
      for (let attempt = 0; attempt < 2; attempt++) {
        const target = targetForSave(slot);
        const patch = {
          ...(target || slot.savedTarget
            ? {
                harness_id: target?.harnessId ?? null,
                model: target?.model ?? null,
                effort: target?.effort ?? null,
              }
            : {}),
          question: slot.question,
          path_spans: slot.path_spans?.length ? slot.path_spans : undefined,
          focus_attachment_ids: [...slot.focusAttachmentIds],
        } satisfies PatchDraftRequest;
        const edit = slot.edit;
        try {
          let updated = await getApiClient(pinia).patchDraft(slot.draftId, patch, slot.draftRevision);
          if (!current(slot)) return;
          // An upload can advance the revision while this PATCH is in flight.
          // Keep the dirty indicator until the newer version confirms this edit.
          if (updated.draft_revision < slot.draftRevision) {
            updated = await getApiClient(pinia).getDraft(slot.draftId);
            if (!current(slot)) return;
            if (updated.draft_revision < slot.draftRevision)
              throw new Error('草稿刚有更新，请刷新后再试');
            if (!matches(updated, patch.question, patch.focus_attachment_ids, target, patch.path_spans))
              return conflict(slot, updated);
          }
          acknowledge(slot, updated, edit);
          return;
        } catch (err) {
          if (!current(slot)) return;
          const interrupted = interruptedRead(err);
          const code = err instanceof ApiError ? err.code : undefined;
          if (
            !interrupted &&
            (!code ||
              ![
                'DRAFT_CONFLICT',
                'DRAFT_LOCKED',
                'UPLOAD_CONFLICT',
                'ATTACHMENT_NOT_READY',
              ].includes(code))
          )
            throw err;
          const draftId: string = slot.draftId;
          const fresh = await recoverRead(
            () => getApiClient(pinia).getDraft(draftId),
            () => current(slot),
          );
          if (!current(slot)) return;
          if (
            interrupted &&
            fresh.draft_id === slot.draftId &&
            fresh.draft_revision >= slot.draftRevision &&
            matches(fresh, patch.question, patch.focus_attachment_ids, target, patch.path_spans)
          ) {
            acknowledge(slot, fresh, edit);
            return;
          }
          reconcile(slot, fresh);
          // Upload-only revision changes are safe. Never silently retry a text conflict.
          if (!dirty(slot) || slot.conflict !== undefined) return;
          if (attempt || (!interrupted && code !== 'DRAFT_CONFLICT')) throw err;
        }
      }
    } catch (err) {
      if (!current(slot)) return;
      if (slot.draftId && err instanceof ApiError && err.status === 404)
        return conflict(slot, null);
      slot.syncError = err instanceof Error ? err.message : '保存草稿失败';
    }
  }

  function flushQuestionDraftSync(id: string) {
    clearTimeout(timers.get(id));
    timers.delete(id);
    const slot = slots.value[id];
    if (!slot) return Promise.resolve();
    const prior = writes.get(id);
    if (!prior && !dirty(slot)) return Promise.resolve();
    const work = (prior ?? Promise.resolve())
      .then(() => save(slot))
      .finally(() => {
        if (writes.get(id) === work) writes.delete(id);
      });
    writes.set(id, work);
    return work;
  }

  return {
    loadBranchDrafts,
    ensureQuestionServerDraft,
    scheduleQuestionDraftPatch,
    flushQuestionDraftSync,
    draftReads,
    resolveConflict,
    reconcile,
    merge,
    reset,
    resetAll,
  };
}
