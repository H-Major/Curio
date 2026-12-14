import { computed, ref } from 'vue';
import { defineStore } from 'pinia';
import { ApiError } from '@/api/errors';
import { createIdempotencyKey } from '@/api/idempotency';
import { getApiClient } from '@/api/transport';
import { projectBranchPreview } from '@/lib/branchPreview';
import type {
  AnchorInput,
  AnchorRecord,
  ApiErrorCode,
  ApiErrorPayload,
  BranchDetail,
  BranchPreview,
  VersionLookupResponse,
} from '@/types/api';
import { useRunStore } from './run';
import { useSettingsStore } from './settings';
import { useTreeStore } from './tree';
import { useUsageStore } from './usage';

export interface SelectionDraft {
  branchId: string;
  anchor: AnchorInput;
  rect: { top: number; left: number; width: number; height: number };
}

export interface ChildDrawerState {
  open: boolean;
  parentBranchId: string | null;
  anchor: AnchorInput | null;
  anchorRect: { top: number; left: number; width: number; height: number } | null;
  title: string;
  question: string;
  model: string | null;
  effort: string | null;
  idempotencyKey: string;
  requestId: string | null;
  status: 'idle' | 'preparing' | 'failed';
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

export interface ModelRecoveryBanner {
  branchId: string;
  code: ApiErrorCode;
  message: string;
  source: 'composer' | 'drawer';
}

function createEmptyDrawer(): ChildDrawerState {
  return {
    open: false,
    parentBranchId: null,
    anchor: null,
    anchorRect: null,
    title: '',
    question: '',
    model: null,
    effort: null,
    idempotencyKey: '',
    requestId: null,
    status: 'idle',
    stageMessage: '',
    error: null,
  };
}

export const useBranchStore = defineStore('branch', () => {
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

  const draftByBranch = ref<Record<string, string>>({});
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

  let pollTimer: ReturnType<typeof setTimeout> | null = null;

  const currentBranch = computed<BranchDetail | null>(() => {
    if (!currentBranchId.value) return null;
    return branchesById.value[currentBranchId.value] ?? null;
  });

  const currentHistoricalView = computed<VersionLookupResponse | null>(() => {
    if (!currentBranchId.value) return null;
    return historicalViewByBranch.value[currentBranchId.value] ?? null;
  });

  const isViewingHistorical = computed<boolean>(() => Boolean(currentHistoricalView.value?.is_historical));

  function getDraft(branchId: string): string {
    return draftByBranch.value[branchId] ?? '';
  }

  function setDraft(branchId: string, text: string): void {
    draftByBranch.value[branchId] = text;
    if (branchActionError.value[branchId]) {
      branchActionError.value[branchId] = null;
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

  /**
   * 全景图按需拉取节点轻量预览（合并同节点在途请求，忽略迟到或已删除响应）。
   */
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
    const req = getApiClient()
      .getBranchPreview(branchId)
      .then((preview) => {
        const treeStore = useTreeStore();
        // 防迟到响应污染已删除节点
        if (!treeStore.hasBranch(branchId)) {
          return null;
        }
        previewsById.value[branchId] = preview;
        return preview;
      })
      .catch(() => null)
      .finally(() => {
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
    syncActiveSubscriptions();
  }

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
      const detail = await getApiClient().getBranch(branchId);
      branchesById.value[branchId] = detail;
      if (setCurrent) {
        currentBranchId.value = branchId;
      }

      const runStore = useRunStore();
      if (detail.active_run) {
        runStore.applyRunSnapshot(detail.active_run);
      }

      const usageStore = useUsageStore();
      void usageStore.fetchBranchUsage(branchId);

      syncActiveSubscriptions([branchId]);

      return detail;
    } finally {
      if (!options.silent) {
        delete loadingByBranch.value[branchId];
      }
    }
  }

  /**
   * 静默刷新已缓存的分支（如任务到达终态或收到 tree.changed 后）
   */
  async function refreshBranchIfLoaded(branchId: string): Promise<void> {
    if (!branchesById.value[branchId] && currentBranchId.value !== branchId) return;
    try {
      const detail = await getApiClient().getBranch(branchId);
      branchesById.value[branchId] = detail;
      if (detail.active_run) {
        useRunStore().applyRunSnapshot(detail.active_run);
      }
    } catch {
      // 分支可能已删除
    }
  }

  /**
   * 查看指定消息版本（版本切换或子跳父）
   * - 若目标版本在当前续问路径上：退出历史只读态
   * - 若目标版本不在当前续问路径上：进入只读历史查看态，不修改续问路径
   */
  async function openVersionView(
    versionId: string,
    jumpAnchor?: AnchorRecord,
    options: { targetPane?: JumpTargetPane } = {},
  ): Promise<VersionLookupResponse> {
    const res = await getApiClient().getVersion(versionId);
    if (res.is_historical) {
      historicalViewByBranch.value[res.branch_id] = res;
    } else {
      historicalViewByBranch.value[res.branch_id] = null;
    }
    degradedAnchorNotice.value = null;
    if (jumpAnchor) {
      jumpHighlightTarget.value = {
        branchId: res.branch_id,
        versionId,
        anchor: jumpAnchor,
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
  }

  async function submitQuestion(branchId: string): Promise<void> {
    const branch = branchesById.value[branchId];
    if (!branch) return;
    const settingsStore = useSettingsStore();
    const runStore = useRunStore();
    const question = getDraft(branchId).trim();
    if (!question) return;

    branchActionError.value[branchId] = null;
    modelRecoveryBanner.value = null;

    const idempotencyKey = createIdempotencyKey('q');
    try {
      const accepted = await getApiClient().submitQuestion(
        branchId,
        {
          question,
          tip_version_id: branch.current_tip_version_id,
          model: settingsStore.globalSettings.model,
          effort: settingsStore.globalSettings.effort,
        },
        idempotencyKey,
      );

      draftByBranch.value[branchId] = '';
      await loadBranch(branchId, { silent: true, setCurrent: branchId === currentBranchId.value });
      await runStore.registerNewRun(accepted.run_id);
      syncActiveSubscriptions([branchId]);
    } catch (err) {
      const apiErr = err instanceof ApiError ? err : null;
      if (apiErr) {
        branchActionError.value[branchId] = apiErr.toPayload();
        if (apiErr.code === 'HISTORICAL_VERSION_READ_ONLY') {
          await loadBranch(branchId, {
            silent: true,
            setCurrent: branchId === currentBranchId.value,
          });
        } else if (apiErr.code === 'MODEL_UNAVAILABLE' || apiErr.code === 'UNSUPPORTED_EFFORT') {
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
    override?: { model: string | null; effort: string | null },
  ): Promise<void> {
    const settingsStore = useSettingsStore();
    const runStore = useRunStore();
    branchActionError.value[branchId] = null;

    const model = override ? override.model : settingsStore.globalSettings.model;
    const effort = override ? override.effort : settingsStore.globalSettings.effort;

    try {
      const accepted = await getApiClient().regenerateMessage(
        messageId,
        {
          answer_version_id: answerVersionId,
          model,
          effort,
        },
        createIdempotencyKey('regen'),
      );
      await loadBranch(branchId, { silent: true, setCurrent: branchId === currentBranchId.value });
      await runStore.registerNewRun(accepted.run_id);
    } catch (err) {
      const apiErr = err instanceof ApiError ? err : null;
      if (apiErr) {
        branchActionError.value[branchId] = apiErr.toPayload();
        if (
          apiErr.code === 'HAS_DESCENDANT_ANCHOR' ||
          apiErr.code === 'HISTORICAL_VERSION_READ_ONLY'
        ) {
          await loadBranch(branchId, {
            silent: true,
            setCurrent: branchId === currentBranchId.value,
          });
        } else if (apiErr.code === 'MODEL_UNAVAILABLE' || apiErr.code === 'UNSUPPORTED_EFFORT') {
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
    branchActionError.value[branchId] = null;
    try {
      const accepted = await getApiClient().retryRun(runId, createIdempotencyKey('retry'));
      await loadBranch(branchId, { silent: true, setCurrent: branchId === currentBranchId.value });
      await runStore.registerNewRun(accepted.run_id);
    } catch (err) {
      const apiErr = err instanceof ApiError ? err : null;
      if (apiErr) {
        branchActionError.value[branchId] = apiErr.toPayload();
        if (apiErr.code === 'MODEL_UNAVAILABLE' || apiErr.code === 'UNSUPPORTED_EFFORT') {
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

  function openChildDrawer(
    parentBranchId: string,
    anchor: AnchorInput,
    anchorRect?: { top: number; left: number; width: number; height: number } | null,
  ): void {
    clearPollTimer();
    const settingsStore = useSettingsStore();
    activeSelection.value = null;
    childDrawer.value = {
      open: true,
      parentBranchId,
      anchor,
      anchorRect: anchorRect ? { ...anchorRect } : null,
      title: '',
      question: '',
      // PRD §5.8: 预选父分支当前用于下一次提问的组合
      model: settingsStore.globalSettings.model,
      effort: settingsStore.globalSettings.effort,
      idempotencyKey: createIdempotencyKey('child'),
      requestId: null,
      status: 'idle',
      stageMessage: '',
      error: null,
    };
  }

  function updateChildDrawerField(
    patch: Partial<Pick<ChildDrawerState, 'title' | 'question' | 'model' | 'effort'>>,
  ): void {
    if (childDrawer.value.status === 'preparing') return;
    const contentChanged =
      (patch.title !== undefined && patch.title !== childDrawer.value.title) ||
      (patch.question !== undefined && patch.question !== childDrawer.value.question) ||
      (patch.model !== undefined && patch.model !== childDrawer.value.model) ||
      (patch.effort !== undefined && patch.effort !== childDrawer.value.effort);

    childDrawer.value = {
      ...childDrawer.value,
      ...patch,
      error: contentChanged ? null : childDrawer.value.error,
      // 仅当草稿内容修改后才刷新幂等键；网络重试沿用原键
      idempotencyKey: contentChanged ? createIdempotencyKey('child') : childDrawer.value.idempotencyKey,
    };
  }

  function closeChildDrawer(force = false): void {
    if (!force && childDrawer.value.status === 'preparing') return;
    clearPollTimer();
    childDrawer.value = createEmptyDrawer();
  }

  function clearPollTimer(): void {
    if (pollTimer) {
      clearTimeout(pollTimer);
      pollTimer = null;
    }
  }

  async function submitChildDrawer(): Promise<{
    treeId: string;
    branchId: string;
    runId: string | null;
  } | null> {
    const drawer = childDrawer.value;
    if (drawer.status === 'preparing') return null;
    if (!drawer.parentBranchId || !drawer.anchor) return null;
    const question = drawer.question.trim();
    if (!question) return null;

    const treeStore = useTreeStore();
    const runStore = useRunStore();
    const parentBranch = branchesById.value[drawer.parentBranchId];
    const treeId = parentBranch?.tree_id ?? treeStore.currentTreeId;
    const revision =
      (treeId ? treeStore.treeDetailsById[treeId]?.revision : null) ?? parentBranch?.revision ?? 1;

    if (!drawer.idempotencyKey) {
      drawer.idempotencyKey = createIdempotencyKey('child');
    }

    drawer.error = null;
    drawer.status = 'preparing';
    drawer.stageMessage = '正在整理上下文并创建分支…';

    try {
      const accepted = await getApiClient().createChildBranch(
        drawer.parentBranchId,
        {
          revision,
          title: drawer.title.trim(),
          anchor: drawer.anchor,
          question,
          model: drawer.model,
          effort: drawer.effort,
        },
        drawer.idempotencyKey,
      );
      drawer.requestId = accepted.request_id;
    } catch (err) {
      drawer.status = 'failed';
      drawer.stageMessage = '';
      if (err instanceof ApiError) {
        drawer.error = err.toPayload();
        if (err.code === 'REVISION_CONFLICT' && treeId) {
          await treeStore.loadTree(treeId);
          // 刷新 revision 后重新生成幂等键以便用户确认重提
          drawer.idempotencyKey = createIdempotencyKey('child');
        } else if (err.code === 'HISTORICAL_VERSION_READ_ONLY') {
          await loadBranch(drawer.parentBranchId, {
            silent: true,
            setCurrent: drawer.parentBranchId === currentBranchId.value,
          });
        } else if (err.code === 'MODEL_UNAVAILABLE' || err.code === 'UNSUPPORTED_EFFORT') {
          modelRecoveryBanner.value = {
            branchId: drawer.parentBranchId,
            code: err.code,
            message: err.message,
            source: 'drawer',
          };
        }
      } else {
        drawer.error = {
          code: 'UNKNOWN_ERROR',
          message: '创建子分支请求失败，请重试。',
          retryable: true,
        };
      }
      return null;
    }

    // 轮询 GET /requests/{id} 直至 ready 或 failed
    return new Promise((resolve) => {
      const poll = async () => {
        const reqId = childDrawer.value.requestId;
        if (!reqId) {
          resolve(null);
          return;
        }
        try {
          const statusRes = await getApiClient().getRequest(reqId);
          if (statusRes.status === 'preparing') {
            childDrawer.value.stageMessage =
              statusRes.stage_message || '正在整理上下文并创建分支…';
            pollTimer = setTimeout(poll, 220);
            return;
          }
          if (statusRes.status === 'ready' && statusRes.branch_id) {
            const targetTreeId = statusRes.tree_id ?? treeId ?? '';
            if (targetTreeId) {
              await treeStore.loadTree(targetTreeId);
            }
            if (drawer.parentBranchId) {
              await refreshBranchIfLoaded(drawer.parentBranchId);
            }
            if (statusRes.run_id) {
              await runStore.registerNewRun(statusRes.run_id).catch(() => undefined);
            }
            const result = {
              treeId: targetTreeId,
              branchId: statusRes.branch_id,
              runId: statusRes.run_id ?? null,
            };
            closeChildDrawer(true);
            resolve(result);
            return;
          }
          // failed：解冻保留草稿与选文，不创建节点，新键供重试
          childDrawer.value.status = 'failed';
          childDrawer.value.stageMessage = '';
          childDrawer.value.error = statusRes.error ?? {
            code: 'SUMMARY_FAILED',
            message: '分支准备失败，已保留选文与草稿，可重试。',
            retryable: true,
          };
          childDrawer.value.idempotencyKey = createIdempotencyKey('child');
          if (
            statusRes.error?.code === 'HISTORICAL_VERSION_READ_ONLY' &&
            drawer.parentBranchId
          ) {
            await loadBranch(drawer.parentBranchId, {
              silent: true,
              setCurrent: drawer.parentBranchId === currentBranchId.value,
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

  function removeDeletedBranches(branchIds: string[]): void {
    for (const id of branchIds) {
      delete branchesById.value[id];
      delete previewsById.value[id];
      delete previewLoadingById.value[id];
      delete loadingByBranch.value[id];
      delete draftByBranch.value[id];
      delete scrollTopByBranch.value[id];
      delete historicalViewByBranch.value[id];
      delete branchActionError.value[id];
      if (secondaryBranchId.value === id) {
        secondaryBranchId.value = null;
      }
      if (childDrawer.value.parentBranchId === id) {
        closeChildDrawer(true);
      }
    }
  }

  function resetAll(): void {
    clearPollTimer();
    branchesById.value = {};
    previewsById.value = {};
    previewLoadingById.value = {};
    inflightPreviewRequests.clear();
    currentBranchId.value = null;
    secondaryBranchId.value = null;
    loadingByBranch.value = {};
    draftByBranch.value = {};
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
    isLoadingBranch,
    draftByBranch,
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
    getDraft,
    setDraft,
    setScrollTop,
    getScrollTop,
    hasSavedScrollTop,
    setActiveSelection,
    clearActiveSelection,
    clearModelRecoveryBanner,
    clearDegradedAnchorNotice,
    setDegradedAnchorNotice,
    clearJumpHighlight,
    loadBranch,
    refreshBranchIfLoaded,
    openVersionView,
    exitHistoricalView,
    submitQuestion,
    regenerateTurn,
    retryRun,
    openChildDrawer,
    updateChildDrawerField,
    closeChildDrawer,
    submitChildDrawer,
    removeDeletedBranches,
    resetAll,
  };
});
