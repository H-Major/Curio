import { computed, ref } from 'vue';
import { defineStore } from 'pinia';
import { ApiError } from '@/api/errors';
import type { AttachmentContentResult } from '@/api/http';
import { createIdempotencyKey } from '@/api/idempotency';
import { getApiClient } from '@/api/transport';
import {
  buildChildDraftScopeKey,
  type RejectedCandidateFile,
  validateCandidateFiles,
} from '@/engine/attachmentRules';
import {
  type ActiveAttachmentPreview,
  type ActiveAttachmentViewer,
  type ClientUploadItem,
  type QuestionDraftSlot,
  type QuestionHighlightTarget,
  buildMaterialsCacheKey,
  countActiveUploadSlots,
  createEmptyQuestionDraftSlot,
  mapServerUploadToClient,
  mergeServerDraftIntoSlot,
} from '@/lib/attachmentHelpers';
import { projectBranchPreview } from '@/lib/branchPreview';
import { generateUuid } from '@/lib/utils';
import type {
  AnchorInput,
  AnchorRecord,
  ApiErrorCode,
  ApiErrorPayload,
  AttachmentContextQuery,
  BranchAttachmentsResponse,
  BranchDetail,
  BranchPreview,
  DraftRecord,
  PatchDraftRequest,
  ResponseVerbosity,
  VersionLookupResponse,
} from '@/types/api';
import { useRunStore } from './run';
import { useSettingsStore } from './settings';
import { useTreeStore } from './tree';
import { useUsageStore } from './usage';

export type {
  ActiveAttachmentPreview,
  ActiveAttachmentViewer,
  ClientUploadItem,
  QuestionDraftSlot,
  QuestionHighlightTarget,
};

export interface SelectionDraft {
  branchId: string;
  anchor: AnchorInput;
  rect: { top: number; left: number; width: number; height: number };
}

export interface ChildDrawerState {
  open: boolean;
  harnessId: string;
  parentBranchId: string | null;
  anchor: AnchorInput | null;
  anchorRect: { top: number; left: number; width: number; height: number } | null;
  draftId: string | null;
  draftRevision: number;
  title: string;
  question: string;
  model: string | null;
  effort: string | null;
  responseVerbosity: ResponseVerbosity;
  focusAttachmentIds: string[];
  uploads: ClientUploadItem[];
  isStale: boolean;
  hasUnsyncedText: boolean;
  hasUnsyncedFocus: boolean;
  syncError: string | null;
  idempotencyKey: string;
  requestId: string | null;
  status: 'idle' | 'preparing' | 'failed';
  compression?: import('@/types/api').Compression | null;
  stageMessage: string;
  error: ApiErrorPayload | null;
}

export type JumpTargetPane = 'any' | 'primary' | 'parent';

export interface JumpHighlightTarget {
  branchId: string;
  versionId: string;
  anchor: AnchorRecord;
  timestamp: number;
  targetPane?: JumpTargetPane;
}

function needsModelRecovery(code: ApiErrorCode): boolean {
  return ['MODEL_UNAVAILABLE', 'UNSUPPORTED_EFFORT', 'OPENCODE_CHANGED', 'OPENCODE_AUTH',
    'OPENCODE_ACCESS', 'OPENCODE_UNAVAILABLE', 'OPENCODE_EMPTY'].includes(code);
}

function refreshOnDenied(error: ApiError) {
  if (error.code === 'PERMISSION_DENIED') {
    void useSettingsStore().refreshCapabilities().catch(() => {});
  }
}

export interface ModelRecoveryBanner {
  branchId: string;
  code: ApiErrorCode;
  message: string;
  source: 'composer' | 'drawer';
}

function createEmptyDrawer(): ChildDrawerState {
  return {
    open: false,
    harnessId: '',
    parentBranchId: null,
    anchor: null,
    anchorRect: null,
    draftId: null,
    draftRevision: 0,
    title: '',
    question: '',
    model: null,
    effort: null,
    responseVerbosity: 'balanced',
    focusAttachmentIds: [],
    uploads: [],
    isStale: false,
    hasUnsyncedText: false,
    hasUnsyncedFocus: false,
    syncError: null,
    idempotencyKey: '',
    requestId: null,
    status: 'idle',
    stageMessage: '',
    error: null,
  };
}

function isDraftUnsupportedError(err: unknown): boolean {
  return err instanceof ApiError && (err.status === 404 || err.status === 405);
}

export const useBranchStore = defineStore('branch', () => {
  // An archive/delete can be undone before old fetches return. Invalidate their generation.
  const scopeEpoch = new Map<string, number>();
  const snapshotSeq = new Map<string, number>();
  function nextSnapshot(id: string) {
    const seq = (snapshotSeq.get(id) ?? 0) + 1;
    snapshotSeq.set(id, seq);
    return () => snapshotSeq.get(id) === seq;
  }
  const branchesById = ref<Record<string, BranchDetail>>({});
  const previewsById = ref<Record<string, BranchPreview>>({});
  const previewLoadingById = ref<Record<string, boolean>>({});
  const currentBranchId = ref<string | null>(null);
  const secondaryBranchId = ref<string | null>(null);
  const loadingByBranch = ref<Record<string, boolean>>({});
  const retryingByBranch = ref<Record<string, boolean>>({});
  const inflightPreviewRequests = new Map<string, Promise<BranchPreview | null>>();
  const isLoadingBranch = computed<boolean>(() =>
    Boolean(currentBranchId.value && loadingByBranch.value[currentBranchId.value]),
  );

  // 文本草稿兼容视图与结构化草稿槽（普通草稿按 branchId 严格隔离，双层左右天然独立）
  const draftByBranch = ref<Record<string, string>>({});
  const questionDraftsByBranch = ref<Record<string, QuestionDraftSlot>>({});
  const questionVerbosityByBranch = ref<Record<string, ResponseVerbosity>>({});
  const childDraftsByParent = ref<Record<string, DraftRecord[]>>({});

  // 授权资料清单按 `${branchId}|${mode}|${contextId}` 隔离缓存
  const materialsByKey = ref<Record<string, BranchAttachmentsResponse>>({});
  const materialsLoadingByKey = ref<Record<string, boolean>>({});
  const materialsReqSeq = new Map<string, number>();

  // 双层视图当前活动提问面板（右侧资料栏严格跟随，绝不合并左右权限）
  const activeComposerPane = ref<'current' | 'parent'>('current');
  // 跨祖先/同分支「定位来源问题」一次性高亮目标（优先于默认吸底和来源划词定位）
  const questionHighlightTarget = ref<QuestionHighlightTarget | null>(null);
  // 受控悬浮预览与站内只读查看器状态
  const activeAttachmentPreview = ref<ActiveAttachmentPreview | null>(null);
  const activeAttachmentViewer = ref<ActiveAttachmentViewer | null>(null);

  const scrollTopByBranch = ref<Record<string, number>>({});
  const historicalViewByBranch = ref<Record<string, VersionLookupResponse | null>>({});
  const jumpHighlightTarget = ref<JumpHighlightTarget | null>(null);
  const degradedAnchorNotice = ref<{
    branchId: string;
    versionId: string;
    anchor: AnchorRecord;
  } | null>(null);
  const activeSelection = ref<SelectionDraft | null>(null);
  const childDrawer = ref<ChildDrawerState>(createEmptyDrawer());
  const modelRecoveryBanner = ref<ModelRecoveryBanner | null>(null);
  const branchActionError = ref<Record<string, ApiErrorPayload | null>>({});

  // 非响应式运行句柄（绝不写入 localStorage）
  let pollTimer: ReturnType<typeof setTimeout> | null = null;
  const uploadFileHandles = new Map<string, File>();
  const uploadAbortControllers = new Map<string, AbortController>();
  const cancelledUploadIds = new Set<string>();
  const completedTickTimers = new Map<string, ReturnType<typeof setTimeout>>();
  const draftCreatePromises = new Map<string, Promise<DraftRecord | null>>();
  const draftPatchQueues = new Map<string, Promise<void>>();
  const draftDebounceTimers = new Map<string, ReturnType<typeof setTimeout>>();
  const trackedObjectUrls = new Set<string>();

  const currentBranch = computed<BranchDetail | null>(() => {
    if (!currentBranchId.value) return null;
    return branchesById.value[currentBranchId.value] ?? null;
  });

  const currentHistoricalView = computed<VersionLookupResponse | null>(() => {
    if (!currentBranchId.value) return null;
    return historicalViewByBranch.value[currentBranchId.value] ?? null;
  });

  const isViewingHistorical = computed<boolean>(() =>
    Boolean(currentHistoricalView.value?.is_historical),
  );

  function ensureQuestionSlot(branchId: string): QuestionDraftSlot {
    let slot = questionDraftsByBranch.value[branchId];
    if (!slot) {
      slot = createEmptyQuestionDraftSlot(branchId);
      if (draftByBranch.value[branchId]) {
        slot.question = draftByBranch.value[branchId];
      }
      questionDraftsByBranch.value[branchId] = slot;
    }
    return slot;
  }

  function getQuestionDraft(branchId: string): QuestionDraftSlot {
    return ensureQuestionSlot(branchId);
  }

  function getQuestionVerbosity(branchId: string): ResponseVerbosity {
    const override = questionVerbosityByBranch.value[branchId];
    if (override) return override;
    return useSettingsStore().globalSettings.response_verbosity;
  }

  function setQuestionVerbosity(branchId: string, verbosity: ResponseVerbosity): void {
    questionVerbosityByBranch.value[branchId] = verbosity;
    const slot = ensureQuestionSlot(branchId);
    slot.lastIdempotencyKey = null;
    slot.lastSubmissionFingerprint = null;
    slot.lastSubmissionRequest = null;
  }

  function getChildDraftsForParent(parentBranchId: string): DraftRecord[] {
    return childDraftsByParent.value[parentBranchId] ?? [];
  }

  function getDraft(branchId: string): string {
    return questionDraftsByBranch.value[branchId]?.question ?? draftByBranch.value[branchId] ?? '';
  }

  function setDraft(branchId: string, text: string): void {
    const slot = ensureQuestionSlot(branchId);
    const changed = slot.question !== text;
    slot.question = text;
    draftByBranch.value[branchId] = text;
    if (changed) {
      slot.hasUnsyncedText = true;
      slot.syncError = null;
      slot.lastIdempotencyKey = null;
      slot.lastSubmissionFingerprint = null;
      slot.lastSubmissionRequest = null;
      if (branchActionError.value[branchId]) {
        branchActionError.value[branchId] = null;
      }
      scheduleQuestionDraftPatch(branchId);
    }
  }

  function setScrollTop(branchId: string, top: number): void {
    scrollTopByBranch.value[branchId] = top;
  }

  function getScrollTop(branchId: string): number {
    return scrollTopByBranch.value[branchId] ?? 0;
  }

  function hasSavedScrollTop(branchId: string): boolean {
    return Object.prototype.hasOwnProperty.call(scrollTopByBranch.value, branchId);
  }

  function setActiveSelection(selection: SelectionDraft | null): void {
    activeSelection.value = selection;
  }

  function clearActiveSelection(): void {
    activeSelection.value = null;
  }

  function setActiveComposerPane(pane: 'current' | 'parent'): void {
    activeComposerPane.value = pane;
  }

  function setQuestionHighlight(
    branchId: string,
    messageId: string,
    versionId?: string | null,
  ): void {
    // 来源定位请求优先于来源划词定位
    jumpHighlightTarget.value = null;
    questionHighlightTarget.value = {
      branchId,
      messageId,
      versionId: versionId ?? null,
      timestamp: Date.now(),
    };
  }

  function clearQuestionHighlight(): void {
    questionHighlightTarget.value = null;
  }

  function clearModelRecoveryBanner(): void {
    modelRecoveryBanner.value = null;
  }

  function clearDegradedAnchorNotice(): void {
    degradedAnchorNotice.value = null;
  }

  function setDegradedAnchorNotice(branchId: string, versionId: string, anchor: AnchorRecord): void {
    degradedAnchorNotice.value = { branchId, versionId, anchor };
  }

  function clearJumpHighlight(): void {
    jumpHighlightTarget.value = null;
  }

  function isBranchLoading(branchId: string): boolean {
    return Boolean(loadingByBranch.value[branchId]);
  }

  function isPreviewLoading(branchId: string): boolean {
    return Boolean(previewLoadingById.value[branchId]);
  }

  function trackObjectUrl(url: string): string {
    trackedObjectUrls.add(url);
    return url;
  }

  function revokeObjectUrl(url: string | null | undefined): void {
    if (!url) return;
    if (typeof URL !== 'undefined' && typeof URL.revokeObjectURL === 'function') {
      try {
        URL.revokeObjectURL(url);
      } catch {
        // 忽略重复撤销
      }
    }
    trackedObjectUrls.delete(url);
  }

  function revokeAllObjectUrls(): void {
    for (const url of Array.from(trackedObjectUrls)) {
      revokeObjectUrl(url);
    }
  }

  function openAttachmentPreview(payload: ActiveAttachmentPreview): void {
    activeAttachmentPreview.value = payload;
  }

  function closeAttachmentPreview(): void {
    activeAttachmentPreview.value = null;
  }

  function openAttachmentViewer(payload: ActiveAttachmentViewer): void {
    activeAttachmentPreview.value = null;
    activeAttachmentViewer.value = payload;
  }

  function closeAttachmentViewer(): void {
    activeAttachmentViewer.value = null;
  }

  async function fetchAttachmentBlob(
    branchId: string,
    attachmentId: string,
    query?: AttachmentContextQuery,
    signal?: AbortSignal,
  ): Promise<AttachmentContentResult> {
    return getApiClient().getAttachmentContent(branchId, attachmentId, query, signal);
  }

  /**
   * 优先从已缓存的完整 BranchDetail + 实时活动任务投影预览，
   * 未命中时读取独立的 previewsById 缓存（绝不用预览覆盖完整详情）。
   */
  function getOrProjectPreview(branchId: string): BranchPreview | null {
    const detail = branchesById.value[branchId];
    if (detail) {
      const runStore = useRunStore();
      const treeStore = useTreeStore();
      const treeRev = treeStore.treeDetailsById[detail.tree_id]?.revision ?? detail.revision;
      return projectBranchPreview(detail, runStore.getActiveRunForBranch(branchId), treeRev);
    }
    return previewsById.value[branchId] ?? null;
  }

  function invalidatePreview(branchId: string): void {
    delete previewsById.value[branchId];
  }

  async function fetchBranchPreview(
    branchId: string,
    options?: { force?: boolean },
  ): Promise<BranchPreview | null> {
    if (!options?.force) {
      const cached = getOrProjectPreview(branchId);
      if (cached) return cached;
    }
    const existing = inflightPreviewRequests.get(branchId);
    if (existing) return existing;

    previewLoadingById.value[branchId] = true;
    const epoch = scopeEpoch.get(branchId);
    const req = getApiClient()
      .getBranchPreview(branchId)
      .then((preview) => {
        const treeStore = useTreeStore();
        if (epoch !== scopeEpoch.get(branchId) || !treeStore.hasBranch(branchId)) {
          return null;
        }
        previewsById.value[branchId] = preview;
        return preview;
      })
      .catch(() => null)
      .finally(() => {
        if (epoch !== scopeEpoch.get(branchId)) return;
        inflightPreviewRequests.delete(branchId);
        previewLoadingById.value[branchId] = false;
      });

    inflightPreviewRequests.set(branchId, req);
    return req;
  }

  function syncActiveSubscriptions(extraBranchIds: string[] = []): void {
    const runStore = useRunStore();
    const treeStore = useTreeStore();
    const activeInTree = treeStore.getActiveBranchIdsInCurrentTree();
    const ids: string[] = [];
    if (currentBranchId.value) ids.push(currentBranchId.value);
    if (secondaryBranchId.value) ids.push(secondaryBranchId.value);
    ids.push(...activeInTree, ...extraBranchIds);
    runStore.syncSubscriptions(ids);
  }

  function setSecondaryBranch(branchId: string | null): void {
    if (secondaryBranchId.value === branchId) return;
    secondaryBranchId.value = branchId;
    if (!branchId && activeComposerPane.value === 'parent') {
      activeComposerPane.value = 'current';
    }
    syncActiveSubscriptions();
  }

  // ============================================================================
  // 授权资料清单查询（按分支/模式/上下文严格隔离，忽略迟到响应）
  // ============================================================================

  function getViewMaterialsQuery(branchId: string): AttachmentContextQuery {
    const view = historicalViewByBranch.value[branchId];
    if (!view?.is_historical) return {};
    // 未完成的回答只有预分配 ID。回看时用原问题版本读取该轮资料。
    return { version_id: view.question_files?.question_version_id ?? view.version.id };
  }

  function getCachedMaterials(
    branchId: string,
    query?: AttachmentContextQuery,
  ): BranchAttachmentsResponse | null {
    return materialsByKey.value[buildMaterialsCacheKey(branchId, query)] ?? null;
  }

  function isMaterialsLoading(branchId: string, query?: AttachmentContextQuery): boolean {
    return Boolean(materialsLoadingByKey.value[buildMaterialsCacheKey(branchId, query)]);
  }

  async function loadBranchAttachments(
    branchId: string,
    query?: AttachmentContextQuery,
  ): Promise<BranchAttachmentsResponse | null> {
    const key = buildMaterialsCacheKey(branchId, query);
    const seq = (materialsReqSeq.get(key) ?? 0) + 1;
    materialsReqSeq.set(key, seq);
    materialsLoadingByKey.value[key] = true;
    try {
      const res = await getApiClient().getBranchAttachments(branchId, query);
      if (materialsReqSeq.get(key) !== seq) return null;
      materialsByKey.value[key] = res;
      return res;
    } catch (err) {
      if (isDraftUnsupportedError(err)) {
        return null;
      }
      return null;
    } finally {
      if (materialsReqSeq.get(key) === seq) {
        materialsLoadingByKey.value[key] = false;
      }
    }
  }

  function invalidateMaterialsForBranch(branchId: string): void {
    const prefix = `${branchId}|`;
    for (const key of materialsReqSeq.keys())
      if (key.startsWith(prefix)) {
        materialsReqSeq.set(key, (materialsReqSeq.get(key) ?? 0) + 1);
        delete materialsLoadingByKey.value[key];
      }
    for (const key of Object.keys(materialsByKey.value)) {
      if (key.startsWith(prefix)) {
        delete materialsByKey.value[key];
      }
    }
  }

  // ============================================================================
  // 草稿持久化、恢复、串行 PATCH 与 409 对账
  // ============================================================================

  function upsertChildDraftSummary(parentBranchId: string, draft: DraftRecord): void {
    const list = childDraftsByParent.value[parentBranchId] ?? [];
    const next = [draft, ...list.filter((d) => d.draft_id !== draft.draft_id)].sort((a, b) =>
      b.updated_at.localeCompare(a.updated_at),
    );
    childDraftsByParent.value[parentBranchId] = next;
  }

  function removeChildDraftSummary(parentBranchId: string, draftId: string): void {
    const list = childDraftsByParent.value[parentBranchId];
    if (!list) return;
    childDraftsByParent.value[parentBranchId] = list.filter((d) => d.draft_id !== draftId);
  }

  async function loadBranchDrafts(branchId: string): Promise<{
    questionDraft: DraftRecord | null;
    childDrafts: DraftRecord[];
    prunedFocusCount: number;
  }> {
    try {
      const epoch = scopeEpoch.get(branchId);
      const drafts = await getApiClient().listBranchDrafts(branchId);
      if (epoch !== scopeEpoch.get(branchId))
        return { questionDraft: null, childDrafts: [], prunedFocusCount: 0 };
      const qDraft = drafts.find((d) => d.kind === 'question') ?? null;
      const cDrafts = drafts.filter((d) => d.kind === 'child');
      childDraftsByParent.value[branchId] = cDrafts;

      let prunedFocusCount = 0;
      const slot = ensureQuestionSlot(branchId);
      const prevFocusCount = slot.focusAttachmentIds.length;
      if (qDraft) {
        const merged = mergeServerDraftIntoSlot(slot, qDraft, true);
        if (slot.draftId === qDraft.draft_id && merged.focusAttachmentIds.length < prevFocusCount) {
          prunedFocusCount = prevFocusCount - merged.focusAttachmentIds.length;
        }
        questionDraftsByBranch.value[branchId] = merged;
        draftByBranch.value[branchId] = merged.question;
      } else if (slot.draftId) {
        // 服务端已消费该草稿且无未同步文本时重置
        if (!slot.hasUnsyncedText && slot.uploads.length === 0) {
          questionDraftsByBranch.value[branchId] = createEmptyQuestionDraftSlot(branchId);
          draftByBranch.value[branchId] = '';
        }
      }

      // 若当前打开的子分支浮层属于该父分支，同步校准其草稿态
      if (childDrawer.value.open && childDrawer.value.parentBranchId === branchId && childDrawer.value.draftId) {
        const latestChild = cDrafts.find((d) => d.draft_id === childDrawer.value.draftId);
        if (latestChild) {
          applyServerDraftToChildDrawer(latestChild, true);
        }
      }

      return { questionDraft: qDraft, childDrafts: cDrafts, prunedFocusCount };
    } catch (err) {
      if (isDraftUnsupportedError(err)) {
        return { questionDraft: null, childDrafts: [], prunedFocusCount: 0 };
      }
      return { questionDraft: null, childDrafts: [], prunedFocusCount: 0 };
    }
  }

  async function ensureQuestionServerDraft(branchId: string): Promise<DraftRecord | null> {
    const slot = ensureQuestionSlot(branchId);
    if (slot.draftId) {
      return {
        draft_id: slot.draftId,
        branch_id: branchId,
        kind: 'question',
        anchor: null,
        question: slot.question,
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

    const createKey = `q:${branchId}`;
    const existingPromise = draftCreatePromises.get(createKey);
    if (existingPromise) return existingPromise;

    const req = getApiClient()
      .createBranchDraft(branchId, { kind: 'question', anchor: null })
      .then((created) => {
        const cur = ensureQuestionSlot(branchId);
        const merged = mergeServerDraftIntoSlot(cur, created, true);
        questionDraftsByBranch.value[branchId] = merged;
        draftByBranch.value[branchId] = merged.question;
        return created;
      })
      .catch((err) => {
        if (isDraftUnsupportedError(err)) {
          return null;
        }
        const cur = ensureQuestionSlot(branchId);
        cur.syncError = err instanceof Error ? err.message : '创建草稿失败，本地内容尚未同步。';
        throw err;
      })
      .finally(() => {
        draftCreatePromises.delete(createKey);
      });

    draftCreatePromises.set(createKey, req);
    return req;
  }

  async function ensureChildServerDraft(): Promise<DraftRecord | null> {
    const drawer = childDrawer.value;
    if (!drawer.parentBranchId || !drawer.anchor) return null;
    if (drawer.draftId) {
      return {
        draft_id: drawer.draftId,
        branch_id: drawer.parentBranchId,
        kind: 'child',
        anchor: drawer.anchor,
        question: drawer.question,
        title: drawer.title,
        model: drawer.model,
        effort: drawer.effort,
        focus_attachment_ids: [...drawer.focusAttachmentIds],
        uploads: [],
        draft_revision: drawer.draftRevision,
        updated_at: new Date().toISOString(),
        preparing_request_id: drawer.requestId,
        is_stale: drawer.isStale,
      };
    }

    const scopeKey = `c:${buildChildDraftScopeKey(drawer.parentBranchId, drawer.anchor)}`;
    const existingPromise = draftCreatePromises.get(scopeKey);
    if (existingPromise) return existingPromise;

    const parentId = drawer.parentBranchId;
    const anchor = { ...drawer.anchor };
    const req = getApiClient()
      .createBranchDraft(parentId, { kind: 'child', anchor })
      .then((created) => {
        if (
          childDrawer.value.parentBranchId === parentId &&
          childDrawer.value.anchor &&
          buildChildDraftScopeKey(parentId, childDrawer.value.anchor) ===
            buildChildDraftScopeKey(parentId, anchor)
        ) {
          applyServerDraftToChildDrawer(created, true);
        }
        upsertChildDraftSummary(parentId, created);
        return created;
      })
      .catch((err) => {
        if (isDraftUnsupportedError(err)) {
          return null;
        }
        childDrawer.value.syncError =
          err instanceof Error ? err.message : '创建子分支草稿失败，本地内容尚未同步。';
        throw err;
      })
      .finally(() => {
        draftCreatePromises.delete(scopeKey);
      });

    draftCreatePromises.set(scopeKey, req);
    return req;
  }

  function applyServerDraftToChildDrawer(
    serverDraft: DraftRecord,
    preserveUnsyncedText: boolean,
  ): void {
    const drawer = childDrawer.value;
    if (drawer.draftId === serverDraft.draft_id && serverDraft.draft_revision < drawer.draftRevision) {
      return;
    }

    const existingById = new Map(drawer.uploads.map((u) => [u.uploadId, u]));
    const serverIds = new Set(serverDraft.uploads.map((u) => u.upload_id));
    const mergedUploads: ClientUploadItem[] = serverDraft.uploads.map((up) =>
      mapServerUploadToClient(up, existingById.get(up.upload_id)),
    );
    for (const local of drawer.uploads) {
      if (!serverIds.has(local.uploadId) && (local.state === 'queued_local' || local.state === 'failed')) {
        mergedUploads.push(local);
      }
    }

    drawer.draftId = serverDraft.draft_id;
    drawer.draftRevision = serverDraft.draft_revision;
    if (!preserveUnsyncedText || !drawer.hasUnsyncedText) {
      drawer.question = serverDraft.question;
      drawer.title = serverDraft.title;
      if (serverDraft.harness_id) drawer.harnessId = serverDraft.harness_id;
      if (serverDraft.model !== null) drawer.model = serverDraft.model;
      if (serverDraft.effort !== null || serverDraft.model !== null) {
        drawer.effort = serverDraft.effort ?? (drawer.harnessId === 'opencode' ? 'default' : null);
      }
      drawer.hasUnsyncedText = false;
    }
    if (!preserveUnsyncedText || !drawer.hasUnsyncedFocus) {
      drawer.focusAttachmentIds = [...serverDraft.focus_attachment_ids];
      drawer.hasUnsyncedFocus = false;
    }
    drawer.uploads = mergedUploads;
    drawer.isStale = serverDraft.is_stale;
    if (serverDraft.preparing_request_id) {
      drawer.requestId = serverDraft.preparing_request_id;
      drawer.status = 'preparing';
    } else if (drawer.status === 'preparing' && !drawer.requestId) {
      drawer.status = 'idle';
    }
  }

  function enqueueDraftPatch(queueKey: string, task: () => Promise<void>): Promise<void> {
    const prev = draftPatchQueues.get(queueKey) ?? Promise.resolve();
    const next = prev
      .catch(() => undefined)
      .then(task)
      .finally(() => {
        if (draftPatchQueues.get(queueKey) === next) {
          draftPatchQueues.delete(queueKey);
        }
      });
    draftPatchQueues.set(queueKey, next);
    return next;
  }

  function scheduleQuestionDraftPatch(branchId: string, immediate = false): void {
    const settingsStore = useSettingsStore();
    if (
      !settingsStore.harness(combo(branchId).harnessId)?.files?.enabled &&
      !questionDraftsByBranch.value[branchId]?.draftId
    ) {
      return;
    }
    const timerKey = `q:${branchId}`;
    const existingTimer = draftDebounceTimers.get(timerKey);
    if (existingTimer) {
      clearTimeout(existingTimer);
      draftDebounceTimers.delete(timerKey);
    }

    const slot = ensureQuestionSlot(branchId);
    const isEmptyUncreated =
      !slot.draftId &&
      !slot.question.trim() &&
      slot.uploads.length === 0 &&
      slot.focusAttachmentIds.length === 0;
    if (isEmptyUncreated) {
      slot.hasUnsyncedText = false;
      return;
    }

    if (immediate) {
      void flushQuestionDraftSync(branchId);
      return;
    }
    const timer = setTimeout(() => {
      draftDebounceTimers.delete(timerKey);
      void flushQuestionDraftSync(branchId);
    }, 320);
    draftDebounceTimers.set(timerKey, timer);
  }

  async function flushQuestionDraftSync(branchId: string): Promise<void> {
    const timerKey = `q:${branchId}`;
    const existingTimer = draftDebounceTimers.get(timerKey);
    if (existingTimer) {
      clearTimeout(existingTimer);
      draftDebounceTimers.delete(timerKey);
    }

    return enqueueDraftPatch(timerKey, async () => {
      const slot = ensureQuestionSlot(branchId);
      // The send button can lose focus while the previous save is in flight.
      // An identical second PATCH would invalidate the revision being submitted.
      if (!slot.hasUnsyncedText && !slot.hasUnsyncedFocus) return;
      const isEmptyUncreated =
        !slot.draftId &&
        !slot.question.trim() &&
        slot.uploads.length === 0 &&
        slot.focusAttachmentIds.length === 0;
      if (isEmptyUncreated) {
        slot.hasUnsyncedText = false;
        return;
      }

      try {
        const ensured = await ensureQuestionServerDraft(branchId);
        if (!ensured) return;
        const cur = ensureQuestionSlot(branchId);
        if (!cur.draftId) return;

        const patch: PatchDraftRequest = {
          question: cur.question,
          focus_attachment_ids: [...cur.focusAttachmentIds],
        };
        const updated = await getApiClient().patchDraft(cur.draftId, patch, cur.draftRevision);
        const latest = ensureQuestionSlot(branchId);
        const editedDuringPatch = latest.question !== patch.question;
        const focusEditedDuringPatch =
          JSON.stringify(latest.focusAttachmentIds) !== JSON.stringify(patch.focus_attachment_ids);
        const merged = mergeServerDraftIntoSlot(
          {
            ...latest,
            hasUnsyncedText: editedDuringPatch,
            hasUnsyncedFocus: focusEditedDuringPatch,
          },
          updated,
          editedDuringPatch || focusEditedDuringPatch,
        );
        merged.syncError = null;
        if (!editedDuringPatch) {
          merged.hasUnsyncedText = false;
        }
        if (!focusEditedDuringPatch) {
          merged.hasUnsyncedFocus = false;
        }
        questionDraftsByBranch.value[branchId] = merged;
        draftByBranch.value[branchId] = merged.question;
      } catch (err) {
        if (isDraftUnsupportedError(err)) return;
        const cur = ensureQuestionSlot(branchId);
        if (
          err instanceof ApiError &&
          (err.code === 'DRAFT_CONFLICT' ||
            err.code === 'DRAFT_LOCKED' ||
            err.code === 'UPLOAD_CONFLICT' ||
            err.code === 'ATTACHMENT_NOT_READY') &&
          cur.draftId
        ) {
          try {
            const fresh = await getApiClient().getDraft(cur.draftId);
            const merged = mergeServerDraftIntoSlot(cur, fresh, true);
            questionDraftsByBranch.value[branchId] = merged;
            // 若仅是版本号陈旧（如并发上传递增了 draft_revision），用最新 revision 自动补写一次未同步文本与重点
            if (
              err.code === 'DRAFT_CONFLICT' &&
              (merged.hasUnsyncedText || merged.hasUnsyncedFocus)
            ) {
              try {
                const retryPatch: PatchDraftRequest = {
                  question: merged.question,
                  focus_attachment_ids: [...merged.focusAttachmentIds],
                };
                const retried = await getApiClient().patchDraft(
                  merged.draftId!,
                  retryPatch,
                  merged.draftRevision,
                );
                const latest = ensureQuestionSlot(branchId);
                const textEdited = latest.question !== retryPatch.question;
                const focusEdited =
                  JSON.stringify(latest.focusAttachmentIds) !==
                  JSON.stringify(retryPatch.focus_attachment_ids);
                const reconciled = mergeServerDraftIntoSlot(
                  { ...latest, hasUnsyncedText: textEdited, hasUnsyncedFocus: focusEdited },
                  retried,
                  textEdited || focusEdited,
                );
                reconciled.syncError = null;
                questionDraftsByBranch.value[branchId] = reconciled;
                draftByBranch.value[branchId] = reconciled.question;
                return;
              } catch {
                // 补写失败时仍保留本地未同步文本与重点，提示已刷新
              }
            }
            merged.syncError = '草稿已在其他操作中更新，已刷新并保留您未同步的输入。';
            questionDraftsByBranch.value[branchId] = merged;
          } catch {
            cur.syncError = err.message;
          }
          return;
        }
        cur.syncError = err instanceof Error ? err.message : '保存草稿失败，已保留本地输入。';
      }
    });
  }

  function scheduleChildDraftPatch(immediate = false): void {
    const drawer = childDrawer.value;
    if (!drawer.open || !drawer.parentBranchId || !drawer.anchor || drawer.isStale) return;
    if (drawer.status === 'preparing') return;
    const settingsStore = useSettingsStore();
    if (!settingsStore.harness(drawer.harnessId)?.files?.enabled && !drawer.draftId) {
      return;
    }

    const timerKey = 'child:active';
    const existingTimer = draftDebounceTimers.get(timerKey);
    if (existingTimer) {
      clearTimeout(existingTimer);
      draftDebounceTimers.delete(timerKey);
    }

    const isEmptyUncreated =
      !drawer.draftId &&
      !drawer.question.trim() &&
      !drawer.title.trim() &&
      drawer.uploads.length === 0 &&
      drawer.focusAttachmentIds.length === 0;
    if (isEmptyUncreated) {
      drawer.hasUnsyncedText = false;
      return;
    }

    if (immediate) {
      void flushChildDraftSync();
      return;
    }
    const timer = setTimeout(() => {
      draftDebounceTimers.delete(timerKey);
      void flushChildDraftSync();
    }, 320);
    draftDebounceTimers.set(timerKey, timer);
  }

  async function flushChildDraftSync(): Promise<void> {
    const timerKey = 'child:active';
    const existingTimer = draftDebounceTimers.get(timerKey);
    if (existingTimer) {
      clearTimeout(existingTimer);
      draftDebounceTimers.delete(timerKey);
    }

    return enqueueDraftPatch(timerKey, async () => {
      const drawer = childDrawer.value;
      if (!drawer.parentBranchId || !drawer.anchor || drawer.isStale || drawer.status === 'preparing') {
        return;
      }
      const isEmptyUncreated =
        !drawer.draftId &&
        !drawer.question.trim() &&
        !drawer.title.trim() &&
        drawer.uploads.length === 0 &&
        drawer.focusAttachmentIds.length === 0;
      if (isEmptyUncreated) {
        drawer.hasUnsyncedText = false;
        return;
      }

      const parentId = drawer.parentBranchId;
      try {
        const ensured = await ensureChildServerDraft();
        if (!ensured) return;
        const cur = childDrawer.value;
        if (!cur.draftId || cur.parentBranchId !== parentId) return;

        const patch: PatchDraftRequest = {
          question: cur.question,
          title: cur.title,
          harness_id: cur.harnessId,
          model: cur.model,
          effort: cur.effort,
          focus_attachment_ids: [...cur.focusAttachmentIds],
        };
        const updated = await getApiClient().patchDraft(cur.draftId, patch, cur.draftRevision);
        const editedDuringPatch =
          childDrawer.value.question !== patch.question ||
          childDrawer.value.title !== patch.title ||
          childDrawer.value.harnessId !== patch.harness_id ||
          childDrawer.value.model !== patch.model ||
          childDrawer.value.effort !== patch.effort;
        const focusEditedDuringPatch =
          JSON.stringify(childDrawer.value.focusAttachmentIds) !==
          JSON.stringify(patch.focus_attachment_ids);
        childDrawer.value.hasUnsyncedText = editedDuringPatch;
        childDrawer.value.hasUnsyncedFocus = focusEditedDuringPatch;
        applyServerDraftToChildDrawer(updated, editedDuringPatch || focusEditedDuringPatch);
        childDrawer.value.syncError = null;
        upsertChildDraftSummary(parentId, updated);
      } catch (err) {
        if (isDraftUnsupportedError(err)) return;
        const cur = childDrawer.value;
        if (
          err instanceof ApiError &&
          (err.code === 'DRAFT_CONFLICT' ||
            err.code === 'DRAFT_LOCKED' ||
            err.code === 'UPLOAD_CONFLICT' ||
            err.code === 'ATTACHMENT_NOT_READY') &&
          cur.draftId
        ) {
          try {
            const fresh = await getApiClient().getDraft(cur.draftId);
            applyServerDraftToChildDrawer(fresh, true);
            if (
              err.code === 'DRAFT_CONFLICT' &&
              (childDrawer.value.hasUnsyncedText || childDrawer.value.hasUnsyncedFocus)
            ) {
              try {
                const retryPatch: PatchDraftRequest = {
                  question: childDrawer.value.question,
                  title: childDrawer.value.title,
                  harness_id: childDrawer.value.harnessId,
                  model: childDrawer.value.model,
                  effort: childDrawer.value.effort,
                  focus_attachment_ids: [...childDrawer.value.focusAttachmentIds],
                };
                const retried = await getApiClient().patchDraft(
                  childDrawer.value.draftId!,
                  retryPatch,
                  childDrawer.value.draftRevision,
                );
                const textEdited =
                  childDrawer.value.question !== retryPatch.question ||
                  childDrawer.value.title !== retryPatch.title;
                const focusEdited =
                  JSON.stringify(childDrawer.value.focusAttachmentIds) !==
                  JSON.stringify(retryPatch.focus_attachment_ids);
                childDrawer.value.hasUnsyncedText = textEdited;
                childDrawer.value.hasUnsyncedFocus = focusEdited;
                applyServerDraftToChildDrawer(retried, textEdited || focusEdited);
                childDrawer.value.syncError = null;
                upsertChildDraftSummary(parentId, retried);
                return;
              } catch {
                // 保留本地未同步修改
              }
            }
            cur.syncError = '草稿版本已更新，已同步最新状态并保留未同步输入。';
            upsertChildDraftSummary(parentId, fresh);
          } catch {
            cur.syncError = err.message;
          }
          return;
        }
        cur.syncError = err instanceof Error ? err.message : '保存子分支草稿失败，已保留本地输入。';
      }
    });
  }

  // ============================================================================
  // 三阶段分文件上传、取消、重试与重点文件切换（普通草稿 & 子草稿共用核心流程）
  // ============================================================================

  function markUploadJustCompleted(
    uploadId: string,
    getItem: () => ClientUploadItem | undefined,
  ): void {
    const item = getItem();
    if (!item) return;
    item.justCompleted = true;
    const prevTimer = completedTickTimers.get(uploadId);
    if (prevTimer) clearTimeout(prevTimer);
    const timer = setTimeout(() => {
      completedTickTimers.delete(uploadId);
      const cur = getItem();
      if (cur) cur.justCompleted = false;
    }, 1800);
    completedTickTimers.set(uploadId, timer);
  }

  async function runThreePhaseUpload(params: {
    targetKind: 'question' | 'child';
    branchId: string;
    uploadId: string;
    file: File;
    getUploadsList: () => ClientUploadItem[];
    ensureDraft: () => Promise<DraftRecord | null>;
    updateDraftRevision: (rev: number | null) => void;
    getDraftId: () => string | null;
    syncServerDraftAfterAmbiguousError: (draftId: string) => Promise<void>;
  }): Promise<void> {
    const { uploadId, file } = params;
    const findItem = () => params.getUploadsList().find((u) => u.uploadId === uploadId);

    uploadFileHandles.set(uploadId, file);
    const controller = new AbortController();
    uploadAbortControllers.set(uploadId, controller);

    try {
      const draft = await params.ensureDraft();
      if (!draft) {
        const item = findItem();
        if (item) {
          item.state = 'failed';
          item.error = {
            code: 'UNSUPPORTED_FILE_TYPE',
            message: '当前后端尚未启用文件草稿上传能力。',
            retryable: false,
          };
        }
        return;
      }

      if (cancelledUploadIds.has(uploadId)) {
        return;
      }

      // 阶段 1：PUT /drafts/{draft_id}/uploads/{upload_id} 预留名额
      const reserved = await getApiClient().reserveDraftUpload(draft.draft_id, uploadId, {
        name: file.name,
        size_bytes: file.size,
      });
      params.updateDraftRevision(reserved.draftRevision);

      // 预留请求返回前用户已点击取消：立刻补发 DELETE 释放占位
      if (cancelledUploadIds.has(uploadId)) {
        try {
          const delRes = await getApiClient().deleteDraftUpload(draft.draft_id, uploadId);
          params.updateDraftRevision(delRes.draftRevision);
        } catch {
          // 忽略重复删除
        }
        return;
      }

      const itemAfterReserve = findItem();
      if (!itemAfterReserve) return;
      if (reserved.upload.state === 'ready') {
        itemAfterReserve.state = 'ready';
        itemAfterReserve.progress = 100;
        itemAfterReserve.attachment = reserved.upload.attachment;
        itemAfterReserve.error = null;
        markUploadJustCompleted(uploadId, findItem);
        return;
      }
      itemAfterReserve.state = 'reserved';

      // 阶段 2 & 3：PUT .../content 原始字节流 + 真实进度 + 等待服务端确认 ready
      itemAfterReserve.state = 'uploading';
      itemAfterReserve.progress = 0;

      const uploaded = await getApiClient().uploadDraftContent(draft.draft_id, uploadId, file, {
        signal: controller.signal,
        onProgress: (loaded, total) => {
          const cur = findItem();
          if (!cur || cur.state === 'ready' || cur.state === 'failed') return;
          const pct = total > 0 ? Math.min(100, Math.round((loaded / total) * 100)) : 0;
          cur.progress = pct;
          // 传输达 100% 后进入 confirming，仍等待服务端确认 ready 才打勾
          if (pct >= 100) {
            cur.state = 'confirming';
          }
        },
      });
      params.updateDraftRevision(uploaded.draftRevision);

      if (cancelledUploadIds.has(uploadId)) {
        try {
          const delRes = await getApiClient().deleteDraftUpload(draft.draft_id, uploadId);
          params.updateDraftRevision(delRes.draftRevision);
        } catch {
          // 忽略
        }
        return;
      }

      const itemFinal = findItem();
      if (!itemFinal) return;
      itemFinal.state = uploaded.upload.state;
      itemFinal.progress = uploaded.upload.state === 'ready' ? 100 : itemFinal.progress;
      itemFinal.attachment = uploaded.upload.attachment;
      itemFinal.error = uploaded.upload.error;
      if (uploaded.upload.state === 'ready') {
        markUploadJustCompleted(uploadId, findItem);
        if (params.targetKind === 'child' && childDrawer.value.draftId) {
          void getApiClient()
            .getDraft(childDrawer.value.draftId)
            .then((fresh) => {
              if (childDrawer.value.parentBranchId) {
                upsertChildDraftSummary(childDrawer.value.parentBranchId, fresh);
              }
            })
            .catch(() => undefined);
        }
      }
    } catch (err) {
      if (cancelledUploadIds.has(uploadId)) {
        return;
      }
      const draftId = params.getDraftId();
      // 网络断线或响应丢失时先 GET 草稿按 upload_id 对账：已 ready 则绝不重传
      if (
        draftId &&
        err instanceof ApiError &&
        (err.code === 'NETWORK_ERROR' || err.code === 'UPLOAD_CONFLICT')
      ) {
        await params.syncServerDraftAfterAmbiguousError(draftId);
        const reconciled = findItem();
        if (reconciled?.state === 'ready') {
          markUploadJustCompleted(uploadId, findItem);
          return;
        }
      }
      const item = findItem();
      if (item && item.state !== 'ready') {
        item.state = 'failed';
        item.error =
          err instanceof ApiError
            ? err.toPayload()
            : {
                code: 'UNKNOWN_ERROR',
                message: err instanceof Error ? err.message : '上传失败，可重试或移除。',
                retryable: true,
              };
      }
    } finally {
      uploadAbortControllers.delete(uploadId);
      cancelledUploadIds.delete(uploadId);
    }
  }

  function enqueueQuestionFiles(
    branchId: string,
    files: readonly File[],
  ): { acceptedCount: number; rejected: RejectedCandidateFile[] } {
    const settingsStore = useSettingsStore();
    const slot = ensureQuestionSlot(branchId);
    const activeCount = countActiveUploadSlots(slot.uploads);
    const { accepted, rejected } = validateCandidateFiles(
      files,
      activeCount,
      settingsStore.harness(combo(branchId).harnessId)?.files ?? null,
    );

    if (accepted.length > 0) {
      slot.lastIdempotencyKey = null;
      slot.lastSubmissionFingerprint = null;
      slot.lastSubmissionRequest = null;
      if (branchActionError.value[branchId]) {
        branchActionError.value[branchId] = null;
      }
    }

    for (const file of accepted) {
      const uploadId = generateUuid();
      slot.uploads.push({
        uploadId,
        name: file.name,
        sizeBytes: file.size,
        state: 'queued_local',
        progress: 0,
        attachment: null,
        error: null,
        hasLocalFile: true,
        justCompleted: false,
      });

      void runThreePhaseUpload({
        targetKind: 'question',
        branchId,
        uploadId,
        file,
        getUploadsList: () => ensureQuestionSlot(branchId).uploads,
        ensureDraft: () => ensureQuestionServerDraft(branchId),
        updateDraftRevision: (rev) => {
          if (rev !== null) {
            const cur = ensureQuestionSlot(branchId);
            if (rev > cur.draftRevision) cur.draftRevision = rev;
          }
        },
        getDraftId: () => ensureQuestionSlot(branchId).draftId,
        syncServerDraftAfterAmbiguousError: async (draftId) => {
          try {
            const fresh = await getApiClient().getDraft(draftId);
            const cur = ensureQuestionSlot(branchId);
            questionDraftsByBranch.value[branchId] = mergeServerDraftIntoSlot(cur, fresh, true);
          } catch {
            // 忽略对账失败，回落 failed
          }
        },
      });
    }

    return { acceptedCount: accepted.length, rejected };
  }

  async function removeQuestionUpload(branchId: string, uploadId: string): Promise<void> {
    const slot = ensureQuestionSlot(branchId);
    const target = slot.uploads.find((u) => u.uploadId === uploadId);
    cancelledUploadIds.add(uploadId);

    const controller = uploadAbortControllers.get(uploadId);
    if (controller) {
      controller.abort();
      uploadAbortControllers.delete(uploadId);
    }
    uploadFileHandles.delete(uploadId);
    const tickTimer = completedTickTimers.get(uploadId);
    if (tickTimer) {
      clearTimeout(tickTimer);
      completedTickTimers.delete(uploadId);
    }

    slot.uploads = slot.uploads.filter((u) => u.uploadId !== uploadId);
    if (target?.attachment) {
      slot.focusAttachmentIds = slot.focusAttachmentIds.filter(
        (id) => id !== target.attachment?.attachment_id,
      );
    }
    slot.lastIdempotencyKey = null;
    slot.lastSubmissionFingerprint = null;
    slot.lastSubmissionRequest = null;

    if (slot.draftId && target && target.state !== 'queued_local') {
      try {
        const res = await getApiClient().deleteDraftUpload(slot.draftId, uploadId);
        if (res.draftRevision !== null && res.draftRevision > slot.draftRevision) {
          slot.draftRevision = res.draftRevision;
        }
      } catch (err) {
        if (!(err instanceof ApiError && err.status === 404)) {
          slot.syncError = err instanceof Error ? err.message : '移除附件失败，请刷新重试。';
        }
      }
    }
  }

  async function retryQuestionUpload(
    branchId: string,
    uploadId: string,
    replacementFile?: File,
  ): Promise<void> {
    const file = replacementFile ?? uploadFileHandles.get(uploadId);
    if (!file) return;
    await removeQuestionUpload(branchId, uploadId);
    enqueueQuestionFiles(branchId, [file]);
  }

  function toggleQuestionFocusAttachment(branchId: string, attachmentId: string): boolean {
    const slot = ensureQuestionSlot(branchId);
    const exists = slot.focusAttachmentIds.includes(attachmentId);
    if (exists) {
      slot.focusAttachmentIds = slot.focusAttachmentIds.filter((id) => id !== attachmentId);
    } else {
      slot.focusAttachmentIds = [...slot.focusAttachmentIds, attachmentId];
    }
    slot.hasUnsyncedFocus = true;
    slot.lastIdempotencyKey = null;
    slot.lastSubmissionFingerprint = null;
    slot.lastSubmissionRequest = null;
    scheduleQuestionDraftPatch(branchId, true);
    return !exists;
  }

  function addQuestionFocusAttachment(branchId: string, attachmentId: string): void {
    const slot = ensureQuestionSlot(branchId);
    if (!slot.focusAttachmentIds.includes(attachmentId)) {
      slot.focusAttachmentIds = [...slot.focusAttachmentIds, attachmentId];
      slot.hasUnsyncedFocus = true;
      slot.lastIdempotencyKey = null;
      slot.lastSubmissionFingerprint = null;
      slot.lastSubmissionRequest = null;
      scheduleQuestionDraftPatch(branchId, true);
    }
  }

  // 子分支浮层附件操作
  function enqueueChildFiles(
    files: readonly File[],
  ): { acceptedCount: number; rejected: RejectedCandidateFile[] } {
    const drawer = childDrawer.value;
    if (!drawer.parentBranchId || !drawer.anchor || drawer.status === 'preparing' || drawer.isStale) {
      return { acceptedCount: 0, rejected: [] };
    }
    const settingsStore = useSettingsStore();
    const activeCount = countActiveUploadSlots(drawer.uploads);
    const { accepted, rejected } = validateCandidateFiles(
      files,
      activeCount,
      settingsStore.harness(drawer.harnessId)?.files ?? null,
    );

    if (accepted.length > 0) {
      drawer.error = null;
      drawer.idempotencyKey = createIdempotencyKey('child');
    }

    const parentId = drawer.parentBranchId;
    for (const file of accepted) {
      const uploadId = generateUuid();
      drawer.uploads.push({
        uploadId,
        name: file.name,
        sizeBytes: file.size,
        state: 'queued_local',
        progress: 0,
        attachment: null,
        error: null,
        hasLocalFile: true,
        justCompleted: false,
      });

      void runThreePhaseUpload({
        targetKind: 'child',
        branchId: parentId,
        uploadId,
        file,
        getUploadsList: () => childDrawer.value.uploads,
        ensureDraft: () => ensureChildServerDraft(),
        updateDraftRevision: (rev) => {
          if (rev !== null && rev > childDrawer.value.draftRevision) {
            childDrawer.value.draftRevision = rev;
          }
        },
        getDraftId: () => childDrawer.value.draftId,
        syncServerDraftAfterAmbiguousError: async (draftId) => {
          try {
            const fresh = await getApiClient().getDraft(draftId);
            applyServerDraftToChildDrawer(fresh, true);
            upsertChildDraftSummary(parentId, fresh);
          } catch {
            // 忽略
          }
        },
      });
    }

    return { acceptedCount: accepted.length, rejected };
  }

  async function removeChildUpload(uploadId: string): Promise<void> {
    const drawer = childDrawer.value;
    if (drawer.status === 'preparing') return;
    const target = drawer.uploads.find((u) => u.uploadId === uploadId);
    cancelledUploadIds.add(uploadId);

    const controller = uploadAbortControllers.get(uploadId);
    if (controller) {
      controller.abort();
      uploadAbortControllers.delete(uploadId);
    }
    uploadFileHandles.delete(uploadId);
    const tickTimer = completedTickTimers.get(uploadId);
    if (tickTimer) {
      clearTimeout(tickTimer);
      completedTickTimers.delete(uploadId);
    }

    drawer.uploads = drawer.uploads.filter((u) => u.uploadId !== uploadId);
    if (target?.attachment) {
      drawer.focusAttachmentIds = drawer.focusAttachmentIds.filter(
        (id) => id !== target.attachment?.attachment_id,
      );
    }
    drawer.idempotencyKey = createIdempotencyKey('child');

    if (drawer.draftId && target && target.state !== 'queued_local') {
      try {
        const res = await getApiClient().deleteDraftUpload(drawer.draftId, uploadId);
        if (res.draftRevision !== null && res.draftRevision > drawer.draftRevision) {
          drawer.draftRevision = res.draftRevision;
        }
        if (drawer.parentBranchId) {
          const fresh = await getApiClient().getDraft(drawer.draftId).catch(() => null);
          if (fresh) upsertChildDraftSummary(drawer.parentBranchId, fresh);
        }
      } catch (err) {
        if (!(err instanceof ApiError && err.status === 404)) {
          drawer.syncError = err instanceof Error ? err.message : '移除附件失败。';
        }
      }
    }
  }

  async function retryChildUpload(uploadId: string, replacementFile?: File): Promise<void> {
    const file = replacementFile ?? uploadFileHandles.get(uploadId);
    if (!file) return;
    await removeChildUpload(uploadId);
    enqueueChildFiles([file]);
  }

  function toggleChildFocusAttachment(attachmentId: string): boolean {
    const drawer = childDrawer.value;
    if (drawer.status === 'preparing' || drawer.isStale) return false;
    const exists = drawer.focusAttachmentIds.includes(attachmentId);
    if (exists) {
      drawer.focusAttachmentIds = drawer.focusAttachmentIds.filter((id) => id !== attachmentId);
    } else {
      drawer.focusAttachmentIds = [...drawer.focusAttachmentIds, attachmentId];
    }
    drawer.hasUnsyncedFocus = true;
    drawer.idempotencyKey = createIdempotencyKey('child');
    scheduleChildDraftPatch(true);
    return !exists;
  }

  function addChildFocusAttachment(attachmentId: string): void {
    const drawer = childDrawer.value;
    if (drawer.status === 'preparing' || drawer.isStale) return;
    if (!drawer.focusAttachmentIds.includes(attachmentId)) {
      drawer.focusAttachmentIds = [...drawer.focusAttachmentIds, attachmentId];
      drawer.hasUnsyncedFocus = true;
      drawer.idempotencyKey = createIdempotencyKey('child');
      scheduleChildDraftPatch(true);
    }
  }

  // ============================================================================
  // 分支加载、历史回看与问题提交
  // ============================================================================

  async function loadBranch(
    branchId: string,
    options: { silent?: boolean; setCurrent?: boolean } = {},
  ): Promise<BranchDetail> {
    const setCurrent = options.setCurrent ?? true;
    if (setCurrent) {
      currentBranchId.value = branchId;
    }
    if (!options.silent) {
      loadingByBranch.value[branchId] = true;
    }
    try {
      const api = getApiClient();
      const valid = nextSnapshot(branchId);
      const detail = await api.getBranch(branchId);
      if (!valid()) return detail;
      branchesById.value[branchId] = detail;
      delete previewsById.value[branchId];

      const runStore = useRunStore();
      if (detail.active_run) {
        runStore.applyRunSnapshot(detail.active_run);
      }

      syncActiveSubscriptions(currentBranchId.value === branchId ? [branchId] : []);

      const usageStore = useUsageStore();
      void usageStore.fetchBranchUsage(branchId);
      // 同步拉取当前路径可用资料清单与未发送草稿（不阻塞主对话渲染）
      void loadBranchAttachments(branchId);
      void loadBranchDrafts(branchId);

      return detail;
    } finally {
      if (!options.silent) {
        delete loadingByBranch.value[branchId];
      }
    }
  }

  async function refreshBranchIfLoaded(
    branchId: string,
    request?: Promise<BranchDetail>,
  ): Promise<void> {
    if (
      !branchesById.value[branchId] &&
      currentBranchId.value !== branchId &&
      secondaryBranchId.value !== branchId
    ) {
      return;
    }
    try {
      const valid = nextSnapshot(branchId);
      const detail = await (request ?? getApiClient().getBranch(branchId));
      if (!valid()) return;
      branchesById.value[branchId] = detail;
      delete previewsById.value[branchId];
      if (detail.active_run) {
        useRunStore().applyRunSnapshot(detail.active_run);
      }
      void loadBranchAttachments(branchId);
      void loadBranchDrafts(branchId);
    } catch {
      // 已删除分支静默忽略
    }
  }

  async function openVersionView(
    versionId: string,
    highlightAnchor?: AnchorRecord,
    options: { targetPane?: JumpTargetPane } = {},
  ): Promise<VersionLookupResponse> {
    const res = await getApiClient().getVersion(versionId);
    if (!branchesById.value[res.branch_id]) {
      await loadBranch(res.branch_id, {
        silent: true,
        setCurrent: res.branch_id === currentBranchId.value,
      });
    }
    if (res.is_historical) {
      historicalViewByBranch.value[res.branch_id] = res;
      // 预拉取历史版本只读授权清单
      void loadBranchAttachments(res.branch_id, getViewMaterialsQuery(res.branch_id));
    } else {
      historicalViewByBranch.value[res.branch_id] = null;
    }
    if (highlightAnchor) {
      jumpHighlightTarget.value = {
        branchId: res.branch_id,
        versionId: res.version.id,
        anchor: highlightAnchor,
        timestamp: Date.now(),
        targetPane: options.targetPane ?? 'any',
      };
    }
    return res;
  }

  function exitHistoricalView(branchId?: string): void {
    const targetId = branchId ?? currentBranchId.value;
    if (!targetId) return;
    historicalViewByBranch.value[targetId] = null;
    degradedAnchorNotice.value = null;
    void loadBranchAttachments(targetId);
  }

  function combo(id: string) {
    const branch = branchesById.value[id],
      settings = useSettingsStore();
    const harnessId = branch?.harness_id ?? settings.activeHarnessId;
    const selection = branch?.next_model
      ? {
          model: branch.next_model,
          effort: branch.next_effort ?? (harnessId === 'opencode' ? 'default' : null),
        }
      : settings.defaultsFor(harnessId);
    return { harnessId, ...selection };
  }
  function canChooseHarness(id: string) {
    const branch = branchesById.value[id];
    return branch?.parent_branch_id === null && !branch.turns.length && !branch.active_run;
  }
  async function saveCombo(id: string, model: string, effort: string | null, harnessId?: string) {
    const branch = branchesById.value[id];
    if (!branch) return;
    const saved = await getApiClient().savePreference(id, {
      ...(harnessId ? { harness_id: harnessId } : {}),
      model,
      effort,
      preference_revision: branch.preference_revision ?? 1,
    });
    const current = branchesById.value[id];
    if (current && (current.preference_revision ?? 0) < saved.preference_revision) {
      if (saved.harness_id && current.harness_id !== saved.harness_id) {
        current.harness_id = saved.harness_id;
        const usage = useUsageStore();
        usage.removeBranchContext([id]);
        void usage.fetchBranchUsage(id);
      }
      const slot = ensureQuestionSlot(id);
      slot.lastSubmissionRequest = null;
      slot.lastSubmissionFingerprint = null;
      slot.lastIdempotencyKey = null;
      Object.assign(current, {
        next_model: saved.model,
        next_effort: saved.effort,
        preference_revision: saved.preference_revision,
      });
    }
    clearModelRecoveryBanner();
  }
  async function cancelPreparation() {
    if (childDrawer.value.requestId)
      await getApiClient().cancelPreparation(childDrawer.value.requestId);
  }
  async function submitQuestion(branchId: string): Promise<void> {
    const branch = branchesById.value[branchId];
    if (!branch) return;
    const runStore = useRunStore();
    const slot = ensureQuestionSlot(branchId);
    const question = slot.question.trim();
    if (!question) return;

    branchActionError.value[branchId] = null;
    modelRecoveryBanner.value = null;

    // 若上一次提交因网络响应丢失失败且用户未修改任何输入，直接沿用原幂等键与原请求体安全重放
    // （避免对服务端可能已消费删除的草稿再次发起 GET /drafts 导致误报 404）
    let reqBody =
      slot.lastIdempotencyKey && slot.lastSubmissionRequest ? slot.lastSubmissionRequest : null;
    let idempotencyKey = reqBody ? slot.lastIdempotencyKey! : null;

    if (!reqBody || !idempotencyKey) {
      // 提交前先完成待同步草稿，并核对最新 draft_revision 与就绪附件清单
      let draftPayload:
        | {
            draft_id: string;
            draft_revision: number;
            attachment_ids: string[];
            focus_attachment_ids: string[];
          }
        | undefined;

      if (slot.draftId || slot.uploads.length > 0 || slot.focusAttachmentIds.length > 0) {
        await flushQuestionDraftSync(branchId);
        const syncedSlot = ensureQuestionSlot(branchId);
        if (syncedSlot.draftId) {
          try {
            const freshDraft = await getApiClient().getDraft(syncedSlot.draftId);
            const merged = mergeServerDraftIntoSlot(syncedSlot, freshDraft, false);
            questionDraftsByBranch.value[branchId] = merged;

            // 检查是否存在未就绪或失败项
            if (merged.uploads.some((u) => u.state !== 'ready')) {
              throw new ApiError(409, {
                code: 'ATTACHMENT_NOT_READY',
                message: '仍有附件未上传就绪或上传失败，请等待完成或先处理失败项。',
                retryable: false,
              });
            }

            const readyAttachmentIds = merged.uploads
              .map((u) => u.attachment?.attachment_id)
              .filter((id): id is string => Boolean(id));

            draftPayload = {
              draft_id: merged.draftId!,
              draft_revision: merged.draftRevision,
              attachment_ids: readyAttachmentIds,
              focus_attachment_ids: [...merged.focusAttachmentIds],
            };
          } catch (err) {
            if (err instanceof ApiError) {
              branchActionError.value[branchId] = err.toPayload();
            }
            throw err;
          }
        }
      }

      reqBody = {
        question,
        ...(canChooseHarness(branchId) ? { harness_id: combo(branchId).harnessId } : {}),
        tip_version_id: branch.current_tip_version_id,
        model: combo(branchId).model,
        effort: combo(branchId).effort,
        response_verbosity: getQuestionVerbosity(branchId),
        ...(draftPayload ?? {}),
      };

      const fingerprint = JSON.stringify({
        ...reqBody,
        focus_attachment_ids: reqBody.focus_attachment_ids
          ? [...reqBody.focus_attachment_ids].sort()
          : undefined,
      });

      const currentSlot = ensureQuestionSlot(branchId);
      idempotencyKey =
        currentSlot.lastIdempotencyKey && currentSlot.lastSubmissionFingerprint === fingerprint
          ? currentSlot.lastIdempotencyKey
          : createIdempotencyKey('q');
      currentSlot.lastIdempotencyKey = idempotencyKey;
      currentSlot.lastSubmissionFingerprint = fingerprint;
      currentSlot.lastSubmissionRequest = reqBody;
    }

    const currentSlot = ensureQuestionSlot(branchId);

    try {
      const accepted = await getApiClient().submitQuestion(branchId, reqBody, idempotencyKey);
      if (reqBody.harness_id) {
        useSettingsStore().globalSettings.last_root_harness_id = reqBody.harness_id;
      }

      // 提交成功：草稿已消费，清空普通草稿槽并释放本地文件句柄
      for (const up of currentSlot.uploads) {
        uploadFileHandles.delete(up.uploadId);
      }
      questionDraftsByBranch.value[branchId] = createEmptyQuestionDraftSlot(branchId);
      draftByBranch.value[branchId] = '';

      await loadBranch(branchId, { silent: true, setCurrent: branchId === currentBranchId.value });
      await runStore.registerNewRun(accepted.run_id);
      syncActiveSubscriptions([branchId]);
    } catch (err) {
      const apiErr = err instanceof ApiError ? err : null;
      if (apiErr) {
        refreshOnDenied(apiErr);
        branchActionError.value[branchId] = apiErr.toPayload();
        // 明确业务失败（非网络响应丢失）刷新幂等键供下次修正后重试
        if (apiErr.code !== 'NETWORK_ERROR') {
          const s = ensureQuestionSlot(branchId);
          s.lastIdempotencyKey = null;
          s.lastSubmissionFingerprint = null;
          s.lastSubmissionRequest = null;
        }
        if (apiErr.code === 'HISTORICAL_VERSION_READ_ONLY' || apiErr.code === 'HARNESS_MISMATCH') {
          await loadBranch(branchId, {
            silent: true,
            setCurrent: branchId === currentBranchId.value,
          });
        } else if (
          (apiErr.code === 'DRAFT_CONFLICT' ||
            apiErr.code === 'ATTACHMENT_NOT_READY' ||
            apiErr.code === 'DRAFT_LOCKED') &&
          currentSlot.draftId
        ) {
          const fresh = await getApiClient().getDraft(currentSlot.draftId).catch(() => null);
          if (fresh) {
            questionDraftsByBranch.value[branchId] = mergeServerDraftIntoSlot(
              ensureQuestionSlot(branchId),
              fresh,
              true,
            );
          }
        } else if (needsModelRecovery(apiErr.code)) {
          modelRecoveryBanner.value = {
            branchId,
            code: apiErr.code,
            message: apiErr.message,
            source: 'composer',
          };
        }
      }
      throw err;
    }
  }

  async function regenerateTurn(
    branchId: string,
    messageId: string,
    answerVersionId: string,
    override?: {
      model: string | null;
      effort: string | null;
      responseVerbosity?: ResponseVerbosity;
    },
  ): Promise<void> {
    const settingsStore = useSettingsStore();
    const runStore = useRunStore();
    branchActionError.value[branchId] = null;

    const model = override ? override.model : combo(branchId).model;
    const effort = override ? override.effort : combo(branchId).effort;
    const responseVerbosity =
      override?.responseVerbosity ?? settingsStore.globalSettings.response_verbosity;

    try {
      const accepted = await getApiClient().regenerateMessage(
        messageId,
        {
          answer_version_id: answerVersionId,
          model,
          effort,
          response_verbosity: responseVerbosity,
        },
        createIdempotencyKey('regen'),
      );
      await loadBranch(branchId, { silent: true, setCurrent: branchId === currentBranchId.value });
      await runStore.registerNewRun(accepted.run_id);
    } catch (err) {
      const apiErr = err instanceof ApiError ? err : null;
      if (apiErr) {
        refreshOnDenied(apiErr);
        branchActionError.value[branchId] = apiErr.toPayload();
        if (
          apiErr.code === 'HAS_DESCENDANT_ANCHOR' ||
          apiErr.code === 'HISTORICAL_VERSION_READ_ONLY'
        ) {
          await loadBranch(branchId, {
            silent: true,
            setCurrent: branchId === currentBranchId.value,
          });
        } else if (needsModelRecovery(apiErr.code)) {
          modelRecoveryBanner.value = {
            branchId,
            code: apiErr.code,
            message: apiErr.message,
            source: 'composer',
          };
        }
      }
      throw err;
    }
  }

  async function retryRun(branchId: string, runId: string): Promise<void> {
    const runStore = useRunStore();
    if (retryingByBranch.value[branchId] || runStore.getActiveRunForBranch(branchId)) return;
    retryingByBranch.value[branchId] = true;
    branchActionError.value[branchId] = null;
    try {
      const accepted = await getApiClient().retryRun(runId, createIdempotencyKey('retry'));
      await loadBranch(branchId, { silent: true, setCurrent: branchId === currentBranchId.value });
      await runStore.registerNewRun(accepted.run_id);
    } catch (err) {
      const apiErr = err instanceof ApiError ? err : null;
      if (apiErr) {
        refreshOnDenied(apiErr);
        branchActionError.value[branchId] = apiErr.toPayload();
        if (apiErr.code === 'HISTORICAL_VERSION_READ_ONLY' || apiErr.code === 'BRANCH_BUSY') {
          await refreshBranchIfLoaded(branchId);
        } else if (needsModelRecovery(apiErr.code)) {
          modelRecoveryBanner.value = {
            branchId,
            code: apiErr.code,
            message: apiErr.message,
            source: 'composer',
          };
        }
      }
      throw err;
    } finally {
      delete retryingByBranch.value[branchId];
    }
  }

  // ============================================================================
  // 两种来源共用浮层。仅打开不建草稿，关闭与取消均清理草稿，准备失败留在浮层内重试。
  // ============================================================================

  function openChildDrawer(
    parentBranchId: string,
    anchor: AnchorInput,
    anchorRect?: { top: number; left: number; width: number; height: number } | null,
  ): void {
    clearPollTimer();
    const settingsStore = useSettingsStore();
    activeSelection.value = null;

    // 仅恢复同一来源正在准备的请求，未提交的草稿不自动恢复
    const scopeKey = buildChildDraftScopeKey(parentBranchId, anchor);
    const existing = (childDraftsByParent.value[parentBranchId] ?? []).find(
      (d) =>
        d.kind === 'child' &&
        d.anchor !== null &&
        d.preparing_request_id !== null &&
        buildChildDraftScopeKey(parentBranchId, d.anchor) === scopeKey,
    );

    if (existing) {
      openChildDrawerFromSavedDraft(existing, anchorRect ?? null);
      return;
    }

    childDrawer.value = {
      open: true,
      harnessId: combo(parentBranchId).harnessId,
      parentBranchId,
      anchor,
      anchorRect: anchorRect ? { ...anchorRect } : null,
      draftId: null,
      draftRevision: 0,
      title: '',
      question: '',
      model: combo(parentBranchId).model,
      effort: combo(parentBranchId).effort,
      responseVerbosity: settingsStore.globalSettings.response_verbosity,
      focusAttachmentIds: [],
      uploads: [],
      isStale: false,
      hasUnsyncedText: false,
      hasUnsyncedFocus: false,
      syncError: null,
      idempotencyKey: createIdempotencyKey('child'),
      requestId: null,
      status: 'idle',
      stageMessage: '',
      error: null,
    };

    // 仅在文件能力启用时预拉取该分叉点可继承的资料清单（fork_version_id，排除父分支后续轮次）
    if (settingsStore.harness(childDrawer.value.harnessId)?.files?.enabled) {
      void loadBranchAttachments(parentBranchId, { fork_version_id: anchor.message_version_id });
    }
  }

  function openChildDrawerFromSavedDraft(
    draft: DraftRecord,
    anchorRect?: { top: number; left: number; width: number; height: number } | null,
  ): void {
    clearPollTimer();
    const settingsStore = useSettingsStore();
    const parent = combo(draft.branch_id);
    const harnessId = draft.harness_id ?? parent.harnessId;
    activeSelection.value = null;

    childDrawer.value = {
      open: true,
      harnessId,
      parentBranchId: draft.branch_id,
      anchor: draft.anchor ? { ...draft.anchor } : null,
      anchorRect: anchorRect ? { ...anchorRect } : null,
      draftId: draft.draft_id,
      draftRevision: draft.draft_revision,
      title: draft.title,
      question: draft.question,
      model: draft.model ?? parent.model,
      effort: draft.model !== null ? (draft.effort ?? (harnessId === 'opencode' ? 'default' : null)) : parent.effort,
      responseVerbosity: settingsStore.globalSettings.response_verbosity,
      focusAttachmentIds: [...draft.focus_attachment_ids],
      uploads: draft.uploads.map((u) => mapServerUploadToClient(u)),
      isStale: draft.is_stale,
      hasUnsyncedText: false,
      hasUnsyncedFocus: false,
      syncError: null,
      idempotencyKey: createIdempotencyKey('child'),
      requestId: draft.preparing_request_id,
      status: draft.preparing_request_id ? 'preparing' : 'idle',
      stageMessage: draft.preparing_request_id ? '正在继续查询分支准备进度…' : '',
      error: null,
    };

    void loadBranchAttachments(draft.branch_id, { draft_id: draft.draft_id });
    if (draft.preparing_request_id) {
      void pollChildPreparingRequest();
    }
  }

  function updateChildDrawerField(
    patch: Partial<Pick<ChildDrawerState, 'title' | 'question' | 'model' | 'effort' | 'harnessId'>>,
  ): void {
    if (childDrawer.value.status === 'preparing' || childDrawer.value.isStale) return;
    const contentChanged =
      (patch.harnessId !== undefined && patch.harnessId !== childDrawer.value.harnessId) ||
      (patch.title !== undefined && patch.title !== childDrawer.value.title) ||
      (patch.question !== undefined && patch.question !== childDrawer.value.question) ||
      (patch.model !== undefined && patch.model !== childDrawer.value.model) ||
      (patch.effort !== undefined && patch.effort !== childDrawer.value.effort);

    childDrawer.value = {
      ...childDrawer.value,
      ...patch,
      hasUnsyncedText: contentChanged ? true : childDrawer.value.hasUnsyncedText,
      syncError: contentChanged ? null : childDrawer.value.syncError,
      error: contentChanged ? null : childDrawer.value.error,
      idempotencyKey: contentChanged ? createIdempotencyKey('child') : childDrawer.value.idempotencyKey,
    };

    if (contentChanged) {
      const immediate = patch.model !== undefined || patch.effort !== undefined;
      scheduleChildDraftPatch(immediate);
    }
  }

  function setChildDrawerHarness(id: string): void {
    const drawer = childDrawer.value;
    if (drawer.status === 'preparing' || drawer.isStale || drawer.harnessId === id) return;
    if (!useSettingsStore().availableHarnessIds.includes(id)) return;
    updateChildDrawerField({ harnessId: id, ...useSettingsStore().defaultsFor(id) });
  }

  function setChildDrawerVerbosity(verbosity: ResponseVerbosity): void {
    if (childDrawer.value.status === 'preparing' || childDrawer.value.isStale) return;
    if (childDrawer.value.responseVerbosity === verbosity) return;
    childDrawer.value.responseVerbosity = verbosity;
    childDrawer.value.idempotencyKey = createIdempotencyKey('child');
  }

  /**
   * 内部重置子分支浮层（不保留未同步草稿）
   */
  function closeChildDrawer(force = false): void {
    if (!force && childDrawer.value.status === 'preparing') return;
    const timerKey = 'child:active';
    const existingTimer = draftDebounceTimers.get(timerKey);
    if (existingTimer) {
      clearTimeout(existingTimer);
      draftDebounceTimers.delete(timerKey);
    }
    clearPollTimer();
    childDrawer.value = createEmptyDrawer();
  }

  /**
   * 关闭按钮 / Esc / 取消 / 丢弃草稿：停止待保存操作、取消全部上传、DELETE 清理草稿
   */
  async function cancelChildDrawerDraft(): Promise<boolean> {
    const drawer = childDrawer.value;
    if (drawer.status === 'preparing') return false;

    const timerKey = 'child:active';
    const existingTimer = draftDebounceTimers.get(timerKey);
    if (existingTimer) {
      clearTimeout(existingTimer);
      draftDebounceTimers.delete(timerKey);
    }

    for (const up of drawer.uploads) {
      cancelledUploadIds.add(up.uploadId);
      const ctrl = uploadAbortControllers.get(up.uploadId);
      if (ctrl) {
        ctrl.abort();
        uploadAbortControllers.delete(up.uploadId);
      }
      uploadFileHandles.delete(up.uploadId);
    }

    let draftId = drawer.draftId;
    let draftRevision = drawer.draftRevision;
    const parentId = drawer.parentBranchId;

    // 若草稿创建请求恰在途，等待其完成后一并清理，避免遗留孤立草稿
    if (!draftId && parentId && drawer.anchor) {
      const pendingCreate = draftCreatePromises.get(
        `c:${buildChildDraftScopeKey(parentId, drawer.anchor)}`,
      );
      if (pendingCreate) {
        try {
          const created = await pendingCreate;
          if (created) {
            draftId = created.draft_id;
            draftRevision = created.draft_revision;
          }
        } catch {
          // 创建失败则无需服务端删除
        }
      }
    }

    if (draftId && parentId) {
      try {
        await getApiClient().deleteDraft(draftId, draftRevision);
        removeChildDraftSummary(parentId, draftId);
      } catch (err) {
        if (err instanceof ApiError && err.code === 'DRAFT_CONFLICT') {
          try {
            const fresh = await getApiClient().getDraft(draftId);
            await getApiClient().deleteDraft(draftId, fresh.draft_revision);
            removeChildDraftSummary(parentId, draftId);
          } catch (inner) {
            if (!(inner instanceof ApiError && inner.status === 404)) {
              childDrawer.value.syncError =
                inner instanceof Error ? inner.message : '清理子分支草稿失败，请重试。';
              return false;
            }
            removeChildDraftSummary(parentId, draftId);
          }
        } else if (!(err instanceof ApiError && err.status === 404)) {
          childDrawer.value.syncError =
            err instanceof Error ? err.message : '清理子分支草稿失败，请重试。';
          return false;
        } else {
          removeChildDraftSummary(parentId, draftId);
        }
      }
    }

    clearPollTimer();
    childDrawer.value = createEmptyDrawer();
    return true;
  }

  async function discardSavedChildDraft(parentBranchId: string, draft: DraftRecord): Promise<void> {
    try {
      await getApiClient().deleteDraft(draft.draft_id, draft.draft_revision);
      removeChildDraftSummary(parentBranchId, draft.draft_id);
      if (childDrawer.value.draftId === draft.draft_id) {
        clearPollTimer();
        childDrawer.value = createEmptyDrawer();
      }
    } catch (err) {
      if (err instanceof ApiError && err.code === 'DRAFT_CONFLICT') {
        const fresh = await getApiClient().getDraft(draft.draft_id);
        await getApiClient().deleteDraft(draft.draft_id, fresh.draft_revision);
        removeChildDraftSummary(parentBranchId, draft.draft_id);
        return;
      }
      if (err instanceof ApiError && err.status === 404) {
        removeChildDraftSummary(parentBranchId, draft.draft_id);
        return;
      }
      throw err;
    }
  }

  function clearPollTimer(): void {
    if (pollTimer) {
      clearTimeout(pollTimer);
      pollTimer = null;
    }
  }

  function pollChildPreparingRequest(): Promise<{
    treeId: string;
    branchId: string;
    runId: string | null;
  } | null> {
    const treeStore = useTreeStore();
    const runStore = useRunStore();
    const parentId = childDrawer.value.parentBranchId;
    const parentBranch = parentId ? branchesById.value[parentId] : null;
    const treeId = parentBranch?.tree_id ?? treeStore.currentTreeId;

    return new Promise((resolve) => {
      const poll = async () => {
        const reqId = childDrawer.value.requestId;
        if (!reqId) {
          resolve(null);
          return;
        }
        try {
          const statusRes = await getApiClient().getRequest(reqId);
          if (childDrawer.value.requestId !== reqId) {
            resolve(null);
            return;
          }
          childDrawer.value.compression = statusRes.compression;
          if (statusRes.status === 'preparing') {
            childDrawer.value.stageMessage = statusRes.stage_message || '正在整理上下文并创建分支…';
            pollTimer = setTimeout(poll, 220);
            return;
          }
          if (statusRes.status === 'ready' && statusRes.branch_id) {
            const targetTreeId = statusRes.tree_id ?? treeId ?? '';
            if (targetTreeId) {
              await treeStore.loadTree(targetTreeId);
            }
            if (parentId) {
              if (childDrawer.value.draftId) {
                removeChildDraftSummary(parentId, childDrawer.value.draftId);
              }
              await refreshBranchIfLoaded(parentId);
            }
            if (statusRes.run_id) {
              await runStore.registerNewRun(statusRes.run_id).catch(() => undefined);
            }
            const result = {
              treeId: targetTreeId,
              branchId: statusRes.branch_id,
              runId: statusRes.run_id ?? null,
            };
            for (const up of childDrawer.value.uploads) {
              uploadFileHandles.delete(up.uploadId);
            }
            closeChildDrawer(true);
            resolve(result);
            return;
          }
          // failed：解冻保留草稿与附件，刷新服务端解锁后的 draft_revision
          childDrawer.value.status = 'failed';
          childDrawer.value.requestId = null;
          childDrawer.value.stageMessage = '';
          childDrawer.value.error = statusRes.error ?? {
            code: 'SUMMARY_FAILED',
            message: '分支准备失败，已保留草稿，可重试。',
            retryable: true,
          };
          childDrawer.value.idempotencyKey = createIdempotencyKey('child');
          if (childDrawer.value.draftId) {
            const fresh = await getApiClient()
              .getDraft(childDrawer.value.draftId)
              .catch(() => null);
            if (fresh) {
              applyServerDraftToChildDrawer(fresh, true);
              if (parentId) upsertChildDraftSummary(parentId, fresh);
            }
          }
          if (statusRes.error?.code === 'HISTORICAL_VERSION_READ_ONLY' && parentId) {
            await loadBranch(parentId, {
              silent: true,
              setCurrent: parentId === currentBranchId.value,
            });
          }
          resolve(null);
        } catch (err) {
          childDrawer.value.status = 'failed';
          childDrawer.value.stageMessage = '';
          childDrawer.value.error =
            err instanceof ApiError
              ? err.toPayload()
              : {
                  code: 'NETWORK_ERROR',
                  message: '查询准备进度失败，可点击重试继续确认。',
                  retryable: true,
                };
          resolve(null);
        }
      };
      pollTimer = setTimeout(poll, 160);
    });
  }

  async function submitChildDrawer(): Promise<{
    treeId: string;
    branchId: string;
    runId: string | null;
  } | null> {
    const drawer = childDrawer.value;
    if (drawer.status === 'preparing' || drawer.isStale) return null;
    if (!drawer.parentBranchId || !drawer.anchor) return null;
    const question = drawer.question.trim();
    if (!question) return null;

    const treeStore = useTreeStore();
    const parentBranch = branchesById.value[drawer.parentBranchId];
    const treeId = parentBranch?.tree_id ?? treeStore.currentTreeId;
    const revision =
      (treeId ? treeStore.treeDetailsById[treeId]?.revision : null) ?? parentBranch?.revision ?? 1;

    // 提交前先同步子草稿并核对最终 draft_revision 与就绪附件
    let draftPayload:
      | {
          draft_id: string;
          draft_revision: number;
          attachment_ids: string[];
          focus_attachment_ids: string[];
        }
      | undefined;

    if (drawer.draftId || drawer.uploads.length > 0 || drawer.focusAttachmentIds.length > 0) {
      await flushChildDraftSync();
      if (childDrawer.value.draftId) {
        try {
          const fresh = await getApiClient().getDraft(childDrawer.value.draftId);
          applyServerDraftToChildDrawer(fresh, false);
          if (childDrawer.value.uploads.some((u) => u.state !== 'ready')) {
            throw new ApiError(409, {
              code: 'ATTACHMENT_NOT_READY',
              message: '仍有附件未就绪或上传失败，请等待完成或先处理后再创建分支。',
              retryable: false,
            });
          }
          const readyIds = childDrawer.value.uploads
            .map((u) => u.attachment?.attachment_id)
            .filter((id): id is string => Boolean(id));
          draftPayload = {
            draft_id: childDrawer.value.draftId,
            draft_revision: childDrawer.value.draftRevision,
            attachment_ids: readyIds,
            focus_attachment_ids: [...childDrawer.value.focusAttachmentIds],
          };
        } catch (err) {
          childDrawer.value.status = 'failed';
          childDrawer.value.error =
            err instanceof ApiError
              ? err.toPayload()
              : {
                  code: 'UNKNOWN_ERROR',
                  message: err instanceof Error ? err.message : '核对子草稿失败。',
                  retryable: true,
                };
          return null;
        }
      }
    }

    if (!childDrawer.value.idempotencyKey) {
      childDrawer.value.idempotencyKey = createIdempotencyKey('child');
    }

    childDrawer.value.error = null;
    childDrawer.value.status = 'preparing';
    childDrawer.value.stageMessage = '正在整理上下文并创建分支…';

    try {
      const accepted = await getApiClient().createChildBranch(
        childDrawer.value.parentBranchId!,
        {
          revision,
          harness_id: childDrawer.value.harnessId,
          title: childDrawer.value.title.trim(),
          anchor: childDrawer.value.anchor!,
          question,
          model: childDrawer.value.model,
          effort: childDrawer.value.effort,
          response_verbosity: childDrawer.value.responseVerbosity,
          ...(draftPayload ?? {}),
        },
        childDrawer.value.idempotencyKey,
      );
      childDrawer.value.requestId = accepted.request_id;
    } catch (err) {
      childDrawer.value.status = 'failed';
      childDrawer.value.stageMessage = '';
      if (err instanceof ApiError) {
        refreshOnDenied(err);
        childDrawer.value.error = err.toPayload();
        if (err.code === 'REVISION_CONFLICT' && treeId) {
          await treeStore.loadTree(treeId);
          childDrawer.value.idempotencyKey = createIdempotencyKey('child');
        } else if (
          (err.code === 'DRAFT_CONFLICT' ||
            err.code === 'DRAFT_LOCKED' ||
            err.code === 'ATTACHMENT_NOT_READY') &&
          childDrawer.value.draftId
        ) {
          const fresh = await getApiClient().getDraft(childDrawer.value.draftId).catch(() => null);
          if (fresh) applyServerDraftToChildDrawer(fresh, true);
        } else if (err.code === 'HISTORICAL_VERSION_READ_ONLY' && childDrawer.value.parentBranchId) {
          await loadBranch(childDrawer.value.parentBranchId, {
            silent: true,
            setCurrent: childDrawer.value.parentBranchId === currentBranchId.value,
          });
        } else if (needsModelRecovery(err.code)) {
          modelRecoveryBanner.value = {
            branchId: childDrawer.value.parentBranchId!,
            code: err.code,
            message: err.message,
            source: 'drawer',
          };
        }
      } else {
        childDrawer.value.error = {
          code: 'UNKNOWN_ERROR',
          message: '创建子分支请求失败，请重试。',
          retryable: true,
        };
      }
      return null;
    }

    return pollChildPreparingRequest();
  }

  function removeDeletedBranches(branchIds: string[]): void {
    const deletedSet = new Set(branchIds);
    for (const id of branchIds) {
      scopeEpoch.set(id, (scopeEpoch.get(id) ?? 0) + 1);
      nextSnapshot(id);
      inflightPreviewRequests.delete(id);
      const slot = questionDraftsByBranch.value[id];
      if (slot) {
        for (const up of slot.uploads) {
          cancelledUploadIds.add(up.uploadId);
          uploadAbortControllers.get(up.uploadId)?.abort();
          uploadAbortControllers.delete(up.uploadId);
          uploadFileHandles.delete(up.uploadId);
        }
      }
      const timer = draftDebounceTimers.get(`q:${id}`);
      if (timer) {
        clearTimeout(timer);
        draftDebounceTimers.delete(`q:${id}`);
      }
      delete branchesById.value[id];
      delete previewsById.value[id];
      delete previewLoadingById.value[id];
      delete loadingByBranch.value[id];
      delete retryingByBranch.value[id];
      delete draftByBranch.value[id];
      delete questionDraftsByBranch.value[id];
      delete questionVerbosityByBranch.value[id];
      delete childDraftsByParent.value[id];
      delete scrollTopByBranch.value[id];
      delete historicalViewByBranch.value[id];
      delete branchActionError.value[id];
      invalidateMaterialsForBranch(id);
      if (secondaryBranchId.value === id) {
        secondaryBranchId.value = null;
      }
      if (childDrawer.value.parentBranchId === id) {
        closeChildDrawer(true);
      }
    }
    if (activeAttachmentPreview.value && deletedSet.has(activeAttachmentPreview.value.branchId)) {
      activeAttachmentPreview.value = null;
    }
    if (activeAttachmentViewer.value && deletedSet.has(activeAttachmentViewer.value.branchId)) {
      activeAttachmentViewer.value = null;
      revokeAllObjectUrls();
    }
  }

  function resetAll(): void {
    clearPollTimer();
    for (const ctrl of uploadAbortControllers.values()) {
      ctrl.abort();
    }
    uploadAbortControllers.clear();
    uploadFileHandles.clear();
    cancelledUploadIds.clear();
    for (const t of completedTickTimers.values()) clearTimeout(t);
    completedTickTimers.clear();
    for (const t of draftDebounceTimers.values()) clearTimeout(t);
    draftDebounceTimers.clear();
    draftCreatePromises.clear();
    draftPatchQueues.clear();
    revokeAllObjectUrls();

    branchesById.value = {};
    previewsById.value = {};
    previewLoadingById.value = {};
    inflightPreviewRequests.clear();
    currentBranchId.value = null;
    secondaryBranchId.value = null;
    loadingByBranch.value = {};
    retryingByBranch.value = {};
    draftByBranch.value = {};
    questionDraftsByBranch.value = {};
    questionVerbosityByBranch.value = {};
    childDraftsByParent.value = {};
    materialsByKey.value = {};
    materialsLoadingByKey.value = {};
    materialsReqSeq.clear();
    activeComposerPane.value = 'current';
    questionHighlightTarget.value = null;
    activeAttachmentPreview.value = null;
    activeAttachmentViewer.value = null;
    scrollTopByBranch.value = {};
    historicalViewByBranch.value = {};
    jumpHighlightTarget.value = null;
    degradedAnchorNotice.value = null;
    activeSelection.value = null;
    childDrawer.value = createEmptyDrawer();
    modelRecoveryBanner.value = null;
    branchActionError.value = {};
  }

  return {
    branchesById,
    previewsById,
    previewLoadingById,
    currentBranchId,
    secondaryBranchId,
    loadingByBranch,
    retryingByBranch,
    isLoadingBranch,
    draftByBranch,
    questionDraftsByBranch,
    childDraftsByParent,
    materialsByKey,
    materialsLoadingByKey,
    activeComposerPane,
    questionHighlightTarget,
    activeAttachmentPreview,
    activeAttachmentViewer,
    scrollTopByBranch,
    historicalViewByBranch,
    jumpHighlightTarget,
    degradedAnchorNotice,
    activeSelection,
    childDrawer,
    modelRecoveryBanner,
    branchActionError,
    currentBranch,
    currentHistoricalView,
    isViewingHistorical,
    isBranchLoading,
    isPreviewLoading,
    getOrProjectPreview,
    fetchBranchPreview,
    invalidatePreview,
    setSecondaryBranch,
    syncActiveSubscriptions,
    getQuestionDraft,
    getQuestionVerbosity,
    setQuestionVerbosity,
    getChildDraftsForParent,
    getDraft,
    setDraft,
    setScrollTop,
    getScrollTop,
    hasSavedScrollTop,
    setActiveSelection,
    clearActiveSelection,
    setActiveComposerPane,
    setQuestionHighlight,
    clearQuestionHighlight,
    clearModelRecoveryBanner,
    clearDegradedAnchorNotice,
    setDegradedAnchorNotice,
    clearJumpHighlight,
    trackObjectUrl,
    revokeObjectUrl,
    revokeAllObjectUrls,
    openAttachmentPreview,
    closeAttachmentPreview,
    openAttachmentViewer,
    closeAttachmentViewer,
    fetchAttachmentBlob,
    getViewMaterialsQuery,
    getCachedMaterials,
    isMaterialsLoading,
    loadBranchAttachments,
    invalidateMaterialsForBranch,
    loadBranchDrafts,
    flushQuestionDraftSync,
    flushChildDraftSync,
    enqueueQuestionFiles,
    removeQuestionUpload,
    retryQuestionUpload,
    toggleQuestionFocusAttachment,
    addQuestionFocusAttachment,
    enqueueChildFiles,
    removeChildUpload,
    retryChildUpload,
    toggleChildFocusAttachment,
    addChildFocusAttachment,
    loadBranch,
    refreshBranchIfLoaded,
    openVersionView,
    exitHistoricalView,
    combo,
    saveCombo,
    canChooseHarness,
    cancelPreparation,
    submitQuestion,
    regenerateTurn,
    retryRun,
    openChildDrawer,
    openChildDrawerFromSavedDraft,
    updateChildDrawerField,
    setChildDrawerHarness,
    setChildDrawerVerbosity,
    closeChildDrawer,
    cancelChildDrawerDraft,
    discardSavedChildDraft,
    submitChildDrawer,
    removeDeletedBranches,
    resetAll,
  };
});
