import { submission, type PathSpan } from '@/lib/pathSpans';
import { getActivePinia } from 'pinia';
import { readPreparation } from './useHarnessSwitch';
import { useCommandRecovery } from '@/lib/commandRecovery';
import { recoverRead } from '@/lib/readRecovery';
import { computed, reactive, ref } from 'vue';
import { ApiError } from '@/api/errors';
import { createIdempotencyKey } from '@/api/idempotency';
import { getApiClient } from '@/api/transport';
import { buildChildDraftScopeKey } from '@/engine/attachmentRules';
import { mapServerUploadToClient, type ClientUploadItem } from '@/lib/attachmentHelpers';
import { pushToast } from '@/lib/toast';
import { generateUuid } from '@/lib/utils';
import type {
  AnchorInput,
  ApiErrorPayload,
  AttachmentContextQuery,
  ChildDraftSummary,
  Compression,
  CreateChildBranchRequest,
  CreateChildBranchAccepted,
  DraftRecord,
  ResponseVerbosity,
} from '@/types/api';
import { useRunStore } from '@/stores/run';
import { useSettingsStore } from '@/stores/settings';
import { shareReads } from '@/lib/inflight';
import { useProjectStore } from '@/stores/project';
import { useTreeStore } from '@/stores/tree';

type Combo = { harnessId: string; model: string | null; effort: string | null };
type Created = { treeId: string; branchId: string; runId: string | null };

export interface ChildSession extends Combo {
  key: string;
  references?: import('@/types/api').SessionCandidate[];
  parentBranchId: string;
  anchor: AnchorInput;
  draftId: string | null;
  draftRevision: number;
  question: string;
  path_spans?: PathSpan[];
  responseVerbosity: ResponseVerbosity;
  focusAttachmentIds: string[];
  uploads: ClientUploadItem[];
  isStale: boolean;
  hasUnsyncedText: boolean;
  syncError: string | null;
  conflict: boolean;
  idempotencyKey: string;
  requestId: string | null;
  status: 'idle' | 'preparing' | 'failed' | 'discarding';
  compression?: Compression | null;
  stageMessage: string;
  error: ApiErrorPayload | null;
}

export function hasChildContent(s: ChildSession) {
  return Boolean(s.question.trim() || s.uploads.length || s.focusAttachmentIds.length);
}

function savedContent(d: DraftRecord) {
  return Boolean(
    d.question.trim() ||
    d.uploads.length ||
    d.focus_attachment_ids.length ||
    d.preparing_request_id,
  );
}

function fields(s: ChildSession) {
  return {
    question: s.question,
    path_spans: s.path_spans,
    harness_id: s.harnessId,
    model: s.model,
    effort: s.effort,
    focus_attachment_ids: [...s.focusAttachmentIds],
  };
}

function fingerprint(d: DraftRecord) {
  return JSON.stringify([d.question, d.path_spans ?? [], d.harness_id, d.model, d.effort, d.focus_attachment_ids]);
}

function editable(s: ChildSession) {
  return !s.isStale && s.status !== 'preparing' && s.status !== 'discarding' && !s.requestId;
}

export function useChildDrafts(deps: {
  combo: (id: string) => Combo;
  loadMaterials: (id: string, query: AttachmentContextQuery) => Promise<unknown>;
  refresh: (id: string) => Promise<void>;
  release: (id: string) => void;
  onActivate: () => void;
}) {
  const pinia=getActivePinia();
  const {pendingCommand, readForCommand, recoverSubmission, recoverStop, trackCommand} = useCommandRecovery(pinia);
  // A session's identity is stable across navigation, async saves and draft ID allocation.
  const sessions = reactive(new Map<string, ChildSession>());
  const childSession = ref<ChildSession | null>(null);
  const childCreated = ref<(Created & { requestId: string }) | null>(null);
  const index = ref<Record<string, ChildDraftSummary[]>>({});
  const generations = new Map<string, number>();
  let generation = 0;
  let lifetime = 0;
  const timers = new Map<ChildSession, ReturnType<typeof setTimeout>>();
  const queues = new Map<ChildSession, Promise<void>>();
  const saved = new WeakMap<ChildSession, DraftRecord>();
  const uploadChecks = new Map<ChildSession, ReturnType<typeof setTimeout>>();
  const polling = new WeakMap<ChildSession, Promise<Created | null>>();
  const staged = new Map<string, { parentId: string; anchor: AnchorInput }>();

  function live(s: ChildSession) {
    return sessions.get(s.key) === s;
  }

  const sharedIndex = shareReads<boolean>();
  function loadChildIndex(treeId: string) {
    const trees = useTreeStore(pinia);
    const directory = useProjectStore(pinia);
    const pid = trees.summaries[treeId]?.project_id;
    const library = directory.libraryId;
    const epoch = directory.rowEpoch[pid] ?? 0;
    return sharedIndex(treeId, directory.readKey() + '/' + epoch, async () => {
      const seq = ++generation;
      generations.set(treeId, seq);
      const current = () => generations.get(treeId) === seq && directory.libraryId === library &&
        trees.summaries[treeId]?.project_id === pid && directory.order[pid]?.includes(treeId) &&
        (directory.rowEpoch[pid] ?? 0) === epoch;
      const rows = await recoverRead(
        () => getApiClient(pinia).listChildDrafts(treeId),
        () => !!current() && trees.isExpanded(trees.summaries[treeId].root_branch_id),
      ).catch(() => null);
      if (!current()) return true;
      if (!rows) return false;
      index.value[treeId] = rows;
      const root = trees.summaries[treeId].root_branch_id;
      directory.noteDraftRoot(treeId, rows.some(row => row.branch_id === root));
      return true;
    });
  }

  const localChildRows = computed(() => [...sessions.values()]
    .filter((s) => s === childSession.value || hasChildContent(s) || s.syncError)
    .map((s) => ({
      parentId: s.parentBranchId,
      pending: !s.draftId || s.hasUnsyncedText,
      id: s.draftId ?? s.key,
      key: s.key,
      active: s === childSession.value,
      hasContent: hasChildContent(s),
      error: !!s.syncError,
      hint: s.question.trim().slice(0, 24) || s.uploads[0]?.name,
    })));

  function childRows(parentId: string, treeId: string) {
    const local = [...sessions.values()].filter((s) => s.parentBranchId === parentId);
    const rows = localChildRows.value.filter(s => s.parentId === parentId);
    for (const row of index.value[treeId] ?? []) {
      if (row.branch_id !== parentId || local.some((s) => s.draftId === row.draft_id)) continue;
      rows.push({
        parentId,
        pending: false,
        id: row.draft_id,
        key: row.draft_id,
        active: false,
        hasContent: true,
        error: false,
        hint: new Date(row.updated_at).toLocaleString(),
      });
    }
    return rows;
  }

  function scope(s: ChildSession) {
    return buildChildDraftScopeKey(s.parentBranchId, s.anchor);
  }

  function stageChild(parentId: string, anchor: AnchorInput) {
    const target = buildChildDraftScopeKey(parentId, anchor);
    const found = [...sessions.values()].find((s) => scope(s) === target);
    if (
      found &&
      (found === childSession.value ||
        !found.draftId ||
        found.hasUnsyncedText ||
        found.syncError) &&
      found.status !== 'discarding'
    )
      return found.draftId ?? found.key;
    staged.clear();
    const token = found && found.status !== 'discarding' ? found.key : 'new-' + generateUuid();
    staged.set(token, { parentId, anchor });
    return token;
  }

  function hydrate(s: ChildSession, d: DraftRecord) {
    saved.set(s, d);
    const request = d.preparing_request_id;
    Object.assign(s, {
      draftId: d.draft_id,
      draftRevision: d.draft_revision,
      question: d.question,
      path_spans: d.path_spans,
      harnessId: d.harness_id ?? s.harnessId,
      model: d.model ?? s.model,
      effort: d.model ? (d.effort ?? (!useSettingsStore(pinia).accountCapabilities && d.harness_id === 'opencode' ? 'default' : null)) : s.effort,
      focusAttachmentIds: [...d.focus_attachment_ids],
      uploads: d.uploads.map((u) =>
        mapServerUploadToClient(
          u,
          s.uploads.find((x) => x.uploadId === u.upload_id),
        ),
      ),
      isStale: d.is_stale,
      requestId: request,
      status: request ? 'preparing' : 'idle',
      stageMessage: request ? '正在查看分支创建进度…' : '',
      conflict: false,
      syncError: null,
      hasUnsyncedText: false,
    });
  }

  // Resolve without changing the visible page. The workspace checks the navigation sequence before activation.
  async function resolveChild(parentId: string, id: string): Promise<ChildSession | null> {
    const epoch = lifetime;
    let s = [...sessions.values()].find(
      (x) => x.parentBranchId === parentId && (x.key === id || x.draftId === id),
    );
    const pending = staged.get(id);
    if (pending && pending.parentId !== parentId) return null;
    if (pending) {
      const key = buildChildDraftScopeKey(parentId, pending.anchor);
      s ??= [...sessions.values()].find((x) => scope(x) === key);
    }
    if (s?.status === 'discarding') {
      await queues.get(s);
      if (epoch !== lifetime) return null;
      if (!live(s)) s = undefined;
    }
    if (
      s &&
      (s === childSession.value ||
        !s.draftId ||
        s.hasUnsyncedText ||
        s.syncError ||
        queues.has(s) ||
        s.status !== 'idle' ||
        s.uploads.some((u) => u.hasLocalFile && u.state !== 'ready'))
    )
      return s;
    let draft: DraftRecord | undefined;
    if (pending) {
      const key = buildChildDraftScopeKey(parentId, pending.anchor);
      draft = (await getApiClient(pinia).listBranchDrafts(parentId)).find(
        (d) =>
          d.kind === 'child' && d.anchor && buildChildDraftScopeKey(parentId, d.anchor) === key,
      );
      if (epoch !== lifetime) return null;
      if (draft && !savedContent(draft)) draft = undefined;
      if (s && s.draftId !== draft?.draft_id && !s.hasUnsyncedText) {
        release(s);
        s = undefined;
      }
    } else {
      const draftId = s?.draftId ?? id;
      if (draftId.startsWith('new-')) return null;
      try {
        draft = await getApiClient(pinia).getDraft(draftId);
      } catch (e) {
        if (!(e instanceof ApiError && e.status === 404)) throw e;
      }
      if (epoch !== lifetime) return null;
      if (
        !draft ||
        draft.draft_id !== draftId ||
        draft.kind !== 'child' ||
        draft.branch_id !== parentId ||
        !draft.anchor ||
        !savedContent(draft)
      ) {
        if (s && !s.hasUnsyncedText) release(s);
        return null;
      }
    }
    const anchor = draft?.anchor ?? pending?.anchor;
    if (!anchor) return null;
    const original = deps.combo(parentId);
    s ??= reactive<ChildSession>({
      ...original,
      key: id,
      parentBranchId: parentId,
      anchor,
      draftId: null,
      draftRevision: 0,
      question: '',
      responseVerbosity: useSettingsStore(pinia).globalSettings.response_verbosity,
      focusAttachmentIds: [],
      uploads: [],
      isStale: false,
      hasUnsyncedText: false,
      syncError: null,
      conflict: false,
      idempotencyKey: createIdempotencyKey('child'),
      requestId: null,
      status: 'idle',
      stageMessage: '',
      error: null,
    });
    if (draft && !s.hasUnsyncedText) hydrate(s, draft);
    return s;
  }

  function activateChild(next: ChildSession | null) {
    const prev = childSession.value;
    if (prev === next) return;
    childSession.value = next;
    if (prev) {
      clearTimeout(uploadChecks.get(prev));
      uploadChecks.delete(prev);
    }
    if (prev && editable(prev)) {
      if (hasChildContent(prev)) void flushChildDraftSync(prev);
      else if (!prev.draftId && !queues.has(prev)) release(prev);
      else void discardChild(prev);
    }
    if (!next) return;
    staged.delete(next.key);
    sessions.set(next.key, next);
    deps.onActivate();
    void deps.loadMaterials(next.parentBranchId, childMaterialsQuery.value);
    const ticket = next.draftId && pendingCommand(next.parentBranchId, next.draftId);
    if (next.requestId) {
      void poll(next, ticket ? ticket.key : undefined);
    } else if (next.status !== 'preparing') {
      if (ticket) {
        next.idempotencyKey = ticket.key;
        void submitChild(true);
      } else trackRemoteUploads(next);
    }
  }

  // An upload can finish in the original tab or be marked interrupted after reload.
  function trackRemoteUploads(s: ChildSession) {
    const pending = s.uploads.filter(
      (u) => !u.hasLocalFile && (u.state === 'reserved' || u.state === 'uploading'),
    );
    if (!s.draftId || !pending.length || childSession.value !== s) return;
    uploadChecks.set(
      s,
      setTimeout(async () => {
        uploadChecks.delete(s);
        try {
          const d = await getApiClient(pinia).getDraft(s.draftId!);
          if (childSession.value !== s) return;
          for (const item of pending) {
            const remote = d.uploads.find((u) => item.uploadId === u.upload_id);
            if (remote) Object.assign(item, mapServerUploadToClient(remote, item));
            else item.state = 'failed';
          }
        } catch {
          // Transient disconnects must not turn an in-flight upload into a second submission.
        }
        trackRemoteUploads(s);
      }, 2500),
    );
  }

  const childMaterialsQuery = computed<AttachmentContextQuery>(() => {
    const s = childSession.value;
    return !s
      ? {}
      : s.draftId
        ? { draft_id: s.draftId }
        : { fork_version_id: s.anchor.message_version_id };
  });

  function release(s: ChildSession) {
    clearTimeout(timers.get(s));
    timers.delete(s);
    clearTimeout(uploadChecks.get(s));
    uploadChecks.delete(s);
    sessions.delete(s.key);
    for (const up of s.uploads) deps.release(up.uploadId);
    if (childSession.value === s) childSession.value = null;
    if (s.draftId) {
      const treeId = useTreeStore(pinia).getBranchById(s.parentBranchId)?.tree_id;
      if (treeId) generations.set(treeId, ++generation);
      for (const [tree, rows] of Object.entries(index.value)) {
        index.value[tree] = rows.filter((d) => d.draft_id !== s.draftId);
      }
      if (treeId && useTreeStore(pinia).summaries[treeId]?.root_branch_id === s.parentBranchId)
        useProjectStore(pinia).noteDraftRoot(treeId, childRows(s.parentBranchId, treeId).length > 0);
    }
  }

  function removeParents(ids?: Set<string>) {
    for (const s of sessions.values()) if (!ids || ids.has(s.parentBranchId)) release(s);
    for (const [tree, rows] of Object.entries(index.value)) {
      index.value[tree] = ids ? rows.filter((d) => !ids.has(d.branch_id)) : [];
    }
    staged.clear();
    if (!ids) {
      lifetime++;
      generations.clear();
      queues.clear();
      index.value = {};
    }
  }

  // Never adopt another tab's revision just to make a write or DELETE succeed.
  function conflict(s: ChildSession): never {
    s.conflict = true;
    throw new Error('这份草稿已在其他页面更新。本页内容已保留，请先复制需要的文字，再载入最新草稿。');
  }

  function report(s: ChildSession, e: unknown) {
    if (!live(s)) return;
    if (e instanceof ApiError && e.code === 'HISTORICAL_VERSION_READ_ONLY') s.isStale = true;
    if (e instanceof ApiError && e.code === 'DRAFT_CONFLICT') s.conflict = true;
    s.syncError = e instanceof Error ? e.message : '分支草稿保存失败，请重试。';
    if (s !== childSession.value) pushToast(s.syncError, { variant: 'warning' });
  }

  function serialize(s: ChildSession, task: () => Promise<void>) {
    clearTimeout(timers.get(s));
    timers.delete(s);
    const job = (queues.get(s) ?? Promise.resolve())
      .then(async () => {
        if (live(s)) await task();
      })
      .catch((e) => report(s, e))
      .finally(() => {
        if (queues.get(s) === job) queues.delete(s);
      });
    queues.set(s, job);
    return job;
  }

  // Upload operations advance the revision too. Only reconcile changes to known local uploads.
  async function verify(s: ChildSession, removedAttachment?: string) {
    const d = await getApiClient(pinia).getDraft(s.draftId!);
    const previous = saved.get(s);
    const prior =
      previous && removedAttachment
        ? {
            ...previous,
            focus_attachment_ids: previous.focus_attachment_ids.filter(
              (id) => id !== removedAttachment,
            ),
          }
        : previous;
    if (d.is_stale) s.isStale = true;
    if (
      !prior ||
      fingerprint(d) !== fingerprint(prior) ||
      d.preparing_request_id ||
      d.uploads.some((u) => !s.uploads.some((x) => x.uploadId === u.upload_id)) ||
      s.uploads.some(
        (u) =>
          u.state === 'ready' &&
          !d.uploads.some((x) => x.upload_id === u.uploadId && x.state === 'ready'),
      )
    )
      conflict(s);
    saved.set(s, d);
    s.draftRevision = d.draft_revision;
    return d;
  }

  async function flushChildDraftSync(s = childSession.value) {
    if (!s || s.status === 'discarding') return;
    await serialize(s, async () => {
      if (
        s.isStale ||
        s.conflict ||
        s.status === 'discarding' ||
        s.requestId ||
        !s.hasUnsyncedText ||
        (!s.draftId && !hasChildContent(s))
      )
        return;
      if (!s.draftId) {
        const created = await getApiClient(pinia).createBranchDraft(s.parentBranchId, {
          kind: 'child',
          anchor: s.anchor,
        });
        if (!live(s)) return;
        s.draftId = created.draft_id;
        s.draftRevision = created.draft_revision;
        saved.set(s, created);
        if (savedContent(created)) conflict(s);
      }
      const patch = fields(s);
      if (s.uploads.length) await verify(s);
      if (!live(s)) return;
      let updated: DraftRecord;
      try {
        updated = await getApiClient(pinia).patchDraft(s.draftId, patch, s.draftRevision);
      } catch (e) {
        if (!(e instanceof ApiError && e.code === 'DRAFT_CONFLICT')) throw e;
        await verify(s);
        if (!live(s)) return;
        updated = await getApiClient(pinia).patchDraft(s.draftId, patch, s.draftRevision);
      }
      saved.set(s, updated);
      s.draftRevision = updated.draft_revision;
      s.hasUnsyncedText = JSON.stringify(patch) !== JSON.stringify(fields(s));
      s.syncError = null;
    });
  }

  function change(s: ChildSession, immediate = false) {
    s.idempotencyKey = createIdempotencyKey('child');
    s.error = null;
    if (!s.conflict) s.syncError = null;
    s.hasUnsyncedText = Boolean(s.draftId || hasChildContent(s) || queues.has(s));
    clearTimeout(timers.get(s));
    if (!s.hasUnsyncedText) return;
    if (immediate) void flushChildDraftSync(s);
    else
      timers.set(
        s,
        setTimeout(() => void flushChildDraftSync(s), 320),
      );
  }

  function updateChild(patch: Partial<Combo & { question: string; path_spans: PathSpan[]; references: ChildSession['references'] }>) {
    const s = childSession.value;
    if (!s || !editable(s)) return;
    if (Object.entries(patch).every(([k, v]) => s[k as keyof ChildSession] === v)) return;
    Object.assign(s, patch);
    change(s, patch.question === undefined);
  }

  function setChildHarness(id: string) {
    const settings = useSettingsStore(pinia);
    if (settings.availableHarnessIds.includes(id) && id !== childSession.value?.harnessId)
      updateChild({ harnessId: id, ...settings.newSessionCombo(id) });
  }

  function setChildVerbosity(v: ResponseVerbosity) {
    const s = childSession.value;
    if (!s || !editable(s) || s.responseVerbosity === v) return;
    s.responseVerbosity = v;
    s.idempotencyKey = createIdempotencyKey('child');
  }

  function toggleChildFocusAttachment(id: string, addOnly = false) {
    const s = childSession.value;
    if (!s || !editable(s)) return;
    const i = s.focusAttachmentIds.indexOf(id);
    if (i < 0) s.focusAttachmentIds.push(id);
    else if (!addOnly) s.focusAttachmentIds.splice(i, 1);
    else return;
    change(s, true);
    return i < 0;
  }

  async function discardChild(s = childSession.value) {
    if (!s || s.status === 'preparing' || s.requestId || s.status === 'discarding') return false;
    s.status = 'discarding';
    await serialize(s, async () => {
      if (s.conflict) conflict(s);
      if (s.draftId) {
        try {
          if (s.uploads.length) await verify(s);
          await getApiClient(pinia).deleteDraft(s.draftId, s.draftRevision);
        } catch (e) {
          if (!(e instanceof ApiError && e.status === 404)) throw e;
        }
      }
      release(s);
    });
    if (live(s)) {
      s.status = 'failed';
      if (!s.conflict) s.syncError = '未能删除这份草稿，请重试或继续编辑。';
    }
    return !live(s);
  }

  async function reloadChild() {
    const s = childSession.value;
    if (!s?.draftId) return;
    try {
      const d = await getApiClient(pinia).getDraft(s.draftId);
      if (s !== childSession.value) return;
      hydrate(s, d);
      s.idempotencyKey = createIdempotencyKey('child');
      if (s.requestId) void poll(s);
      else trackRemoteUploads(s);
    } catch (e) {
      report(s, e);
    }
  }

  function poll(s: ChildSession, key?: string): Promise<Created | null> {
    const pending = polling.get(s);
    if (pending) return pending;
    const requestId = s.requestId!;
    const forget = key && s.draftId
      ? trackCommand({ operation: 'children', key }, s.parentBranchId, s.draftId)
      : undefined;
    const job = (async () => {
      try {
        while (live(s) && s.requestId === requestId) {
          const result = await readForCommand(
            () => readPreparation(requestId, pinia),
            () => live(s) && s.requestId === requestId,
          );
          if (!live(s) || s.requestId !== requestId) return null;
          s.compression = result.compression;
          if (result.status === 'preparing') {
            s.stageMessage = result.stage_message || '正在整理历史对话并创建分支…';
            await new Promise((resolve) => setTimeout(resolve, 220));
            continue;
          }
          if (result.status === 'ready' && result.branch_id) {
            useSettingsStore(pinia).refreshAfterQuestion(s.harnessId, s.model, s.effort);
            const trees = useTreeStore(pinia);
            const treeId = result.tree_id ?? trees.getBranchById(s.parentBranchId)!.tree_id;
            await readForCommand(() => trees.loadTree(treeId), () => live(s) && s.requestId === requestId);
            if (!live(s) || s.requestId !== requestId) return null;
            const created = { treeId, branchId: result.branch_id, runId: result.run_id ?? null };
            forget?.();
            if (s === childSession.value) childCreated.value = { ...created, requestId };
            release(s);
            void loadChildIndex(treeId);
            void deps.refresh(s.parentBranchId);
            if (result.run_id)
              void useRunStore(pinia)
                .registerNewRun(result.run_id)
                .catch(() => {});
            return created;
          }
          forget?.();
          // The server has released the preparation lock. Preserve local inputs if another page edited meanwhile.
          s.requestId = null;
          try {
            await verify(s);
          } catch (e) {
            report(s, e);
          }
          s.status = 'failed';
          s.error = result.error ?? {
            code: 'UNKNOWN_ERROR',
            message: '创建分支失败，草稿已保留。',
            retryable: true,
          };
          s.idempotencyKey = createIdempotencyKey('child');
          s.stageMessage = '';
          s.compression = null;
          if (s !== childSession.value) pushToast(s.error.message, { variant: 'warning' });
        }
      } catch (e) {
        if (!live(s) || s.requestId !== requestId) return null;
        forget?.();
        s.requestId = null;
        s.status = 'failed';
        s.error = e instanceof ApiError ? e.toPayload() : null;
      }
      return null;
    })().finally(() => polling.delete(s));
    polling.set(s, job);
    return job;
  }

  // A completed creation consumes its draft. Resolve its original ticket
  // before the router concludes that a reloaded draft URL is unavailable.
  async function createdFromDraft(parent: string, draft: string) {
    const ticket = pendingCommand(parent, draft);
    if (!ticket || [...sessions.values()].some((s) => s.draftId === draft)) return;
    const epoch = lifetime;
    const current = () => lifetime === epoch;
    try {
      const receipt = await recoverSubmission<CreateChildBranchAccepted>({
        ...ticket, branch: parent, draft, current,
      });
      const result = await readForCommand(() => readPreparation(receipt.request_id, pinia), current);
      if (current() && result.status === 'ready') return result.branch_id;
    } catch (error) {
      if (current() && !(error instanceof ApiError && error.code === 'OPERATION_CLOSED')) throw error;
    }
  }

  async function submitChild(restoring = false) {
    const s = childSession.value;
    if (
      !s ||
      s.status === 'preparing' ||
      s.status === 'discarding' ||
      (!restoring && s.isStale) ||
      s.conflict ||
      !s.question.trim() ||
      s.uploads.some((u) => u.state !== 'ready' || !u.attachment)
    )
      return null;
    s.status = 'preparing';
    s.error = null;
    s.stageMessage = '正在整理历史对话并创建分支…';
    if (s.requestId) return poll(s);
    const api = getApiClient(pinia);
    const key = s.idempotencyKey;
    const projects = useProjectStore(pinia);
    const library = projects.libraryId;
    const target = projects.developmentTarget();
    const current = () => live(s) && s.idempotencyKey === key && projects.libraryId === library;
    try {
      let submit: (() => Promise<CreateChildBranchAccepted>) | undefined;
      if (!restoring) {
        useSettingsStore(pinia).requireQuestionSelection(s);
        await flushChildDraftSync(s);
        if (!live(s) || s.syncError || !s.draftId || s.hasUnsyncedText) {
          s.status = 'failed';
          return null;
        }
        await verify(s);
        if (s.isStale || !live(s)) {
          s.status = 'failed';
          return null;
        }
        const trees = useTreeStore(pinia);
        const tree = trees.treeDetailsById[trees.getBranchById(s.parentBranchId)!.tree_id];
        if (!current()) return null;
        const body: CreateChildBranchRequest = {
          revision: tree.revision,
          ...target,
          harness_id: s.harnessId,
          anchor: { ...s.anchor },
          ...submission(s.question, s.path_spans),
          ...(s.references?.length ? { references: s.references.map((r) => r.address) } : {}),
          model: s.model,
          effort: s.effort,
          response_verbosity: s.responseVerbosity,
          draft_id: s.draftId,
          draft_revision: s.draftRevision,
          attachment_ids: s.uploads.map((u) => u.attachment!.attachment_id),
          focus_attachment_ids: [...s.focusAttachmentIds],
        };
        submit = () => api.createChildBranch(s.parentBranchId, body, key);
      }
      const accepted = await recoverSubmission<CreateChildBranchAccepted>({
        branch: s.parentBranchId, draft: s.draftId!, operation: 'children', key,
        current, submit, canReplay: () => !s.isStale && !s.conflict,
      });
      if (!current()) return null;
      s.requestId = accepted.request_id;
      return poll(s, key);
    } catch (e) {
      if (!current()) return null;
      s.status = 'failed';
      s.error =
        e instanceof ApiError
          ? e.toPayload()
          : {
              code: 'NETWORK_ERROR',
              message: e instanceof Error ? e.message : '创建分支失败，请重试。',
              retryable: true,
            };
      s.idempotencyKey = createIdempotencyKey('child');
      if (s.error.code === 'HISTORICAL_VERSION_READ_ONLY') s.isStale = true;
      if (s.error.code === 'DRAFT_CONFLICT' || s.conflict) report(s, e);
      if (s !== childSession.value) pushToast(s.error.message, { variant: 'warning' });
      if (s.error.code === 'REVISION_CONFLICT') {
        const trees = useTreeStore(pinia);
        const tree = trees.getBranchById(s.parentBranchId);
        if (tree) await trees.loadTree(tree.tree_id).catch(() => {});
      }
      return null;
    }
  }

  const cancelling = new Set<string>();
  async function cancelPreparation() {
    const s = childSession.value;
    const id = s?.requestId;
    if (!s || !id || cancelling.has(id)) return;
    const api = getApiClient(pinia);
    const current = () => live(s) && s.requestId === id;
    cancelling.add(id);
    try {
      await recoverStop(
        () => api.cancelPreparation(id),
        () => readPreparation(id, pinia),
        (result) => result.request_id === id && result.status === 'preparing' && result.can_cancel !== false,
        current,
      );
    } catch (e) {
      if (current()) pushToast(e instanceof Error ? e.message : '取消准备失败', { variant: 'danger' });
    } finally {
      cancelling.delete(id);
    }
  }

  function refreshSources(parentId: string, drafts: DraftRecord[]) {
    for (const s of sessions.values()) {
      if (s.parentBranchId !== parentId || !s.draftId) continue;
      const draft = drafts.find((d) => d.draft_id === s.draftId);
      if (draft && draft.draft_revision >= s.draftRevision) s.isStale = draft.is_stale;
    }
  }

  return {
    api: {
      childSession,
      hasPendingChildWork: () =>
        [...sessions.values()].some(
          (s) =>
            !s.draftId ||
            s.hasUnsyncedText ||
            s.syncError ||
            s.conflict ||
            s.requestId ||
            queues.has(s) ||
            s.status === 'discarding' ||
            s.status === 'preparing' ||
            s.uploads.some((u) => u.hasLocalFile && u.state !== 'ready'),
        ),
      childCreated,
      childMaterialsQuery,
      childRows,
      localChildRows,
      loadChildIndex,
      resolveChild,
      activateChild,
      stageChild,
      updateChild,
      setChildHarness,
      setChildVerbosity,
      toggleChildFocusAttachment,
      flushChildDraftSync,
      discardChild,
      reloadChild,
      submitChild: () => submitChild(),
      createdFromDraft,
      cancelPreparation,
    },
    live,
    editable,
    async flushForArchive(parents: Set<string>) {
      const drafts = [...sessions.values()].filter((s) => parents.has(s.parentBranchId));
      await Promise.all(drafts.map((s) => flushChildDraftSync(s)));
      return drafts.every((s) => !live(s) || (!s.hasUnsyncedText && !s.conflict));
    },
    change,
    removeParents,
    refreshSources,
    serialize,
    verify,
    async ensureUploadDraft(s: ChildSession) {
      await flushChildDraftSync(s);
      if (!live(s) || s.syncError) throw new Error(s.syncError || '草稿已关闭');
      return saved.get(s) ?? null;
    },
  };
}
