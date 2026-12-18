import { useProjectStore } from './project';
import { useSettingsStore } from './settings';
import { ref } from 'vue';
import { defineStore } from 'pinia';
import { getApiClient, getWsClient } from '@/api/transport';
import type { ActiveRunBrief, BranchDetail, RunSnapshot, VisibleRunStatus } from '@/types/api';
import type { WsConnectionState, WsServerEvent, WsTaskEvent } from '@/types/ws';
import { useTreeStore } from './tree';
import { useUsageStore } from './usage';

export type BranchRefreshHook = (branchId: string, request?: Promise<BranchDetail>) => Promise<void> | void;

export const useRunStore = defineStore('run', () => {
  const wsState = ref<WsConnectionState>('disconnected');
  const runsById = ref<Record<string, RunSnapshot>>({});
  const activeRunIdByBranch = ref<Record<string, string>>({});
  const displayedSeqByRunId = ref<Record<string, number>>({});
  const locallyCancelledRunIds = ref<Record<string, boolean>>({});
  const knownDeletedBranchIds = ref<Record<string, boolean>>({});

  let unsubEvent: (() => void) | null = null;
  let unsubState: (() => void) | null = null;
  let branchRefreshHook: BranchRefreshHook | null = null;
  let subscribedBranchSet = new Set<string>();

  const syncingBranches = new Set<string>();
  const bufferedEventsByBranch = new Map<string, WsTaskEvent[]>();
  const resyncingRuns = new Set<string>();

  function isUnfinishedStatus(status: VisibleRunStatus): boolean {
    return status === 'queued' || status === 'running' || status === 'cancelling';
  }

  function setBranchRefreshHook(hook: BranchRefreshHook | null): void {
    branchRefreshHook = hook;
  }

  function getActiveRunForBranch(branchId: string): RunSnapshot | null {
    const runId = activeRunIdByBranch.value[branchId];
    if (!runId) return null;
    const run = runsById.value[runId];
    if (!run) return null;
    return isUnfinishedStatus(run.visible_status) ? run : null;
  }

  function isRunCancelledLocallyOrVisibly(runId: string | null): boolean {
    if (!runId) return false;
    if (locallyCancelledRunIds.value[runId]) return true;
    const run = runsById.value[runId];
    return run?.visible_status === 'cancelled';
  }

  function markDisplayedSeq(runId: string, seq: number): void {
    const prev = displayedSeqByRunId.value[runId] ?? 0;
    if (seq > prev) {
      displayedSeqByRunId.value[runId] = seq;
    }
  }

  function syncTreeRunIndicator(run: RunSnapshot): void {
    const treeStore = useTreeStore();
    const unfinished = isUnfinishedStatus(run.visible_status);
    const brief: ActiveRunBrief | null = unfinished
      ? {
          run_id: run.run_id,
          status: run.status,
          visible_status: run.visible_status,
          has_pending_approval: run.pending_approval !== null,
        }
      : null;
    treeStore.updateBranchRunStatus(run.branch_id, brief, run.visible_status);
  }

  function applyRunSnapshot(snapshot: RunSnapshot): void {
    if (knownDeletedBranchIds.value[snapshot.branch_id]) return;

    const existing = runsById.value[snapshot.run_id];
    const shouldReplace =
      !existing ||
      snapshot.seq >= existing.seq ||
      snapshot.visible_status === 'interrupted' ||
      snapshot.visible_status === 'cancelled';

    if (!shouldReplace) return;

    // 取消竞争保护：若本地已点击取消或快照已标为 cancelled，则以持久化 visible_status 为准
    runsById.value[snapshot.run_id] = { ...snapshot };
    if (snapshot.visible_status === 'cancelled') {
      locallyCancelledRunIds.value[snapshot.run_id] = true;
    }

    if (isUnfinishedStatus(snapshot.visible_status)) {
      activeRunIdByBranch.value[snapshot.branch_id] = snapshot.run_id;
    } else if (activeRunIdByBranch.value[snapshot.branch_id] === snapshot.run_id) {
      delete activeRunIdByBranch.value[snapshot.branch_id];
    }

    syncTreeRunIndicator(snapshot);
  }

  function applyOrderedTaskEvent(event: WsTaskEvent): void {
    if (knownDeletedBranchIds.value[event.branch_id]) return;

    const treeStore = useTreeStore();
    // 防复活校验：若树已加载但目标节点不存在，则丢弃迟到事件
    if (
      treeStore.currentTree &&
      !treeStore.hasBranch(event.branch_id) &&
      !subscribedBranchSet.has(event.branch_id)
    ) {
      return;
    }

    const existing = runsById.value[event.run_id];
    if (!existing) {
      void resyncRunSnapshot(event.run_id);
      return;
    }

    // 丢弃不高于快照/当前序号的旧事件
    if (event.seq <= existing.seq) {
      return;
    }

    // 发现序号缺口，重新拉取 HTTP 快照
    if (event.seq > existing.seq + 1) {
      void resyncRunSnapshot(event.run_id);
      return;
    }

    if (event.type === 'run.delta' || event.type === 'run.replace') {
      if (!isUnfinishedStatus(existing.visible_status)) return;
      const updated: RunSnapshot = {
        ...existing,
        seq: event.seq,
        text: event.type==='run.replace'?event.text:existing.text + event.delta,
        updated_at: new Date().toISOString(),
      };
      runsById.value[event.run_id] = updated;
      return;
    }

    if (event.type === 'approval.requested') {
      const updated: RunSnapshot = {
        ...existing,
        seq: event.seq,
        pending_approval: {
          approval_id: event.approval_id,
          run_id: event.run_id,
          branch_id: event.branch_id,
          capability: event.capability,
          description: event.description,
          expires_at: event.expires_at,
        },
        updated_at: new Date().toISOString(),
      };
      runsById.value[event.run_id] = updated;
      syncTreeRunIndicator(updated);
      return;
    }

    if (event.type === 'run.status') {
      // 排队、生成和取消中的进度都不是取消确认，仍须阻止下一问提交。
      let effectiveVisible = event.visible_status;
      if (locallyCancelledRunIds.value[event.run_id]) {
        effectiveVisible = isUnfinishedStatus(event.visible_status) ? 'cancelling' : 'cancelled';
      }
      const updated: RunSnapshot = {
        ...existing,
        seq: event.seq,
        status: event.status,
        visible_status: effectiveVisible,
        compression: event.compression,
        tool_activity: event.tool_activity,
        completed_version_id: event.completed_version_id ?? existing.completed_version_id,
        error: event.error ?? existing.error,
        pending_approval: isUnfinishedStatus(effectiveVisible) ? existing.pending_approval : null,
        updated_at: new Date().toISOString(),
      };
      runsById.value[event.run_id] = updated;

      if (isUnfinishedStatus(effectiveVisible)) {
        activeRunIdByBranch.value[event.branch_id] = event.run_id;
      } else {
        if (activeRunIdByBranch.value[event.branch_id] === event.run_id) {
          delete activeRunIdByBranch.value[event.branch_id];
        }
        // 任务到达终态后刷新该分支快照（同步最终版本、can_regenerate 等）
        if (branchRefreshHook) {
          void branchRefreshHook(event.branch_id);
        }
      }
      syncTreeRunIndicator(updated);
    }
  }

  async function resyncRunSnapshot(runId: string): Promise<void> {
    if (resyncingRuns.has(runId)) return;
    resyncingRuns.add(runId);
    try {
      const snapshot = await getApiClient().getRun(runId);
      if (knownDeletedBranchIds.value[snapshot.branch_id]) return;
      applyRunSnapshot(snapshot);
      if (!isUnfinishedStatus(snapshot.visible_status) && branchRefreshHook) {
        await branchRefreshHook(snapshot.branch_id);
      }
    } catch {
      // 忽略已删除或不存在任务
    } finally {
      resyncingRuns.delete(runId);
    }
  }

  async function syncBranchAfterSubscribed(branchId: string): Promise<void> {
    if (knownDeletedBranchIds.value[branchId]) {
      syncingBranches.delete(branchId);
      bufferedEventsByBranch.delete(branchId);
      return;
    }
    const usageStore = useUsageStore();
    try {
      // One post-subscription snapshot for both the stream and the visible conversation.
      const request = getApiClient().getBranch(branchId);
      const [detail] = await Promise.all([
        request,
        usageStore.fetchBranchUsage(branchId),
        branchRefreshHook?.(branchId, request),
      ]);
      if (knownDeletedBranchIds.value[branchId]) return;

      if (detail.active_run) {
        applyRunSnapshot(detail.active_run);
      } else {
        // 检查之前认为在跑的本地任务是否已落库为终态（如服务异常重启后标为 interrupted）
        const prevRunId = activeRunIdByBranch.value[branchId];
        if (prevRunId) {
          await resyncRunSnapshot(prevRunId);
        }
      }
    } catch {
      // 分支可能已删除，丢弃其缓冲事件
      syncingBranches.delete(branchId);
      bufferedEventsByBranch.delete(branchId);
      return;
    }

    syncingBranches.delete(branchId);
    const buffered = bufferedEventsByBranch.get(branchId) ?? [];
    bufferedEventsByBranch.delete(branchId);
    buffered.sort((a, b) => a.seq - b.seq);
    for (const evt of buffered) {
      applyOrderedTaskEvent(evt);
    }
  }

  function handleWsEvent(event: WsServerEvent): void {
    const treeStore = useTreeStore();
    const usageStore = useUsageStore();

    if (event.type === 'capabilities.changed') {
      void useSettingsStore().refreshCapabilities().catch(() => {});
      return;
    }
    if (event.type === 'catalog.changed') {
      useProjectStore().invalidate(event);
      return;
    }
    if (event.type === 'subscribed') {
      for (const branchId of event.branch_ids) {
        if (knownDeletedBranchIds.value[branchId]) continue;
        syncingBranches.add(branchId);
        if (!bufferedEventsByBranch.has(branchId)) {
          bufferedEventsByBranch.set(branchId, []);
        }
        void syncBranchAfterSubscribed(branchId);
      }
      return;
    }

    if (event.type === 'tree.changed') {
      void treeStore
        .handleTreeChanged(event.tree_id, event.revision)
        .then(() => {
          if (branchRefreshHook && treeStore.currentTreeId === event.tree_id) {
            for (const branchId of subscribedBranchSet) {
              if (treeStore.hasBranch(branchId)) {
                void branchRefreshHook(branchId);
              }
            }
          }
        })
        .catch(() => useProjectStore().invalidate());
      return;
    }

    if (event.type === 'usage.updated') {
      if (knownDeletedBranchIds.value[event.branch_id]) return;
      usageStore.applyUsageSnapshot({
        branch_id: event.branch_id,
        generation: event.generation,
        context: event.context,
        quota: event.quota,
      });
      return;
    }

    if (
      event.type !== 'run.delta' && event.type !== 'run.replace' &&
      event.type !== 'run.status' &&
      event.type !== 'approval.requested'
    )
      return;
    // 任务事件（run.delta / run.replace / run.status / approval.requested）
    if (knownDeletedBranchIds.value[event.branch_id]) return;

    if (syncingBranches.has(event.branch_id)) {
      const queue = bufferedEventsByBranch.get(event.branch_id) ?? [];
      queue.push(event);
      bufferedEventsByBranch.set(event.branch_id, queue);
      return;
    }

    applyOrderedTaskEvent(event);
  }

  function initWs(): void {
    const ws = getWsClient();
    wsState.value = ws.getState();

    if (!unsubEvent) {
      unsubEvent = ws.onEvent(handleWsEvent);
    }
    if (!unsubState) {
      unsubState = ws.onStateChange((next) => {
        if (next === 'connected' && wsState.value === 'reconnecting') {
          // 重载后服务端序号重新计数，订阅确认后重新读取各分支快照。
          useUsageStore().resetAll();
          void useSettingsStore().refreshCapabilities().catch(() => {});
        }
        if (next === 'connected') useProjectStore().invalidate();
        wsState.value = next;
      });
    }
    ws.connect();
  }

  function disposeWs(): void {
    if (unsubEvent) {
      unsubEvent();
      unsubEvent = null;
    }
    if (unsubState) {
      unsubState();
      unsubState = null;
    }
    getWsClient().disconnect();
  }

  function syncSubscriptions(branchIds: string[]): void {
    const filtered = Array.from(
      new Set(branchIds.filter((id) => Boolean(id) && !knownDeletedBranchIds.value[id])),
    );
    subscribedBranchSet = new Set(filtered);
    getWsClient().setSubscriptions(filtered);
  }

  async function registerNewRun(runId: string): Promise<RunSnapshot> {
    const snap = await getApiClient().getRun(runId);
    applyRunSnapshot(snap);
    return snap;
  }

  async function cancelRun(runId: string): Promise<RunSnapshot> {
    // 立即禁止对该回答引用并记录取消意图
    locallyCancelledRunIds.value[runId] = true;
    const displayedSeq = displayedSeqByRunId.value[runId] ?? 0;

    const existing = runsById.value[runId];
    if (existing && isUnfinishedStatus(existing.visible_status)) {
      runsById.value[runId] = {
        ...existing,
        status: 'cancelling',
        visible_status: 'cancelling',
      };
    }

    let snapshot: RunSnapshot;
    try {
      snapshot = await getApiClient().cancelRun(runId, { displayed_seq: displayedSeq });
    } catch (error) {
      // 取消请求失败时允许再次停止，不让乐观更新永久禁用按钮。
      const current = runsById.value[runId];
      if (existing && current && isUnfinishedStatus(current.visible_status)) {
        delete locallyCancelledRunIds.value[runId];
        if (current.visible_status === 'cancelling') {
          current.status = existing.status;
          current.visible_status = existing.visible_status;
        }
        await resyncRunSnapshot(runId);
      }
      throw error;
    }
    applyRunSnapshot(snapshot);
    if (branchRefreshHook) {
      await branchRefreshHook(snapshot.branch_id);
    }
    return snapshot;
  }

  async function replyApproval(
    approvalId: string,
    runId: string,
    decision: 'allow_once' | 'deny',
  ): Promise<void> {
    await getApiClient().replyApproval(approvalId, { decision });
    const run = runsById.value[runId];
    if (run && run.pending_approval?.approval_id === approvalId) {
      const updated: RunSnapshot = {
        ...run,
        pending_approval: null,
      };
      runsById.value[runId] = updated;
      syncTreeRunIndicator(updated);
    }
  }

  function markBranchesDeleted(branchIds: string[]): void {
    for (const id of branchIds) {
      knownDeletedBranchIds.value[id] = true;
      syncingBranches.delete(id);
      bufferedEventsByBranch.delete(id);
      subscribedBranchSet.delete(id);
      const runId = activeRunIdByBranch.value[id];
      if (runId) {
        delete activeRunIdByBranch.value[id];
        delete runsById.value[runId];
      }
    }
    getWsClient().unsubscribe(branchIds);
  }

  function resetAllAndReconnect(): void {
    runsById.value = {};
    activeRunIdByBranch.value = {};
    displayedSeqByRunId.value = {};
    locallyCancelledRunIds.value = {};
    knownDeletedBranchIds.value = {};
    syncingBranches.clear();
    bufferedEventsByBranch.clear();
    resyncingRuns.clear();
    subscribedBranchSet.clear();
    getWsClient().reconnect();
  }

  return {
    wsState,
    runsById,
    activeRunIdByBranch,
    displayedSeqByRunId,
    locallyCancelledRunIds,
    knownDeletedBranchIds,
    setBranchRefreshHook,
    getActiveRunForBranch,
    isRunCancelledLocallyOrVisibly,
    markDisplayedSeq,
    applyRunSnapshot,
    resyncRunSnapshot,
    initWs,
    disposeWs,
    syncSubscriptions,
    registerNewRun,
    cancelRun,
    replyApproval,
    markBranchesDeleted,
    resetAllAndReconnect,
  };
});
