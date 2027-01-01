import { rebase, sameSpans, submission, type PathSpan } from '@/lib/pathSpans';
import type { MessagePosition } from '@/lib/messagePosition';
import { machineActive } from '@/remote/scope';
import { getActivePinia } from 'pinia';
import { interruptedRead, recoverRead } from '@/lib/readRecovery';
import { shareReads } from '@/lib/inflight';
import { useDevicePreferences } from '@/lib/devicePreferences';
import { useBranchSync } from '@/composables/useBranchSync';
import { useVersionView } from '@/composables/useVersionView';
import { hasPreviewEnds, turnCount } from '@/engine/branchSync';
import { reloadLibrary } from '@/lib/workspaceAccess';
import { useSessionOpening } from '@/composables/useSessionOpening';
import { useQuestionDraftSync } from '@/composables/useQuestionDraftSync';
import { useSwitchHistory } from '@/composables/useSwitchHistory';
import { useQuestionQueue } from '@/composables/useQuestionQueue';
import type { QuestionEdit, QueueCommand, QueueItem } from '@/types/api';
import { useHarnessSwitch } from '@/composables/useHarnessSwitch';
import { useChildDrafts } from '@/composables/useChildDrafts';
import { computed, ref } from 'vue';
import { defineStore } from 'pinia';
import { ApiError } from '@/api/errors';
import type { AttachmentContentResult } from '@/api/http';
import { useBranchCommands } from '@/composables/useBranchCommands';
import { getApiClient } from '@/api/transport';
import { type RejectedCandidateFile, validateCandidateFiles } from '@/engine/attachmentRules';
import {
  type ActiveAttachmentPreview,
  type ActiveAttachmentViewer,
  type ClientUploadItem,
  type DraftTarget,
  type QuestionDraftSlot,
  type QuestionHighlightTarget,
  buildMaterialsCacheKey,
  countActiveUploadSlots,
  createEmptyQuestionDraftSlot,
  hasQuestionContent,
  mapServerUploadToClient,
} from '@/lib/attachmentHelpers';
import { projectBranchPreview } from '@/lib/branchPreview';
import { pushToast } from '@/lib/toast';
import { generateUuid } from '@/lib/utils';
import type {
  AnchorInput,
  SelectionAnchor,
  AnchorRecord,
  ApiErrorCode,
  ApiErrorPayload,
  AttachmentContextQuery,
  BranchAttachmentsResponse,
  BranchDetail,
  BranchPreview,
  DraftRecord,
  ResponseVerbosity,
  SubmitQuestionRequest,
  VersionLookupResponse,
} from '@/types/api';
import type { WsBranchUnreadEvent } from '@/types/ws';
import { useProjectStore } from './project';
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
  anchor: SelectionAnchor;
  editingQuote?: boolean;
  sideOnly?: boolean;
  rect: { top: number; left: number; width: number; height: number };
}

export type JumpTargetPane = 'any' | 'primary' | 'parent';

export interface JumpHighlightTarget {
  branchId: string;
  versionId: string;
  anchor: AnchorInput | AnchorRecord;
  timestamp: number;
  targetPane?: JumpTargetPane;
}

export function needsModelRecovery(code: ApiErrorCode): boolean {
  return [
    'MODEL_UNAVAILABLE',
    'CATALOG_UNAVAILABLE',
    'UNSUPPORTED_EFFORT',
    'OPENCODE_CHANGED',
    'OPENCODE_AUTH',
    'OPENCODE_ACCESS',
    'OPENCODE_UNAVAILABLE',
    'OPENCODE_EMPTY',
  ].includes(code);
}

export interface ModelRecoveryBanner {
  branchId: string;
  code: ApiErrorCode;
  message: string;
  source: 'composer';
}

function isDraftUnsupportedError(err: unknown): boolean {
  return err instanceof ApiError && (err.status === 404 || err.status === 405);
}

export const useBranchStore = defineStore('branch', () => {
  const pinia=getActivePinia();
  const activeMachine=machineActive(pinia);
  const referenceDrafts = ref<Record<string, import('@/types/api').SessionCandidate[]>>({});
  function sessionCandidates(peers?: { library: string; machine: string }[]) {
    return getApiClient(pinia).sessionCandidates(peers);
  }
  function sessionReferences(id: string) {
    return getApiClient(pinia).sessionReferences(id);
  }
  function revokeReference(id: string, reference: string) {
    return getApiClient(pinia).revokeReference(id, reference);
  }
function refreshOnDenied(error: ApiError) {
  if (error.code === 'PERMISSION_DENIED') {
    void useSettingsStore(pinia)
      .refreshCapabilities()
      .catch(() => {});
  }
}

  const device = useDevicePreferences(pinia);
  let lifetime = 0;
  function guard() {
    const epoch = lifetime;
    return () => epoch === lifetime && device.live();
  }
  // An archive/delete can be undone before old fetches return. Invalidate their generation.
  const scopeEpoch = new Map<string, number>();
  const snapshotSeq = new Map<string, number>();
  const snapshots = new Map<string, { key: string; work: Promise<BranchDetail> }>();
  const loadErrors = ref<Record<string, string>>({});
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
  const inflightPreviewRequests = new Map<string, Promise<BranchPreview | null>>();
  const isLoadingBranch = computed<boolean>(() =>
    Boolean(currentBranchId.value && loadingByBranch.value[currentBranchId.value]),
  );

  // 文本草稿兼容视图与结构化草稿槽（普通草稿按 branchId 严格隔离，双层左右天然独立）
  const draftByBranch = ref<Record<string, string>>({});
  const questionDraftsByBranch = ref<Record<string, QuestionDraftSlot>>({});
  const composerSelections = ref<Record<string, DraftTarget>>({});
  const questionVerbosityByBranch = ref<Record<string, ResponseVerbosity>>({});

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

  const scrollPositions = ref<Record<string, MessagePosition>>({});
  const historicalViewByBranch = ref<Record<string, VersionLookupResponse | null>>({});
  const jumpHighlightTarget = ref<JumpHighlightTarget | null>(null);
  const degradedAnchorNotice = ref<{
    branchId: string;
    versionId: string;
    anchor: AnchorRecord;
  } | null>(null);
  const activeSelection = ref<SelectionDraft | null>(null);

  const modelRecoveryBanner = ref<ModelRecoveryBanner | null>(null);
  const branchActionError = ref<Record<string, ApiErrorPayload | null>>({});

  // 非响应式运行句柄（绝不写入 localStorage）

  const uploadFileHandles = new Map<string, File>();
  const uploadAbortControllers = new Map<string, AbortController>();
  const cancelledUploadIds = new Set<string>();
  const completedTickTimers = new Map<string, ReturnType<typeof setTimeout>>();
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
    if (!device.live()) return createEmptyQuestionDraftSlot(branchId);
    let slot = questionDraftsByBranch.value[branchId];
    if (!slot) {
      slot = createEmptyQuestionDraftSlot(branchId);
      if (draftByBranch.value[branchId]) {
        slot.question = draftByBranch.value[branchId];
      }
      questionDraftsByBranch.value[branchId] = slot;
    }
    return questionDraftsByBranch.value[branchId];
  }

  function getQuestionDraft(branchId: string): QuestionDraftSlot {
    return ensureQuestionSlot(branchId);
  }

  function getQuestionVerbosity(branchId: string): ResponseVerbosity {
    const override = questionVerbosityByBranch.value[branchId];
    if (override) return override;
    return useSettingsStore(pinia).globalSettings.response_verbosity;
  }

  function setQuestionVerbosity(branchId: string, verbosity: ResponseVerbosity): void {
    if (submittingByBranch.value[branchId] !== 'sending')
      questionVerbosityByBranch.value[branchId] = verbosity;
  }

  function getDraft(branchId: string): string {
    return questionDraftsByBranch.value[branchId]?.question ?? draftByBranch.value[branchId] ?? '';
  }

  function setDraft(branchId: string, text: string, spans?: PathSpan[]): void {
    if (!device.live()) return;
    if (submittingByBranch.value[branchId] === 'sending') return;
    const slot = ensureQuestionSlot(branchId);
    const next = spans ?? rebase(slot.question, text, slot.path_spans);
    const changed = slot.question !== text || !sameSpans(slot.path_spans, next);
    slot.path_spans = next;
    slot.question = text;
    draftByBranch.value[branchId] = text;
    if (changed) {
      slot.hasUnsyncedText = true;
      if (slot.conflict === undefined) slot.syncError = null;
      if (branchActionError.value[branchId]) {
        branchActionError.value[branchId] = null;
      }
      scheduleQuestionDraftPatch(branchId);
    }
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
    guidanceItemId?: string,
  ): void {
    // 来源定位请求优先于来源划词定位
    jumpHighlightTarget.value = null;
    questionHighlightTarget.value = {
      branchId,
      messageId,
      versionId: versionId ?? null,
      guidanceItemId,
      timestamp: Date.now(),
    };
  }

  function clearQuestionHighlight(): void {
    questionHighlightTarget.value = null;
  }

  function clearModelRecoveryBanner(id: string): void {
    const banner = modelRecoveryBanner.value;
    if (banner?.branchId !== id) return;
    if (branchActionError.value[id]?.code === banner.code) branchActionError.value[id] = null;
    modelRecoveryBanner.value = null;
  }

  function clearDegradedAnchorNotice(): void {
    degradedAnchorNotice.value = null;
  }

  function setDegradedAnchorNotice(
    branchId: string,
    versionId: string,
    anchor: AnchorRecord,
  ): void {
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
    if (!device.live()) {
      revokeObjectUrl(url);
      return '';
    }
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
    download = false,
  ): Promise<AttachmentContentResult> {
    const valid = guard();
    const epoch = scopeEpoch.get(branchId);
    const api = getApiClient(pinia);
    return recoverRead(
      () => api.getAttachmentContent(branchId, attachmentId, query, signal, download),
      () => !!signal && !signal.aborted && valid() && epoch === scopeEpoch.get(branchId),
    );
  }

  // 只有已确认的真实首末轮可投影。不能给旧正文贴上较新的树版本号。
  function getOrProjectPreview(branchId: string): BranchPreview | null {
    const detail = branchesById.value[branchId];
    const cached = previewsById.value[branchId];
    const treeId = detail?.tree_id ?? cached?.tree_id;
    if (!treeId) return null;
    const revision = useTreeStore(pinia).treeDetailsById[treeId]?.revision ?? 0;
    if (
      detail &&
      detail.revision >= Math.max(revision, cached?.revision ?? 0) &&
      hasPreviewEnds(detail)
    ) {
      return projectBranchPreview(detail, useRunStore(pinia).getActiveRunForBranch(branchId));
    }
    return cached && cached.revision >= revision ? cached : null;
  }

  function invalidatePreview(branchId: string): void {
    delete previewsById.value[branchId];
  }

  async function fetchBranchPreview(
    branchId: string,
    options?: { force?: boolean },
  ): Promise<BranchPreview | null> {
    const valid = guard();
    if (!valid()) return null;
    if (!options?.force) {
      const cached = getOrProjectPreview(branchId);
      if (cached) return cached;
    }
    const existing = inflightPreviewRequests.get(branchId);
    if (existing) return existing;

    previewLoadingById.value[branchId] = true;
    const epoch = scopeEpoch.get(branchId);
    const req = getApiClient(pinia)
      .getBranchPreview(branchId, !useProjectStore(pinia).branchSync)
      .then((preview) => {
        if (!valid()) return null;
        const treeStore = useTreeStore(pinia);
        if (
          epoch !== scopeEpoch.get(branchId) ||
          treeStore.getBranchById(branchId)?.tree_id !== preview.tree_id ||
          preview.branch_id !== branchId ||
          preview.revision < (treeStore.treeDetailsById[preview.tree_id]?.revision ?? 0)
        ) {
          return null;
        }
        previewsById.value[branchId] = preview;
        return preview;
      })
      .catch(() => null)
      .finally(() => {
        if (!valid() || epoch !== scopeEpoch.get(branchId)) return;
        inflightPreviewRequests.delete(branchId);
        previewLoadingById.value[branchId] = false;
      });

    inflightPreviewRequests.set(branchId, req);
    return req;
  }

  function syncActiveSubscriptions(extraBranchIds: string[] = []) {
    const runStore = useRunStore(pinia);
    const treeStore = useTreeStore(pinia);
    const activeInTree = treeStore.getActiveBranchIdsInCurrentTree();
    const ids: string[] = [];
    if (currentBranchId.value) ids.push(currentBranchId.value);
    if (secondaryBranchId.value) ids.push(secondaryBranchId.value);
    ids.push(...activeInTree, ...Object.keys(runStore.activeRunIdByBranch), ...extraBranchIds);
    return runStore.syncSubscriptions(ids);
  }

  const localReadVersion = ref<Record<string, number>>({});
  const viewMounted = ref(false);
  const readingObscured = ref(false);
  const pendingReadMarks = new Map<string, number>();
  const inflightReadMarks = new Set<string>();

  function setViewMounted(mounted: boolean): void {
    viewMounted.value = mounted;
    if (mounted) syncVisibleReadState();
  }

  function setReadingObscured(obscured: boolean): void {
    readingObscured.value = obscured;
    if (!obscured) syncVisibleReadState();
  }

  function isActivelyViewed(branchId: string): boolean {
    if (!activeMachine.value || !branchId || !viewMounted.value || readingObscured.value) return false;
    const isPrimary =
      currentBranchId.value === branchId &&
      !openings.activeSession.value &&
      !children.api.childSession.value;
    const isSecondary = secondaryBranchId.value === branchId;
    if (!isPrimary && !isSecondary) return false;
    if (historicalViewByBranch.value[branchId]?.is_historical) return false;
    return true;
  }

  function isVisiblyViewing(branchId: string): boolean {
    if (typeof document !== 'undefined' && document.visibilityState !== 'visible') return false;
    return isActivelyViewed(branchId);
  }

  function localRead(branchId: string): number {
    return localReadVersion.value[branchId] ?? 0;
  }

  function markBranchRead(branchId: string, eventVersion: number): void {
    if (!activeMachine.value || !device.live() || !branchId || eventVersion <= 0) return;
    const prev = localReadVersion.value[branchId] ?? 0;
    if (eventVersion > prev) {
      localReadVersion.value[branchId] = eventVersion;
    }
    const prevPending = pendingReadMarks.get(branchId) ?? 0;
    if (eventVersion > prevPending) {
      pendingReadMarks.set(branchId, eventVersion);
    }
    const detail = branchesById.value[branchId];
    if (detail && (detail.event_version ?? 0) <= eventVersion) {
      detail.unread = null;
    }
    useTreeStore(pinia).clearLocalBranchUnread(branchId, eventVersion);
    void flushReadMark(branchId);
  }

  async function flushReadMark(branchId: string): Promise<void> {
    if (inflightReadMarks.has(branchId)) return;
    const target = pendingReadMarks.get(branchId);
    if (!target || !device.live()) return;
    inflightReadMarks.add(branchId);
    const epoch = scopeEpoch.get(branchId) ?? 0;
    try {
      const res = await getApiClient(pinia).markBranchRead(branchId, target);
      if (!device.live() || (scopeEpoch.get(branchId) ?? 0) !== epoch) return;
      if (pendingReadMarks.get(branchId) === target) {
        pendingReadMarks.delete(branchId);
      }
      const detail = branchesById.value[branchId];
      if (detail && res.event_version >= (detail.event_version ?? 0)) {
        detail.event_version = res.event_version;
        detail.unread = res.unread;
      }
      if (res.unread && res.event_version > target && isVisiblyViewing(branchId)) {
        markBranchRead(branchId, res.event_version);
      }
    } catch {
      // 后台静默保留，等待重连或页面重新可见时自动补发。
    } finally {
      inflightReadMarks.delete(branchId);
      if (pendingReadMarks.has(branchId) && (pendingReadMarks.get(branchId) ?? 0) > target) {
        void flushReadMark(branchId);
      }
    }
  }

  function flushPendingReadMarks(): void {
    if (!device.live()) return;
    for (const branchId of [...pendingReadMarks.keys()]) {
      void flushReadMark(branchId);
    }
  }

  function visibleBranchIds(): string[] {
    const panes = new Set([currentBranchId.value, secondaryBranchId.value]);
    return [...panes].filter((id): id is string => !!id && isVisiblyViewing(id));
  }

  function syncVisibleReadState(): void {
    const treeStore = useTreeStore(pinia);
    for (const bid of visibleBranchIds()) {
      const summary = treeStore.getBranchById(bid);
      const detail = branchesById.value[bid];
      const eventVersion = Math.max(summary?.event_version ?? 0, detail?.event_version ?? 0);
      const hasUnread = Boolean(summary?.unread || detail?.unread);
      if (hasUnread && eventVersion > localRead(bid)) {
        markBranchRead(bid, eventVersion);
      }
    }
  }

  function applyBranchUnread(event: WsBranchUnreadEvent): void {
    const detail = branchesById.value[event.branch_id];
    if (!detail) return;
    const prevVer = detail.event_version ?? 0;
    if (event.event_version > prevVer || (event.event_version === 0 && event.unread === null)) {
      detail.event_version = event.event_version;
      detail.unread = event.unread;
    } else if (event.event_version === prevVer && event.unread === null) {
      detail.unread = null;
    }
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
    if (view.version.guidance?.length && view.version.run_id)
      return { run_id: view.version.run_id };
    // 未完成的回答只有预分配 ID。回看时用原问题版本读取该轮资料。
    return { version_id: view.version.answer_files?.length ? view.version.id : view.question_files?.question_version_id ?? view.version.id };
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

  const materialReads = shareReads<BranchAttachmentsResponse | null>();
  function loadBranchAttachments(
    branchId: string,
    query?: AttachmentContextQuery,
  ) {
    const key = buildMaterialsCacheKey(branchId, query);
    const detail = branchesById.value[branchId];
    const epoch = JSON.stringify([
      lifetime, scopeEpoch.get(branchId), useProjectStore(pinia).readKey(),
      detail?.revision, detail?.current_tip_version_id, questionDraftsByBranch.value[branchId]?.draftRevision,
    ]);
    return materialReads(key, epoch, () => readMaterials(branchId, key, query));
  }

  async function readMaterials(branchId: string, key: string, query?: AttachmentContextQuery) {
    const valid = guard();
    if (!valid()) return null;
    const seq = (materialsReqSeq.get(key) ?? 0) + 1;
    materialsReqSeq.set(key, seq);
    materialsLoadingByKey.value[key] = true;
    try {
      const res = await recoverRead(
        () => getApiClient(pinia).getBranchAttachments(branchId, query),
        () =>
          valid() &&
          materialsReqSeq.get(key) === seq &&
          (currentBranchId.value === branchId || secondaryBranchId.value === branchId),
      );
      if (!valid() || materialsReqSeq.get(key) !== seq) return null;
      materialsByKey.value[key] = res;
      return res;
    } catch (err) {
      if (isDraftUnsupportedError(err)) {
        return null;
      }
      return null;
    } finally {
      if (valid() && materialsReqSeq.get(key) === seq) {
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

  const actions = useBranchCommands({
    detail: (id) => branchesById.value[id],
    blocked: (id) =>
      !!switches.switching.value[id] ||
      !!historicalViewByBranch.value[id]?.is_historical ||
      versions.versionBusy(id) ||
      !!useRunStore(pinia).knownDeletedBranchIds[id],
    async refresh(id) {
      const read = loadBranch(id, { setCurrent: false, silent: true, afterWrite: true });
      // A later subscription/terminal snapshot owns this branch. Let it settle
      // before scheduling another read for an accepted submission.
      try {
        const detail = await read;
        return snapshots.get(id)?.work ?? detail;
      } catch (error) {
        const latest = snapshots.get(id);
        if (latest) return latest.work;
        throw error;
      }
    },
    refreshDraft: (id) => { void loadBranchDrafts(id, true); },
    accepted: acceptQuestion,
    reject: rejectCommand,
    subscribe: syncActiveSubscriptions,
  });
  const { submittingByBranch, retryingByBranch } = actions;
  const switches = useHarnessSwitch(submittingByBranch, refreshBranchIfLoaded, () => device.live());
  const queuedVisits = new Map<string, number>();
  const pendingQueue = ref<Record<string, { question: string; path_spans?: PathSpan[]; revision: number }>>({});
  const queueFollow = new Map<string, () => boolean>();
  function setQueueFollow(id: string, check?: () => boolean) {
    if (check) queueFollow.set(id, check);
    else queueFollow.delete(id);
  }
  const queue = useQuestionQueue(
    () => device.live(),
    (event) => {
      const id = event.branch_id;
      const child = event.moved_to_branch_id;
      const visit = queuedVisits.get(event.item_id!);
      const treeId = branchesById.value[id]?.tree_id;
      if (!child || !treeId || visit === undefined) return;
      queuedVisits.delete(event.item_id!);
      const canFollow = () =>
        visit === switches.visit.value &&
        queueFollow.get(id)?.() &&
        !historicalViewByBranch.value[id]?.is_historical &&
        !hasNewInput(id);
      if (!canFollow()) return;
      void useTreeStore(pinia)
        .loadTree(treeId, true)
        .then((tree) => {
          if (canFollow() && tree.branches.some((x) => x.id === child && x.parent_branch_id === id))
            switches.created.value = { parent: id, branchId: child, treeId, visit };
        })
        .catch(() => {});
    },
  );

  const dictating = ref(new Set<string>());
  function hasNewInput(id: string) {
    const slot = questionDraftsByBranch.value[id];
    return (
      dictating.value.has(id) ||
      Boolean(
        slot &&
        (slot.question ||
          slot.uploads.length ||
          slot.focusAttachmentIds.length ||
          slot.hasUnsyncedText ||
          slot.hasUnsyncedFocus ||
          slot.target ||
          slot.conflict !== undefined),
      ) ||
      submittingByBranch.value[id] === 'sending'
    );
  }

  async function cancelQueuePreparation(branch: string, request: string) {
    if (!device.live() || historicalViewByBranch.value[branch]?.is_historical) return;
    try {
      await getApiClient(pinia).cancelPreparation(request);
    } finally {
      if (device.live()) await queue.refresh(branch);
    }
  }

  async function changeQueue(id: string, cmd: QueueCommand, item?: QueueItem) {
    if (!device.live() || historicalViewByBranch.value[id]?.is_historical || queue.busy.value[id])
      return;
    if (cmd.action === 'restore' && hasNewInput(id)) return;
    const result = await queue.commit(id, cmd);
    if (result?.item_id && cmd.action !== 'steer') queuedVisits.delete(result.item_id);
    if (result?.draft_id && item) {
      await loadBranchDrafts(id, true);
      if (questionDraftsByBranch.value[id]?.draftId === result.draft_id) {
        setQuestionVerbosity(id, item.response_verbosity);
        const branch = branchesById.value[id];
        if (branch?.harness_id === item.harness_id) {
          branch.next_model = item.model;
          branch.next_effort = item.effort;
        }
      }
    }
    if (result) void refreshBranchIfLoaded(id);
  }
  const draftSync = useQuestionDraftSync(
    questionDraftsByBranch,
    draftByBranch,
    ensureQuestionSlot,
    (id, drafts) => children.refreshSources(id, drafts),
    (id) => submittingByBranch.value[id] === 'sending',
  );
  const {
    loadBranchDrafts,
    ensureQuestionServerDraft,
    scheduleQuestionDraftPatch,
    flushQuestionDraftSync,
  } = draftSync;

  // ============================================================================
  // 三阶段分文件上传、取消、重试与文件引用切换（普通草稿 & 子草稿共用核心流程）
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
    uploadId: string;
    file: File;
    getUploadsList: () => ClientUploadItem[];
    ensureDraft: () => Promise<DraftRecord | null>;
    updateDraftRevision?: (rev: number | null) => void;
    getDraftId: () => string | null;
    syncServerDraftAfterAmbiguousError: (draftId: string) => Promise<void>;
  }): Promise<void> {
    const valid = guard();
    if (!valid()) return;
    const { uploadId, file } = params;
    const findItem = () => params.getUploadsList().find((u) => u.uploadId === uploadId);

    uploadFileHandles.set(uploadId, file);
    const controller = new AbortController();
    uploadAbortControllers.set(uploadId, controller);

    try {
      const draft = await params.ensureDraft();
      if (!valid()) return;
      if (!draft) {
        const item = findItem();
        if (item) {
          item.state = 'failed';
          item.error = {
            code: 'UNSUPPORTED_FILE_TYPE',
            message: '当前环境暂不支持上传附件。',
            retryable: false,
          };
        }
        return;
      }

      if (cancelledUploadIds.has(uploadId)) {
        return;
      }

      // 阶段 1：PUT /drafts/{draft_id}/uploads/{upload_id} 预留名额
      const reserved = await getApiClient(pinia).reserveDraftUpload(draft.draft_id, uploadId, {
        name: file.name,
        size_bytes: file.size,
      });
      if (!valid()) return;
      params.updateDraftRevision?.(reserved.draftRevision);

      // 预留请求返回前用户已点击取消：立刻补发 DELETE 释放占位
      if (cancelledUploadIds.has(uploadId)) {
        try {
          const delRes = await getApiClient(pinia).deleteDraftUpload(draft.draft_id, uploadId);
          if (valid()) params.updateDraftRevision?.(delRes.draftRevision);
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

      const uploaded = await getApiClient(pinia).uploadDraftContent(draft.draft_id, uploadId, file, {
        signal: controller.signal,
        onProgress: (loaded, total) => {
          if (!valid()) return;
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
      if (!valid()) return;
      params.updateDraftRevision?.(uploaded.draftRevision);

      if (cancelledUploadIds.has(uploadId)) {
        try {
          const delRes = await getApiClient(pinia).deleteDraftUpload(draft.draft_id, uploadId);
          if (valid()) params.updateDraftRevision?.(delRes.draftRevision);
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
      }
    } catch (err) {
      if (!valid() || cancelledUploadIds.has(uploadId)) {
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
        if (!valid()) return;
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

  function questionFilesLocked(branchId: string) {
    if (!device.live()) return true;
    const read = draftSync.draftReads.value[branchId];
    return (
      submittingByBranch.value[branchId] === 'sending' ||
      (!!read && read.status !== 'ready') ||
      questionDraftsByBranch.value[branchId]?.conflict !== undefined
    );
  }

  function enqueueQuestionFiles(
    branchId: string,
    files: readonly File[],
  ): { acceptedCount: number; rejected: RejectedCandidateFile[] } {
    if (questionFilesLocked(branchId)) return { acceptedCount: 0, rejected: [] };
    const settingsStore = useSettingsStore(pinia);
    const slot = ensureQuestionSlot(branchId);
    const live = () => questionDraftsByBranch.value[branchId] === slot;
    const activeCount = countActiveUploadSlots(slot.uploads);
    const { accepted, rejected } = validateCandidateFiles(
      files,
      activeCount,
      settingsStore.harness(slot.target?.harnessId ?? combo(branchId).harnessId)?.files ?? null,
    );

    if (accepted.length > 0) {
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
        uploadId,
        file,
        getUploadsList: () => (live() ? slot.uploads : []),
        ensureDraft: async () => {
          if (slot.target || slot.savedTarget) {
            slot.hasUnsyncedText = true;
            await flushQuestionDraftSync(branchId);
            if (!live() || slot.hasUnsyncedText || slot.conflict !== undefined)
              throw new Error(slot.syncError || '请等待草稿保存');
          }
          return ensureQuestionServerDraft(branchId);
        },
        updateDraftRevision: (rev) => {
          if (live() && rev !== null && rev > slot.draftRevision) slot.draftRevision = rev;
        },
        getDraftId: () => (live() ? slot.draftId : null),
        syncServerDraftAfterAmbiguousError: async (draftId) => {
          try {
            const fresh = await getApiClient(pinia).getDraft(draftId);
            draftSync.reconcile(slot, fresh);
          } catch {
            // 忽略对账失败，回落 failed
          }
        },
      });
    }

    return { acceptedCount: accepted.length, rejected };
  }

  async function removeQuestionUpload(branchId: string, uploadId: string): Promise<void> {
    if (questionFilesLocked(branchId)) return;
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

    if (!hasQuestionContent(slot) && (slot.target || slot.savedTarget)) {
      slot.hasUnsyncedText = true;
      scheduleQuestionDraftPatch(branchId);
    }
    if (slot.draftId && target && target.state !== 'queued_local') {
      try {
        const res = await getApiClient(pinia).deleteDraftUpload(slot.draftId, uploadId);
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
    const slot = questionDraftsByBranch.value[branchId];
    await removeQuestionUpload(branchId, uploadId);
    if (slot && questionDraftsByBranch.value[branchId] === slot)
      enqueueQuestionFiles(branchId, [file]);
  }

  function toggleQuestionFocusAttachment(branchId: string, attachmentId: string): boolean {
    if (questionFilesLocked(branchId)) return false;
    const slot = ensureQuestionSlot(branchId);
    const exists = slot.focusAttachmentIds.includes(attachmentId);
    if (exists) {
      slot.focusAttachmentIds = slot.focusAttachmentIds.filter((id) => id !== attachmentId);
    } else {
      slot.focusAttachmentIds = [...slot.focusAttachmentIds, attachmentId];
    }
    slot.hasUnsyncedFocus = true;
    scheduleQuestionDraftPatch(branchId, true);
    return !exists;
  }

  function addQuestionFocusAttachment(branchId: string, attachmentId: string): void {
    if (questionFilesLocked(branchId)) return;
    const slot = ensureQuestionSlot(branchId);
    if (!slot.focusAttachmentIds.includes(attachmentId)) {
      slot.focusAttachmentIds = [...slot.focusAttachmentIds, attachmentId];
      slot.hasUnsyncedFocus = true;
      scheduleQuestionDraftPatch(branchId, true);
    }
  }

  const children = useChildDrafts({
    combo,
    loadMaterials: loadBranchAttachments,
    refresh: refreshBranchIfLoaded,
    onActivate() {
      clearActiveSelection();
      activeComposerPane.value = 'current';
      closeAttachmentPreview();
      closeAttachmentViewer();
    },
    release: releaseUpload,
  });

  function releaseUpload(id: string) {
    const controller = uploadAbortControllers.get(id);
    if (controller) {
      cancelledUploadIds.add(id);
      controller.abort();
    }
    uploadFileHandles.delete(id);
    clearTimeout(completedTickTimers.get(id));
    completedTickTimers.delete(id);
  }

  function enqueueChildFiles(
    files: readonly File[],
    session = children.api.childSession.value,
  ): { acceptedCount: number; rejected: RejectedCandidateFile[] } {
    if (!session || !children.live(session) || !children.editable(session) || session.conflict) {
      return { acceptedCount: 0, rejected: [] };
    }
    const settingsStore = useSettingsStore(pinia);
    const activeCount = countActiveUploadSlots(session.uploads);
    const { accepted, rejected } = validateCandidateFiles(
      files,
      activeCount,
      settingsStore.harness(session.harnessId)?.files ?? null,
    );

    for (const file of accepted) {
      const uploadId = generateUuid();
      session.uploads.push({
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
        uploadId,
        file,
        getUploadsList: () => session.uploads,
        ensureDraft: () => children.ensureUploadDraft(session),
        // A revision header alone cannot prove another tab didn't edit text in between.
        getDraftId: () => session.draftId,
        syncServerDraftAfterAmbiguousError: async (draftId) => {
          const draft = await getApiClient(pinia)
            .getDraft(draftId)
            .catch(() => null);
          const remote = draft?.uploads.find((u) => u.upload_id === uploadId);
          const local = session.uploads.find((u) => u.uploadId === uploadId);
          if (remote && local) Object.assign(local, mapServerUploadToClient(remote, local));
        },
      });
    }
    if (accepted.length) children.change(session, true);
    return { acceptedCount: accepted.length, rejected };
  }

  async function removeChildUpload(uploadId: string) {
    const s = children.api.childSession.value;
    if (!s || !children.editable(s) || s.conflict) return;
    const target = s.uploads.find((u) => u.uploadId === uploadId);
    if (!target) return;
    releaseUpload(uploadId);
    s.uploads = s.uploads.filter((u) => u !== target);
    s.focusAttachmentIds = s.focusAttachmentIds.filter(
      (id) => id !== target.attachment?.attachment_id,
    );
    await children.serialize(s, async () => {
      if (!s.draftId || target.state === 'queued_local') return;
      try {
        await getApiClient(pinia).deleteDraftUpload(s.draftId, uploadId);
        await children.verify(s, target.attachment?.attachment_id);
      } catch (e) {
        if (e instanceof ApiError && e.status === 404) return;
        s.uploads.push(target);
        throw e;
      }
    });
    if (children.live(s) && !s.syncError) children.change(s, true);
  }

  async function retryChildUpload(uploadId: string, replacementFile?: File) {
    const s = children.api.childSession.value;
    const file = replacementFile ?? uploadFileHandles.get(uploadId);
    if (!s || !file) return;
    await removeChildUpload(uploadId);
    if (children.live(s) && !s.uploads.some((u) => u.uploadId === uploadId)) enqueueChildFiles([file], s);
  }

  // ============================================================================
  // 分支加载、历史回看与问题提交
  // ============================================================================

  const versions = useVersionView({
    current: () => currentBranchId.value,
    detail: (id) => branchesById.value[id],
    load: (id) => loadBranch(id, { silent: true, setCurrent: false }),
    locate: (id, at) => pages.read(id, { mode: 'locate', at }),
    show(id, view, focus) {
      historicalViewByBranch.value[id] = view;
      if (focus) pages.reading.value[id] = focus;
      activeSelection.value = null;
      void loadBranchAttachments(id, getViewMaterialsQuery(id));
    },
    highlight(branchId, versionId, anchor, targetPane) {
      jumpHighlightTarget.value = {
        branchId,
        versionId,
        anchor,
        targetPane,
        timestamp: Date.now(),
      };
    },
    failed: readFailure,
  });
  const pages = useBranchSync({ publish, failed: readFailure, clearHistory: versions.clear });

  // At most one explicit destination can be waiting on its directory checks.
  // Its promises are private until the confirmed view consumes them once.
  function prepare(id: string, tree: string) {
    const projects = useProjectStore(pinia);
    if (!projects.libraryId || !projects.branchSync || snapshots.has(id)) return;
    const controller = new AbortController();
    const page = pages.prepare(id, controller.signal);
    if (!page) return;
    const slot = questionDraftsByBranch.value[id];
    const revision = slot?.draftRevision;
    const seq = snapshotSeq.get(id);
    const key = projects.readKey();
    const drafts = getApiClient(pinia).listBranchDrafts(id, controller.signal);
    void drafts.catch(() => {});
    return {
      id, tree, controller, page,
      valid: () => projects.branchSync && key === projects.readKey() && snapshotSeq.get(id) === seq,
      drafts: () => slot === questionDraftsByBranch.value[id] && slot?.draftRevision === revision
        ? drafts : undefined,
    };
  }
  let destination: ReturnType<typeof prepare>;
  function discardNavigation() {
    destination?.controller.abort();
    destination = undefined;
  }
  function prepareNavigation(id: string, tree: string) {
    discardNavigation();
    destination = prepare(id, tree);
  }

  function readFailure(id: string, error: unknown, targeted: boolean) {
    if (!(error instanceof ApiError)) return;
    if (error.code === 'LIBRARY_CHANGED') {
      reloadLibrary(pinia);
      return;
    }
    if (targeted && error.code === 'NOT_FOUND') {
      // Missing target does not imply a missing branch. Check the branch separately.
      void refreshBranchIfLoaded(id);
      return;
    }
    if (
      error.status === 403 ||
      ['NOT_FOUND', 'PENDING_DELETE', 'PROJECT_ARCHIVED'].includes(error.code)
    ) {
      useProjectStore(pinia).invalidate();
      useRunStore(pinia).markBranchesDeleted([id]);
      removeDeletedBranches([id]);
    }
  }

  const inherited = useSwitchHistory(branchesById, readFailure);

  function publish(detail: BranchDetail, reset = false) {
    const id = detail.id;
    const prior = branchesById.value[id];
    if (prior && prior.revision > detail.revision) return prior;
    if (prior && (prior.preference_revision ?? 0) > (detail.preference_revision ?? 0)) {
      // A preference write can finish while the read is being transferred.
      Object.assign(detail, {
        harness_id: prior.harness_id,
        next_model: prior.next_model,
        next_effort: prior.next_effort,
        preference_revision: prior.preference_revision,
      });
    }
    if (
      reset ||
      prior?.revision !== detail.revision ||
      prior?.current_tip_version_id !== detail.current_tip_version_id ||
      prior?.active_run?.run_id !== detail.active_run?.run_id
    ) {
      versions.invalidate(id);
    }
    inherited.seed(detail);
    branchesById.value[id] = detail;
    delete previewsById.value[id];
    if (detail.active_run) useRunStore(pinia).applyRunSnapshot(detail.active_run);
    queue.observe(id, detail);
    return detail;
  }

  function readBranch(
    branchId: string,
    request?: Promise<BranchDetail>,
    fresh = false,
    replace = false,
    tree?: string,
  ) {
    const projects = useProjectStore(pinia);
    const key = projects.readKey();
    const pending = snapshots.get(branchId);
    const staged = !fresh && tree && destination?.id === branchId &&
      destination.tree === tree && destination.valid() ? destination : undefined;
    if (destination?.id === branchId) {
      if (staged) destination = undefined;
      else discardNavigation();
    }
    if (!request && !fresh && pending?.key === key) return pending.work;
    const valid = nextSnapshot(branchId);
    const incremental = projects.branchSync;
    const library = projects.libraryId;
    delete loadErrors.value[branchId];
    const read = incremental
      ? pages.read(branchId, { mode: 'tail' }, {
          boundary: fresh, replace, tree, prepared: staged?.page,
        })
      : (request ?? getApiClient(pinia).getBranch(branchId)).then(detail => ({ detail, draftsEmpty: false }));
    const work = read
      .then(({ detail, draftsEmpty }) => {
        if (!valid() || projects.libraryId !== library || projects.branchSync !== incremental)
          return detail;
        if (detail.id !== branchId) throw new Error('对话加载异常，请重新加载');
        if (!incremental) publish(detail);
        actions.restore(branchId);
        void switches.run(detail);
        const shown = historicalViewByBranch.value[branchId];
        if (shown?.is_historical) versions.revalidate(branchId, shown);
        // Never reuse an older draft read across a write or subscription boundary.
        void loadBranchDrafts(branchId, true, staged?.drafts(), draftsEmpty).then(read => {
          const lock = read.questionDraft?.preparing_request_id;
          if (lock && read.status === 'ready' && valid()) void switches.run(detail, undefined, lock);
        });
        return branchesById.value[branchId] ?? detail;
      })
      .catch((error) => {
        if (
          valid() &&
          projects.libraryId === library &&
          projects.branchSync === incremental &&
          !interruptedRead(error)
        ) {
          if (!incremental) readFailure(branchId, error, false);
          if (valid())
            loadErrors.value[branchId] = error instanceof Error ? error.message : '读取对话失败';
        }
        throw error;
      })
      .finally(() => {
        if (!valid()) return;
        delete loadingByBranch.value[branchId];
        snapshots.delete(branchId);
      });
    snapshots.set(branchId, { key, work });
    return work;
  }

  async function syncSubscription(id: string, replace: boolean) {
    const projects = useProjectStore(pinia);
    const library = projects.libraryId;
    const epoch = scopeEpoch.get(id);
    if (id === currentBranchId.value || id === secondaryBranchId.value) {
      return (await readBranch(id, undefined, true, replace)).active_run;
    }
    try {
      const result = await getApiClient(pinia).getBranchActivity(id);
      if (
        scopeEpoch.get(id) !== epoch ||
        !projects.branchSync ||
        projects.libraryId !== library ||
        result.library_id !== library ||
        result.branch_id !== id ||
        (result.active_run && result.active_run.branch_id !== id)
      ) {
        throw new Error('同步状态已过期，请刷新重试');
      }
      return result.active_run;
    } catch (error) {
      if (scopeEpoch.get(id) === epoch && projects.libraryId === library)
        readFailure(id, error, false);
      throw error;
    }
  }

  async function loadBranch(
    branchId: string,
    options: { silent?: boolean; setCurrent?: boolean; fresh?: boolean; afterWrite?: boolean; tree?: string } = {},
  ): Promise<BranchDetail> {
    if (options.setCurrent ?? true) currentBranchId.value = branchId;
    if (!options.silent) loadingByBranch.value[branchId] = true;
    const pending = !options.fresh && snapshots.get(branchId)?.key === useProjectStore(pinia).readKey();
    const detail = await readBranch(
      branchId,
      undefined,
      options.fresh || options.afterWrite,
      options.fresh,
      options.tree,
    );
    if (branchesById.value[branchId]) {
      const added = syncActiveSubscriptions();
      // A live subscription acknowledgement will refresh usage independently.
      if ((detail.harness_id) && !pending && (!added.includes(branchId) || useRunStore(pinia).wsState !== 'connected')) {
        void useUsageStore(pinia).fetchBranchUsage(branchId, options.fresh || options.afterWrite);
      }
    }
    return detail;
  }

  async function refreshBranchIfLoaded(branchId: string, request?: Promise<BranchDetail>) {
    if (
      useProjectStore(pinia).branchSync &&
      branchId !== currentBranchId.value &&
      branchId !== secondaryBranchId.value
    ) {
      invalidatePreview(branchId);
      return;
    }
    if (
      !branchesById.value[branchId] &&
      currentBranchId.value !== branchId &&
      secondaryBranchId.value !== branchId
    )
      return;
    try {
      await readBranch(branchId, request, true);
    } catch {
      // Keep the previous snapshot visible. Subscription reads handle their
      // own failures before processing queued events.
    }
  }

  function exitHistoricalView(branchId?: string): void {
    const targetId = branchId ?? currentBranchId.value;
    if (!targetId) return;
    versions.cancel(targetId);
    historicalViewByBranch.value[targetId] = null;
    degradedAnchorNotice.value = null;
  }

  function combo(id: string) {
    const branch = branchesById.value[id],
      settings = useSettingsStore(pinia);
    // The empty UI value represents a pending (null) root, never a registered ID.
    const harnessId = branch?.harness_id ?? '';
    // Legacy native requests remain replayable, but new turns need a Curio model.
    if (branch?.next_model === '@native' || branch?.next_model?.startsWith('@native/'))
      return { harnessId, model: null, effort: null };
    const selection = branch?.next_model
      ? {
          model: branch.next_model,
          effort: branch.next_effort ?? null,
        }
      : canChooseHarness(id)
        ? settings.newSessionCombo(harnessId)
        : settings.defaultsFor(harnessId);
    return { harnessId, ...selection };
  }
  function canChooseHarness(id: string) {
    const branch = branchesById.value[id];
    return (
      branch?.parent_branch_id === null &&
      !turnCount(branch) &&
      !branch.active_run &&
      submittingByBranch.value[id] !== 'accepted'
    );
  }
  const openings = useSessionOpening(
    draftSync,
    loadBranch,
    ensureQuestionSlot,
    setDraft,
    (id) =>
      canChooseHarness(id) &&
      !submittingByBranch.value[id] &&
      !historicalViewByBranch.value[id]?.is_historical,
    {
      async prepare(id, choice) {
        const matches = () => {
          const current = combo(id);
          return (
            current.harnessId === choice.harnessId &&
            current.model === choice.model &&
            current.effort === choice.effort
          );
        };
        if (matches()) return;
        if ((branchesById.value[id]?.preference_revision ?? 1) !== 1)
          throw new Error('这条对话的模型设置刚有变动，请确认后再发送。');
        if (choice.model) await saveCombo(id, choice.model, choice.effort, choice.harnessId);
        if (!matches()) throw new Error('模型设置刚有变动，请重新确认。');
      },
      complete(id, action) {
        if (action.references?.length) {
          referenceDrafts.value[id] = action.references;
          delete referenceDrafts.value[action.source!];
        }
        setQuestionVerbosity(id, action.verbosity);
        if (action.files) {
          const { rejected } = enqueueQuestionFiles(id, action.files);
          if (rejected.length) pushToast(rejected[0].message, { variant: 'warning' });
          return;
        }
        void submitQuestion(id).catch((err) => {
          if (currentBranchId.value === id)
            pushToast(err instanceof Error ? err.message : '发送提问失败', { variant: 'danger' });
        });
      },
    },
  );
  async function saveCombo(id: string, model: string, effort: string | null, harnessId?: string) {
    const branch = branchesById.value[id];
    if (!branch || submittingByBranch.value[id] === 'sending') return;
    const valid = guard();
    if (!valid()) return;
    const saved = await getApiClient(pinia).savePreference(id, {
      ...useProjectStore(pinia).developmentTarget(),
      ...(harnessId ? { harness_id: harnessId } : {}),
      model,
      effort,
      preference_revision: branch.preference_revision ?? 1,
    });
    if (!valid()) return;
    const current = branchesById.value[id];
    if (current && (current.preference_revision ?? 0) < saved.preference_revision) {
      if (saved.harness_id && current.harness_id !== saved.harness_id) {
        current.harness_id = saved.harness_id;
        const usage = useUsageStore(pinia);
        usage.removeBranchContext([id]);
        void usage.fetchBranchUsage(id);
      }
      Object.assign(current, {
        next_model: saved.model,
        next_effort: saved.effort,
        preference_revision: saved.preference_revision,
      });
    }
    clearModelRecoveryBanner(id);
  }
  function acceptQuestion(id: string, body: SubmitQuestionRequest) {
    if (body.harness_id)
      useSettingsStore(pinia).refreshAfterQuestion(
        body.harness_id, body.model, body.effort, !body.tip_version_id,
      );
    const slot = questionDraftsByBranch.value[id];
    if (!slot || slot.draftId !== (body.draft_id ?? null)) return;
    for (const up of slot.uploads) releaseUpload(up.uploadId);
    draftSync.reset(id);
    delete referenceDrafts.value[id];
    questionDraftsByBranch.value[id] = createEmptyQuestionDraftSlot(id);
    draftByBranch.value[id] = '';
    draftSync.draftReads.value[id] = { status: 'ready', started: performance.now() };
  }

  function rejectCommand(id: string, error: unknown, question: boolean) {
    if (!(error instanceof ApiError)) return;
    refreshOnDenied(error);
    branchActionError.value[id] = error.toPayload();
    if (
      [
        'HAS_DESCENDANT_ANCHOR',
        'HISTORICAL_VERSION_READ_ONLY',
        'QUESTION_CONTEXT_CHANGED',
        'HARNESS_MISMATCH',
        'BRANCH_BUSY',
      ].includes(error.code)
    ) {
      void refreshBranchIfLoaded(id);
    } else if (
      question &&
      ['DRAFT_CONFLICT', 'DRAFT_LOCKED', 'ATTACHMENT_NOT_READY'].includes(error.code)
    ) {
      const slot = ensureQuestionSlot(id);
      slot.hasUnsyncedText = true;
      slot.dirtySince ??= performance.now();
      void loadBranchDrafts(id, true);
    } else if (needsModelRecovery(error.code)) {
      modelRecoveryBanner.value = {
        branchId: id,
        code: error.code,
        message: error.message,
        source: 'composer',
      };
    }
  }

  function setDraftTarget(id: string, target?: QuestionDraftSlot['target']) {
    if (!device.live() || submittingByBranch.value[id] === 'sending') return;
    const slot = ensureQuestionSlot(id);
    slot.target = target;
    clearModelRecoveryBanner(id);
    branchActionError.value[id] = null;
    slot.hasUnsyncedText = true;
    scheduleQuestionDraftPatch(id, true);
  }

  async function submitQuestion(id: string): Promise<void> {
    const branch = branchesById.value[id];
    if (
      !branch ||
      actions.commands.value[id] ||
      switches.switching.value[id] ||
      submittingByBranch.value[id] === 'sending' ||
      queue.busy.value[id]
    )
      return;
    const slot = ensureQuestionSlot(id);
    const selectedSessions = referenceDrafts.value[id] ?? [];
    const references = selectedSessions.map((r) => r.address);
    const submitted = submission(slot.question, slot.path_spans);
    const question = submitted.question || (references.length ? '引用会话' : '');
    if (
      !question ||
      slot.conflict !== undefined ||
      slot.isStale ||
      slot.uploads.some((u) => u.state !== 'ready' || !u.attachment)
    )
      return;
    const runs = useRunStore(pinia);
    const active = runs.getActiveRunForBranch(id);
    if (
      runs.stoppingRun(id) ||
      active?.status === 'cancelling' ||
      historicalViewByBranch.value[id]?.is_historical
    )
      return;
    const queued = Boolean(active || queue.snapshots.value[id]?.items.length);
    const requiresCurrentTip = queued || Boolean(slot.target);
    if (active && queue.versions.value[id] === undefined) return;
    const choice = slot.target ?? combo(id);
    const settings = useSettingsStore(pinia);
    settings.requireQuestionSelection(choice);
    const preferSteer = !!active && settings.preferSteer;
    const body: SubmitQuestionRequest = {
      ...(references.length ? { references } : {}),
      ...useProjectStore(pinia).developmentTarget(),
      ...submitted,
      question,
      tip_version_id: branch.current_tip_version_id,
      model: choice.model,
      effort: choice.effort,
      response_verbosity: getQuestionVerbosity(id),
      harness_id: choice.harnessId,
    };
    const edit = slot.edit;
    const focus = [...slot.focusAttachmentIds];
    const files = slot.uploads.map((u) => u.attachment!.attachment_id);
    branchActionError.value[id] = modelRecoveryBanner.value = null;
    const prepare = async () => {
      await flushQuestionDraftSync(id);
      if (
        slot !== questionDraftsByBranch.value[id] ||
        slot.edit !== edit ||
        slot.conflict !== undefined ||
        slot.hasUnsyncedText ||
        slot.hasUnsyncedFocus ||
        (submission(slot.question, slot.path_spans).question || (references.length ? '引用会话' : '')) !== question ||
        draftSync.draftReads.value[id]?.status === 'failed'
      ) {
        throw new Error(slot.syncError || '草稿内容尚未同步，请检查后再发送');
      }
      if (slot.draftId) {
        // PATCH already returns the saved revision. Admission checks that same
        // revision atomically. Recheck actual file readiness if files are in use.
        if (files.length || focus.length) {
          const fresh = await getApiClient(pinia).getDraft(slot.draftId);
          if (
            fresh.draft_revision !== slot.draftRevision ||
            fresh.question !== slot.question ||
            !sameSpans(fresh.path_spans, slot.path_spans) ||
            fresh.uploads.some((u) => u.state !== 'ready') ||
            JSON.stringify(fresh.uploads.map((u) => u.attachment?.attachment_id)) !==
              JSON.stringify(files) ||
            JSON.stringify(fresh.focus_attachment_ids) !== JSON.stringify(focus)
          ) {
            slot.hasUnsyncedText = true;
            draftSync.reconcile(slot, fresh);
            throw new Error('草稿或附件刚发生变化，请确认后再发送');
          }
        }
        Object.assign(body, {
          draft_id: slot.draftId,
          draft_revision: slot.draftRevision,
          attachment_ids: files,
          focus_attachment_ids: focus,
        });
      }
      const current = branchesById.value[id];
      if (
        !current ||
        body.harness_id !== (slot.target ?? combo(id)).harnessId ||
        body.model !== (slot.target ?? combo(id)).model ||
        body.effort !== (slot.target ?? combo(id)).effort ||
        (requiresCurrentTip && body.tip_version_id !== current.current_tip_version_id) ||
        historicalViewByBranch.value[id]?.is_historical ||
        versions.versionBusy(id) ||
        slot !== questionDraftsByBranch.value[id]
      ) {
        throw new Error('对话刚发生变化，请确认后再发送');
      }
      return body;
    };
    if (queued) {
      submittingByBranch.value[id] = 'sending';
      pendingQueue.value[id] = { question, path_spans: submitted.path_spans, revision: queue.versions.value[id] };
      const preview = pendingQueue.value[id];
      const visit = switches.visit.value;
      try {
        const payload = await prepare();
        const receipt = await queue.commit(id, {
          action: 'add',
          body: {
            ...payload,
            expected_run_id: active?.run_id ?? null,
            ...(preferSteer ? { prefer_steer: true } : {}),
          },
        });
        if (receipt && questionDraftsByBranch.value[id] === slot) {
          if (receipt.item_id && payload.harness_id !== branch.harness_id)
            queuedVisits.set(receipt.item_id, visit);
          acceptQuestion(id, { ...payload, harness_id: undefined });
        }
      } finally {
        if (pendingQueue.value[id] === preview) {
          delete pendingQueue.value[id];
          if (submittingByBranch.value[id] === 'sending') delete submittingByBranch.value[id];
        }
      }
      return;
    }
    if (!slot.target) return actions.question(id, question, prepare, selectedSessions, submitted.path_spans);
    const tip = branch.current_tip_version_id;
    if (!tip) throw new Error('当前对话还没有已完成的回答。可重新发送原问题或新建聊天。');
    const revision = branch.revision;
    const result = await switches.run(branch, async () => {
      const { tip_version_id, ...payload } = await prepare();
      if (
        !payload.draft_id ||
        tip_version_id !== tip ||
        branchesById.value[id]?.revision !== revision
      )
        throw new Error('对话或草稿刚发生变化，请确认后再发送');
      return {
        ...payload,
        question: slot.question,
        path_spans: slot.path_spans,
        origin: 'harness_switch',
        revision,
        anchor: { kind: 'answer', message_version_id: tip },
      };
    });
    if (result?.body && questionDraftsByBranch.value[id] === slot) acceptQuestion(id, body);
  }

  async function regenerateTurn(
    id: string,
    messageId: string,
    answerVersionId: string,
    override?: {
      model: string | null;
      effort: string | null;
      responseVerbosity?: ResponseVerbosity;
    },
  ) {
    const choice = override ?? combo(id);
    branchActionError.value[id] = null;
    await actions.regenerate(id, messageId, {
      ...useProjectStore(pinia).developmentTarget(),
      answer_version_id: answerVersionId,
      model: choice.model,
      effort: choice.effort,
      response_verbosity:
        override?.responseVerbosity ?? useSettingsStore(pinia).globalSettings.response_verbosity,
    });
  }
  async function retryRun(id: string, runId: string, edit?: QuestionEdit) {
    branchActionError.value[id] = null;
    await actions.retry(id, runId, edit);
  }

  // ============================================================================
  async function flushTreeDrafts(treeId: string) {
    const ids = useTreeStore(pinia).treeDetailsById[treeId]?.branches.map((b) => b.id) ?? [];
    const [childrenSaved] = await Promise.all([
      children.flushForArchive(new Set(ids)),
      ...ids.map(flushQuestionDraftSync),
    ]);
    const pending = ids.some((id) => {
      const slot = questionDraftsByBranch.value[id];
      return slot && (slot.hasUnsyncedText || slot.hasUnsyncedFocus || slot.conflict !== undefined);
    });
    if (pending || !childrenSaved) throw new Error('草稿尚未保存，请先处理草稿再归档。');
  }

  function removeDeletedBranches(branchIds: string[]): void {
    const deletedSet = new Set(branchIds);
    openings.removeSessions(branchIds);
    children.removeParents(deletedSet);
    if (destination && deletedSet.has(destination.id)) discardNavigation();
    for (const id of branchIds) {
      scopeEpoch.set(id, (scopeEpoch.get(id) ?? 0) + 1);
      nextSnapshot(id);
      snapshots.delete(id);
      pages.clear(id);
      switches.clear(id);
      queue.clear(id);
      delete pendingQueue.value[id];
      queueFollow.delete(id);
      inherited.clear(id);
      delete loadErrors.value[id];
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
      draftSync.reset(id);
      delete referenceDrafts.value[id];
      delete branchesById.value[id];
      delete previewsById.value[id];
      delete previewLoadingById.value[id];
      delete loadingByBranch.value[id];
      actions.remove(id);
      delete draftByBranch.value[id];
      delete questionDraftsByBranch.value[id];
      delete composerSelections.value[id];
      delete questionVerbosityByBranch.value[id];
      delete scrollPositions.value[id];
      delete historicalViewByBranch.value[id];
      delete branchActionError.value[id];
      invalidateMaterialsForBranch(id);
      if (secondaryBranchId.value === id) {
        secondaryBranchId.value = null;
      }
    }
    if (activeSelection.value && deletedSet.has(activeSelection.value.branchId))
      activeSelection.value = null;
    if (jumpHighlightTarget.value && deletedSet.has(jumpHighlightTarget.value.branchId))
      jumpHighlightTarget.value = null;
    if (questionHighlightTarget.value && deletedSet.has(questionHighlightTarget.value.branchId))
      questionHighlightTarget.value = null;
    if (degradedAnchorNotice.value && deletedSet.has(degradedAnchorNotice.value.branchId))
      degradedAnchorNotice.value = null;
    if (activeAttachmentPreview.value && deletedSet.has(activeAttachmentPreview.value.branchId)) {
      activeAttachmentPreview.value = null;
    }
    if (activeAttachmentViewer.value && deletedSet.has(activeAttachmentViewer.value.branchId)) {
      activeAttachmentViewer.value = null;
      revokeAllObjectUrls();
    }
  }

  function resetAll(): void {
    referenceDrafts.value = {};
    discardNavigation();
    lifetime++;
    for (const id of snapshotSeq.keys()) {
      nextSnapshot(id);
      scopeEpoch.set(id, (scopeEpoch.get(id) ?? 0) + 1);
    }
    snapshots.clear();
    pages.clear();
    inherited.clear();
    for (const id of Object.keys(switches.switching.value)) switches.clear(id);
    switches.created.value = undefined;
    loadErrors.value = {};
    openings.removeSessions();
    children.removeParents();
    for (const ctrl of uploadAbortControllers.values()) {
      ctrl.abort();
    }
    uploadAbortControllers.clear();
    uploadFileHandles.clear();
    cancelledUploadIds.clear();
    for (const t of completedTickTimers.values()) clearTimeout(t);
    completedTickTimers.clear();
    draftSync.resetAll();
    revokeAllObjectUrls();

    branchesById.value = {};
    previewsById.value = {};
    previewLoadingById.value = {};
    inflightPreviewRequests.clear();
    currentBranchId.value = null;
    secondaryBranchId.value = null;
    loadingByBranch.value = {};
    actions.reset();
    queue.reset();
    queuedVisits.clear();
    pendingQueue.value = {};
    dictating.value.clear();
    queueFollow.clear();
    draftByBranch.value = {};
    questionDraftsByBranch.value = {};
    composerSelections.value = {};
    questionVerbosityByBranch.value = {};
    materialsByKey.value = {};
    materialsLoadingByKey.value = {};
    materialsReqSeq.clear();
    activeComposerPane.value = 'current';
    questionHighlightTarget.value = null;
    activeAttachmentPreview.value = null;
    activeAttachmentViewer.value = null;
    scrollPositions.value = {};
    historicalViewByBranch.value = {};
    jumpHighlightTarget.value = null;
    degradedAnchorNotice.value = null;
    activeSelection.value = null;
    modelRecoveryBanner.value = null;
    branchActionError.value = {};
    localReadVersion.value = {};
    viewMounted.value = false;
    readingObscured.value = false;
    pendingReadMarks.clear();
    inflightReadMarks.clear();
  }

  return {
    referenceDrafts,
    sessionCandidates,
    sessionReferences,
    revokeReference,
    branchesById,
    previewsById,
    previewLoadingById,
    currentBranchId,
    secondaryBranchId,
    loadErrors,
    loadingByBranch,
    retryingByBranch,
    submittingByBranch,
    commands: actions.commands,
    pendingQueue,
    questionQueues: queue.snapshots,
    queueBusy: queue.busy,
    queueRevisions: queue.versions,
    queueChanged: queue.changed,
    refreshQueue: queue.refresh,
    setQueueFollow,
    hasNewInput,
    dictating,
    changeQueue,
    cancelQueuePreparation,
    isLoadingBranch,
    draftByBranch,
    questionDraftsByBranch,
    composerSelections,
    materialsByKey,
    materialsLoadingByKey,
    activeComposerPane,
    questionHighlightTarget,
    activeAttachmentPreview,
    activeAttachmentViewer,
    scrollPositions,
    historicalViewByBranch,
    jumpHighlightTarget,
    degradedAnchorNotice,
    activeSelection,
    ...children.api,
    ...openings,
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
    setViewMounted,
    setReadingObscured,
    isActivelyViewed,
    isVisiblyViewing,
    visibleBranchIds,
    localRead,
    markBranchRead,
    flushPendingReadMarks,
    syncVisibleReadState,
    applyBranchUnread,
    setSecondaryBranch,
    syncActiveSubscriptions,
    getQuestionDraft,
    getQuestionVerbosity,
    setQuestionVerbosity,
    getDraft,
    setDraft,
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
    draftReads: draftSync.draftReads,
    resolveDraftConflict: draftSync.resolveConflict,
    flushQuestionDraftSync,
    questionFilesLocked,
    enqueueQuestionFiles,
    removeQuestionUpload,
    retryQuestionUpload,
    toggleQuestionFocusAttachment,
    addQuestionFocusAttachment,
    enqueueChildFiles,
    removeChildUpload,
    retryChildUpload,
    loadBranch,
    refreshBranchIfLoaded,
    openVersionView: versions.openVersionView,
    versionRequests: versions.versionRequests,
    versionBusy: versions.versionBusy,
    cancelVersion: versions.cancel,
    invalidateVersions: versions.clear,
    detachRead: pages.detach,
    prepareNavigation,
    discardNavigation,
    syncSubscription,
    reading: pages.reading,
    loadPage: pages.page,
    exitHistoricalView,
    combo,
    saveCombo,
    canChooseHarness,
    submitQuestion,
    setDraftTarget,
    switching: switches.switching,
    switchCreated: switches.created,
    switchHistory: inherited.history,
    loadSwitchHistory: inherited.load,
    switchPositions: inherited.positions,
    switchVisit: switches.visit,
    cancelSwitch: switches.cancelSwitch,
    regenerateTurn,
    retryRun,
    flushTreeDrafts,
    removeDeletedBranches,
    resetAll,
  };
});
