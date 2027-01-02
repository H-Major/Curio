import { useTimelineStore } from './timeline';
import { machineActive } from '@/remote/scope';
import { getActivePinia } from 'pinia';
import { useCommandRecovery } from '@/lib/commandRecovery';
import { useDevicePreferences } from '@/lib/devicePreferences';
import { shareReads } from '@/lib/inflight';
import { interruptedRead, readRecovery } from '@/lib/readRecovery';
import type { AppendBoundary } from '@/engine/throttledRenderer';
import { useBranchStore } from './branch';
import { useProjectStore } from './project';
import { useSettingsStore } from './settings';
import { ref } from 'vue';
import { defineStore } from 'pinia';
import { getApiClient, getWsClient } from '@/api/transport';
import type { ActiveRunBrief, BranchDetail, RunSnapshot, VisibleRunStatus } from '@/types/api';
import type { WsConnectionState, WsServerEvent, WsTaskEvent } from '@/types/ws';
import { useTreeStore } from './tree';
import { useUsageStore } from './usage';

export type BranchRefreshHook = (
  branchId: string,
  request?: Promise<BranchDetail>,
) => Promise<void> | void;

const missingRunEvents = new Error('回答内容有缺失');

export const useRunStore = defineStore('run', () => {
  const pinia=getActivePinia();
  const activeMachine=machineActive(pinia);
  const {recoverStop, wakeCommandReads} = useCommandRecovery(pinia);
  const device = useDevicePreferences(pinia);
  const machineActivity = ref<import('@/remote/scope').Activity>();
  const wsState = ref<WsConnectionState>('disconnected');
  const runsById = ref<Record<string, RunSnapshot>>({});
  const activeRunIdByBranch = ref<Record<string, string>>({});
  const displayedSeqByRunId = ref<Record<string, number>>({});
  const stopping = ref<
    Record<string, { branch?: string; displayed: number }>
  >({});
  const cancellations = new Map<string, Promise<RunSnapshot>>();
  const locallyCancelledRunIds = ref<Record<string, boolean>>({});
  const knownDeletedBranchIds = ref<Record<string, boolean>>({});

  // Keep only event offsets for current renders. No copy of the full text per
  // token, and no typing queue for invisible runs.
  const streams = new Map<string, { count: number; edges: AppendBoundary[] }>();
  const renderEpoch = ref<Record<string, number>>({});
  function trackStream(id: string) {
    const stream = streams.get(id) ?? { count: 0, edges: [] };
    stream.count++;
    streams.set(id, stream);
    return () => {
      if (!--stream.count && streams.get(id) === stream) {
        streams.delete(id);
        delete renderEpoch.value[id];
      }
    };
  }
  function clearStream(id: string) {
    const stream = streams.get(id);
    if (stream) {
      stream.edges = [];
      renderEpoch.value[id] = (renderEpoch.value[id] ?? 0) + 1;
    }
  }
  function streamEdges(id: string) {
    return streams.get(id)?.edges.slice() ?? [];
  }

  let unsubEvent: (() => void) | null = null;
  let unsubState: (() => void) | null = null;
  let branchRefreshHook: BranchRefreshHook | null = null;
  let subscribedBranchSet = new Set<string>();

  const syncingBranches = ref(new Set<string>());
  const syncFailures = ref<Record<string, string>>({});
  let connection = 0;
  let reconnectDirectory: Promise<void> | undefined;
  let lifetime = 0;
  let lastReset = 0;
  const removedAt = new Map<string, number>();
  const bufferedEventsByBranch = new Map<string, WsTaskEvent[]>();
  const resyncingRuns = new Map<string, { events: WsTaskEvent[]; work: Promise<boolean> }>();
  const readRun = shareReads<RunSnapshot>();
  useTimelineStore(pinia).listen((view) => {
    const { run_id: id, run_seq: seq, branch_id: branch, phase } = view.head;
    if (
      !id ||
      seq === null ||
      !device.live() ||
      !subscribedBranchSet.has(branch) ||
      knownDeletedBranchIds.value[branch]
    )
      return;
    const run = runsById.value[id];
    if (
      !run ||
      run.branch_id !== branch ||
      !isUnfinishedStatus(run.visible_status) ||
      stopping.value[id]
    )
      return;
    // The final run.status owns the last sequence and carries the version and error metadata.
    const through = phase === 'ended' || phase === 'cancelling' ? seq - 1 : seq;
    if (through <= run.seq) return;
    let text = view.before ? run.text : '';
    for (const item of view.items) {
      if (item.kind !== 'text' || item.agent_id || item.body.channel !== 'assistant') continue;
      if (view.before && item.range) {
        const prior = Array.from(text);
        if (item.range.start_cp > prior.length) {
          void resyncRunSnapshot(id).catch(() => {});
          return;
        }
        text = prior.slice(0, item.range.start_cp).join('') + item.body.text;
      } else text += item.body.text;
    }
    if (text === run.text) return;
    const stream = streams.get(id);
    if (stream && text.startsWith(run.text)) {
      if (stream.edges.length >= 96) stream.edges.shift();
      stream.edges.push({ seq: through, end: text.length });
    } else clearStream(id);
    runsById.value[id] = { ...run, text, seq: through, updated_at: new Date().toISOString() };
  });

  function snapshotFor(id: string) {
    const epoch = lifetime;
    return readRun(id, connection + '/' + epoch, async () => {
      const snap = await getApiClient(pinia).getRun(id);
      if ((removedAt.get(snap.branch_id) ?? 0) > epoch || lastReset > epoch) {
        throw new DOMException('任务已失效', 'AbortError');
      }
      return snap;
    });
  }

  function isUnfinishedStatus(status: VisibleRunStatus): boolean {
    return status === 'queued' || status === 'running' || status === 'cancelling';
  }

  function setBranchRefreshHook(hook: BranchRefreshHook | null): void {
    branchRefreshHook = hook;
  }

  function stoppingRun(branchId: string) {
    return Object.keys(stopping.value).find((id) => stopping.value[id].branch === branchId);
  }

  function settleStop(id: string, visible: VisibleRunStatus, acknowledged = false) {
    if (isUnfinishedStatus(visible)) return;
    // A completed event may precede late_cancel. Until that request is
    // confirmed, do not unlock the next question or allow a new citation.
    if (!acknowledged && visible === 'completed' && cancellations.has(id)) return;
    delete stopping.value[id];
    if (visible === 'cancelled') locallyCancelledRunIds.value[id] = true;
    else delete locallyCancelledRunIds.value[id];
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
    const treeStore = useTreeStore(pinia);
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
    if (!device.live()) return;
    if (knownDeletedBranchIds.value[snapshot.branch_id]) return;

    const existing = runsById.value[snapshot.run_id];
    const shouldReplace =
      !existing ||
      snapshot.seq >= existing.seq ||
      snapshot.visible_status === 'interrupted' ||
      snapshot.visible_status === 'cancelled';

    if (
      !shouldReplace ||
      (existing &&
        !isUnfinishedStatus(existing.visible_status) &&
        isUnfinishedStatus(snapshot.visible_status))
    )
      return;

    // 取消竞争保护：若本地已点击取消或快照已标为 cancelled，则以持久化 visible_status 为准
    clearStream(snapshot.run_id);
    runsById.value[snapshot.run_id] = { ...snapshot };
    settleStop(snapshot.run_id, snapshot.visible_status);

    if (isUnfinishedStatus(snapshot.visible_status)) {
      activeRunIdByBranch.value[snapshot.branch_id] = snapshot.run_id;
    } else if (activeRunIdByBranch.value[snapshot.branch_id] === snapshot.run_id) {
      delete activeRunIdByBranch.value[snapshot.branch_id];
    }

    syncTreeRunIndicator(snapshot);
  }

  function applyOrderedTaskEvent(event: WsTaskEvent): void {
    if (knownDeletedBranchIds.value[event.branch_id]) return;

    const treeStore = useTreeStore(pinia);
    // 防复活校验：若树已加载但目标节点不存在，则丢弃迟到事件
    if (
      treeStore.currentTree &&
      !treeStore.hasBranch(event.branch_id) &&
      !subscribedBranchSet.has(event.branch_id)
    ) {
      return;
    }

    const existing = runsById.value[event.run_id];
    if (existing && event.seq <= existing.seq) return;
    const pending = resyncingRuns.get(event.run_id);
    if (pending) {
      pending.events.push(event);
      return;
    }
    if (!existing || event.seq > existing.seq + 1) {
      clearStream(event.run_id);
      void resyncRunSnapshot(event.run_id, event).catch(() => {});
      return;
    }

    if (event.type !== 'run.delta') clearStream(event.run_id);
    if (event.type === 'run.delta' || event.type === 'run.replace') {
      if (!isUnfinishedStatus(existing.visible_status)) return;
      const updated: RunSnapshot = {
        ...existing,
        seq: event.seq,
        text: event.type === 'run.replace' ? event.text : existing.text + event.delta,
        updated_at: new Date().toISOString(),
      };
      const stream = streams.get(event.run_id);
      if (stream && event.type === 'run.delta') {
        if (stream.edges.length >= 96) stream.edges.shift();
        stream.edges.push({ seq: event.seq, end: updated.text.length });
      }
      runsById.value[event.run_id] = updated;
      return;
    }

    if (event.type === 'run.guidance') {
      if (!isUnfinishedStatus(existing.visible_status)) return;
      const prior =
        existing.guidance?.filter((item) => item.item_id !== event.guidance.item_id) ?? [];
      runsById.value[event.run_id] = {
        ...existing,
        seq: event.seq,
        guidance: [...prior, event.guidance],
      };
      return;
    }

    if (event.type === 'approval.requested') {
      const updated: RunSnapshot = {
        ...existing,
        seq: event.seq,
        pending_approval: {
          can_approve: event.can_approve,
          persistent: event.persistent,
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
      // 仅当前任务的终态能够解除停止等待。
      const effectiveVisible = event.visible_status;
      if (!isUnfinishedStatus(existing.visible_status) && isUnfinishedStatus(effectiveVisible))
        return;
      settleStop(event.run_id, effectiveVisible);
      const updated: RunSnapshot = {
        ...existing,
        seq: event.seq,
        can_cancel: event.can_cancel ?? existing.can_cancel,
        accepting_guidance: event.accepting_guidance ?? existing.accepting_guidance,
        status: event.status,
        visible_status: effectiveVisible,
        compression: event.compression,
        tool_activity: event.tool_activity,
        completed_version_id: event.completed_version_id ?? existing.completed_version_id,
        error: event.error ?? existing.error,
        pending_approval:
          isUnfinishedStatus(effectiveVisible) &&
          existing.pending_approval?.approval_id !== event.resolved_approval_id
            ? existing.pending_approval
            : null,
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

  function resyncRunSnapshot(runId: string, trigger?: WsTaskEvent): Promise<boolean> {
    const pending = resyncingRuns.get(runId);
    if (pending) return pending.work;
    const events = trigger ? [trigger] : [];
    const current = () => resyncingRuns.get(runId)?.events === events;
    const work = snapshotFor(runId)
      .then((snapshot) => {
        if (!current() || !device.live() || knownDeletedBranchIds.value[snapshot.branch_id])
          return false;
        if (snapshot.run_id !== runId || (trigger && snapshot.branch_id !== trigger.branch_id)) {
          throw new Error('回答状态不一致');
        }
        const first = !runsById.value[runId];
        applyRunSnapshot(snapshot);
        // GET may describe the server at the start of a long round trip. Keep
        // subsequent events, including a terminal status with no later delta.
        const latest = runsById.value[runId];
        if (trigger && trigger.seq > latest.seq + 1) throw missingRunEvents;
        resyncingRuns.delete(runId);
        for (const event of events) applyOrderedTaskEvent(event);
        if (
          (first && isUnfinishedStatus(runsById.value[runId].visible_status)) ||
          !isUnfinishedStatus(latest.visible_status)
        ) {
          void branchRefreshHook?.(snapshot.branch_id);
        }
        return true;
      })
      .catch((error: unknown) => {
        const id = trigger?.branch_id;
        if (current() && id && subscribedBranchSet.has(id) && !bufferedEventsByBranch.has(id)) {
          // Wait for a fresh snapshot before accepting later events.
          syncingBranches.value.add(id);
          recoverBranchSync(id, error);
        }
        throw error;
      })
      .finally(() => {
        if (current()) resyncingRuns.delete(runId);
      });
    resyncingRuns.set(runId, { events, work });
    return work;
  }

  const delayed = new Set<string>();
  const recovery = readRecovery(() => {
    for (const id of [...delayed]) void syncBranchAfterSubscribed(id, true);
  });

  function recoverBranchSync(id: string, error: unknown) {
    if (error === missingRunEvents || interruptedRead(error)) {
      delayed.add(id);
      recovery.schedule();
    } else {
      syncFailures.value[id] = error instanceof Error ? error.message : '同步失败';
    }
  }

  function clearBranchSync(id: string) {
    delayed.delete(id);
    if (!delayed.size) recovery.reset();
    syncingBranches.value.delete(id);
    bufferedEventsByBranch.delete(id);
    delete syncFailures.value[id];
  }

  function endConnection() {
    connection++;
    reconnectDirectory = undefined;
    delayed.clear();
    recovery.reset();
    if (useProjectStore(pinia).branchSync) {
      const branches = useBranchStore(pinia);
      for (const id of subscribedBranchSet) branches.detachRead(id);
      branches.invalidateVersions();
    }
    resyncingRuns.clear();
    syncingBranches.value.clear();
    bufferedEventsByBranch.clear();
    syncFailures.value = {};
  }

  // Each acknowledgement starts a new snapshot boundary. The queue identity also
  // invalidates a pending response after unsubscribe, reconnect or manual retry.
  async function syncBranchAfterSubscribed(branchId: string, replace = false) {
    if (knownDeletedBranchIds.value[branchId] || !subscribedBranchSet.has(branchId)) return;
    delayed.delete(branchId);
    if (bufferedEventsByBranch.has(branchId)) replace = true;
    const queue: WsTaskEvent[] = [];
    bufferedEventsByBranch.set(branchId, queue);
    syncingBranches.value.add(branchId);
    delete syncFailures.value[branchId];
    const current = () => bufferedEventsByBranch.get(branchId) === queue;
    if (useBranchStore(pinia).branchesById[branchId]?.harness_id !== null)
      void useUsageStore(pinia).fetchBranchUsage(branchId, replace);
    try {
      if (reconnectDirectory) await reconnectDirectory;
      if (!current()) return;
      let active: RunSnapshot | null;
      if (useProjectStore(pinia).branchSync) {
        active = await useBranchStore(pinia).syncSubscription(branchId, replace);
      } else {
        const request = getApiClient(pinia)
          .getBranch(branchId)
          .then((detail) => {
            if (!current()) throw new DOMException('订阅已更新', 'AbortError');
            return detail;
          });
        const [detail] = await Promise.all([request, branchRefreshHook?.(branchId, request)]);
        active = detail.active_run;
      }
      if (!current()) return;
      if (active) {
        applyRunSnapshot(active);
      } else {
        const prior = activeRunIdByBranch.value[branchId];
        if (prior) {
          // The branch already includes the final version. Only settle its local
          // run here, without scheduling a second read of the same branch.
          const last = await snapshotFor(prior);
          if (last.run_id !== prior || last.branch_id !== branchId) throw new Error('回答同步失败');
          if (current() && activeRunIdByBranch.value[branchId] === prior) {
            applyRunSnapshot(last);
            // Background subscriptions only read activity, never the final preview.
            useBranchStore(pinia).invalidatePreview(branchId);
          }
        }
      }
      if (!current()) return;
      clearBranchSync(branchId);
      for (const event of queue) applyOrderedTaskEvent(event);
    } catch (err) {
      if (!current()) return;
      // Keep this branch unsynchronised. Retry always starts with a fresh snapshot.
      bufferedEventsByBranch.delete(branchId);
      recoverBranchSync(branchId, err);
    }
  }

  // Unlike a known sequence gap, silence alone must not block incoming events.
  async function checkQuietRun(run: RunSnapshot) {
    const { branch_id: id, run_id: runId } = run;
    const epoch = connection;
    const current = () =>
      epoch === connection &&
      device.live() &&
      subscribedBranchSet.has(id) &&
      !syncingBranches.value.has(id) &&
      !resyncingRuns.has(runId) &&
      useBranchStore(pinia).isVisiblyViewing(id) &&
      getActiveRunForBranch(id) === run;
    if (!current()) return;
    const snapshot = await snapshotFor(runId);
    if (!current() || snapshot.run_id !== runId || snapshot.branch_id !== id) return;
    if (snapshot.seq <= run.seq && isUnfinishedStatus(snapshot.visible_status)) return;

    applyRunSnapshot(snapshot);
    if (!isUnfinishedStatus(snapshot.visible_status)) {
      await syncBranchAfterSubscribed(id);
    } else if (wsState.value === 'connected') {
      // HTTP advanced while the same socket missed the entire quiet interval.
      getWsClient(pinia).reconnect();
    }
  }

  function syncVisibleBranches(force = false) {
    const reads = [...subscribedBranchSet]
      .filter((id) => force || !syncingBranches.value.has(id) || syncFailures.value[id])
      .map((id) => syncBranchAfterSubscribed(id, force));
    return Promise.all(reads);
  }

  function handleWsEvent(event: WsServerEvent): void {
    if (!device.live()) return;
    if (event.type === 'timeline.batch' || event.type === 'timeline.invalidate') {
      const branch = event.type === 'timeline.batch' ? event.head.branch_id : event.branch_id;
      if (subscribedBranchSet.has(branch) && !knownDeletedBranchIds.value[branch])
        useTimelineStore(pinia).ingest(event);
      return;
    }
    const treeStore = useTreeStore(pinia);
    const usageStore = useUsageStore(pinia);

    if (event.type === 'approval_mode.changed') {
      const settings = useSettingsStore(pinia);
      if ((settings.accountSettings?.settings_revision ?? 0) < event.settings_revision)
        void settings.refreshSettings().catch(() => {});
      return;
    }
    if (event.type === 'capabilities.changed') {
      void useSettingsStore(pinia)
        .refreshCapabilities()
        .catch(() => {});
      return;
    }
    if (event.type === 'queue.changed') {
      useBranchStore(pinia).queueChanged(event);
      return;
    }
    if (event.type === 'machine.activity') {
      machineActivity.value = event;
      return;
    }
    if (event.type === 'sidebar.used') {
      useProjectStore(pinia).noteUsage(event);
      return;
    }
    if (event.type === 'catalog.changed') {
      useProjectStore(pinia).invalidate(event);
      return;
    }
    if (event.type === 'branch.unread') {
      const branchStore = useBranchStore(pinia);
      const autoRead = Boolean(event.unread && branchStore.isVisiblyViewing(event.branch_id));
      if (autoRead) {
        branchStore.markBranchRead(event.branch_id, event.event_version);
      }
      const isDescendant =
        treeStore.summaries[event.tree_id]?.root_branch_id !== undefined &&
        treeStore.summaries[event.tree_id]?.root_branch_id !== event.branch_id;
      const effectiveEvent = autoRead
        ? {
            ...event,
            unread: null,
            project_unread_danger: Math.max(
              0,
              event.project_unread_danger - (event.unread === 'danger' ? 1 : 0),
            ),
            project_unread_completed: Math.max(
              0,
              event.project_unread_completed - (event.unread === 'completed' ? 1 : 0),
            ),
            tree_unread_descendant_danger: Math.max(
              0,
              event.tree_unread_descendant_danger -
                (isDescendant && event.unread === 'danger' ? 1 : 0),
            ),
            tree_unread_descendant_completed: Math.max(
              0,
              event.tree_unread_descendant_completed -
                (isDescendant && event.unread === 'completed' ? 1 : 0),
            ),
          }
        : event;
      useProjectStore(pinia).applyBranchUnread(effectiveEvent);
      treeStore.applyBranchUnread(effectiveEvent);
      branchStore.applyBranchUnread(effectiveEvent);
      if (
        event.active_run &&
        branchStore.questionQueues[event.branch_id] &&
        getActiveRunForBranch(event.branch_id)?.run_id !== event.active_run.run_id
      )
        void branchStore.refreshBranchIfLoaded(event.branch_id);
      return;
    }
    if (event.type === 'subscribed') {
      for (const branchId of event.branch_ids) void syncBranchAfterSubscribed(branchId);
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
        .catch(() => useProjectStore(pinia).invalidate());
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
      event.type !== 'run.guidance' &&
      event.type !== 'run.delta' &&
      event.type !== 'run.replace' &&
      event.type !== 'run.status' &&
      event.type !== 'approval.requested'
    )
      return;
    // 任务事件（run.delta / run.replace / run.status / approval.requested）
    if (knownDeletedBranchIds.value[event.branch_id]) return;

    if (syncingBranches.value.has(event.branch_id)) {
      bufferedEventsByBranch.get(event.branch_id)?.push(event);
      return;
    }

    applyOrderedTaskEvent(event);
  }

  function initWs(): void {
    if (!device.live()) return;
    const ws = getWsClient(pinia);
    wsState.value = ws.getState();

    if (!unsubEvent) {
      unsubEvent = ws.onEvent(handleWsEvent);
    }
    if (!unsubState) {
      unsubState = ws.onStateChange((next) => {
        if (next !== 'connected') endConnection();
        else wakeCommandReads();
        if (next === 'connected' && wsState.value !== 'reconnecting') {
          // A startup check can finish between the first HTTP snapshot and WS registration.
          const settings = useSettingsStore(pinia);
          if (
            [...settings.registered.values()].some(
              (h) => h.catalog_state === 'loading' || h.catalog_state === 'refreshing',
            )
          )
            void settings.refreshCapabilities().catch(() => {});
        }
        if (next === 'connected' && wsState.value === 'reconnecting') {
          for (const id of subscribedBranchSet) syncingBranches.value.add(id);
          // 重载后服务端序号重新计数，订阅确认后重新读取各分支快照。
          useUsageStore(pinia).reconnect();
          useBranchStore(pinia).flushPendingReadMarks();
          void useSettingsStore(pinia).refreshSettings().catch(() => {});
          void useSettingsStore(pinia)
            .refreshCapabilities()
            .catch(() => {});
          const projects = useProjectStore(pinia);
          projects.invalidate();
          const negotiated = projects.refresh();
          reconnectDirectory = negotiated;
          const clearNegotiation = () => {
            if (reconnectDirectory === negotiated) reconnectDirectory = undefined;
          };
          void negotiated.then(clearNegotiation, clearNegotiation);
        }
        wsState.value = next;
      });
    }
    if (subscribedBranchSet.size) ws.setSubscriptions([...subscribedBranchSet]);
    ws.connect();
  }

  function disposeWs(): void {
    endConnection();
    if (unsubEvent) {
      unsubEvent();
      unsubEvent = null;
    }
    if (unsubState) {
      unsubState();
      unsubState = null;
    }
    getWsClient(pinia).disconnect();
    wsState.value = getWsClient(pinia).getState();
  }

  function syncSubscriptions(branchIds: string[]) {
    if (!device.live()) return [];
    if (!activeMachine.value) branchIds=[];
    const filtered = Array.from(
      new Set(branchIds.filter((id) => Boolean(id) && !knownDeletedBranchIds.value[id])),
    );
    for (const id of subscribedBranchSet)
      if (!filtered.includes(id)) {
        if (useProjectStore(pinia).branchSync && bufferedEventsByBranch.has(id))
          useBranchStore(pinia).detachRead(id);
        clearBranchSync(id);
      }
    const added = filtered.filter((id) => !subscribedBranchSet.has(id));
    subscribedBranchSet = new Set(filtered);
    getWsClient(pinia).setSubscriptions(filtered);
    return added;
  }

  async function registerNewRun(
    runId: string,
    receipt?: { branch_id: string; answer_version_id: string },
    messageId?: string,
  ): Promise<RunSnapshot> {
    const epoch = lastReset;
    const snap = await snapshotFor(runId);
    if (epoch !== lastReset || !device.live()) throw new DOMException('任务已失效', 'AbortError');
    if (
      snap.run_id !== runId ||
      (receipt &&
        (snap.answer_version_id !== receipt.answer_version_id ||
          snap.branch_id !== receipt.branch_id ||
          (messageId && snap.message_id !== messageId)))
    ) {
      throw new Error('服务器返回异常，请刷新重试');
    }
    applyRunSnapshot(snap);
    return snap;
  }

  function cancelRun(
    runId: string,
    branch = runsById.value[runId]?.branch_id,
  ): Promise<RunSnapshot> {
    const pending = cancellations.get(runId);
    if (pending) return pending;
    // Capture what was on screen before any reactive cancellation or flush.
    const displayed = stopping.value[runId]?.displayed ?? displayedSeqByRunId.value[runId] ?? 0;
    clearStream(runId);
    stopping.value[runId] = { branch, displayed };
    const intent = stopping.value[runId];
    locallyCancelledRunIds.value[runId] = true;
    const api = getApiClient(pinia);
    const projects = useProjectStore(pinia);
    const library = projects.libraryId;
    const current = () =>
      device.live() && projects.libraryId === library && stopping.value[runId] === intent;
    const checked = (snapshot: RunSnapshot) => {
      if (snapshot.run_id !== runId || (branch && snapshot.branch_id !== branch))
        throw new Error('任务状态不匹配');
      return snapshot;
    };
    const stop = async () => {
      try {
        const result = await recoverStop(
          async () => checked(await api.cancelRun(runId, { displayed_seq: displayed })),
          async () => checked(await api.getRun(runId)),
          (state) => {
            const known = runsById.value[runId];
            return (!known || isUnfinishedStatus(known.visible_status)) &&
              known?.visible_status !== 'cancelling' &&
              ['queued', 'running'].includes(state.visible_status);
          },
          current,
        );
        if (!current()) return runsById.value[runId] ?? result;
        applyRunSnapshot(result);
        const snapshot = runsById.value[runId] ?? result;
        if (['queued', 'running'].includes(snapshot.visible_status)) {
          // The server still shows the active task. Restore normal controls.
          delete stopping.value[runId];
          delete locallyCancelledRunIds.value[runId];
        } else {
          settleStop(runId, snapshot.visible_status, true);
          if (!isUnfinishedStatus(snapshot.visible_status)) void branchRefreshHook?.(snapshot.branch_id);
        }
        return snapshot;
      } catch (error) {
        const latest = runsById.value[runId];
        if (latest && !isUnfinishedStatus(latest.visible_status)) {
          settleStop(runId, latest.visible_status, true);
          return latest;
        }
        if (current()) {
          delete stopping.value[runId];
          delete locallyCancelledRunIds.value[runId];
        }
        throw error;
      }
    };
    const request = stop().finally(() => {
      if (cancellations.get(runId) === request) cancellations.delete(runId);
    });
    cancellations.set(runId, request);
    return request;
  }

  async function replyApproval(
    approvalId: string,
    runId: string,
    decision: 'allow_once' | 'allow_always' | 'deny',
  ): Promise<void> {
    const epoch = lastReset;
    if (!device.live()) return;
    await getApiClient(pinia).replyApproval(approvalId, { decision });
    if (!device.live() || epoch !== lastReset) return;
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
    const removed = new Set(branchIds);
    for (const id of branchIds) {
      removedAt.set(id, ++lifetime);
      knownDeletedBranchIds.value[id] = true;
      clearBranchSync(id);
      subscribedBranchSet.delete(id);
      useTimelineStore(pinia).drop(id);
      delete activeRunIdByBranch.value[id];
    }
    for (const [id, pending] of resyncingRuns) {
      if (pending.events.some((event) => removed.has(event.branch_id))) resyncingRuns.delete(id);
    }
    for (const id of new Set([...Object.keys(runsById.value), ...Object.keys(stopping.value)])) {
      const branch = runsById.value[id]?.branch_id ?? stopping.value[id]?.branch;
      if (!branch || !removed.has(branch)) continue;
      delete stopping.value[id];
      delete locallyCancelledRunIds.value[id];
      delete runsById.value[id];
      delete displayedSeqByRunId.value[id];
      delete renderEpoch.value[id];
      streams.delete(id);
      cancellations.delete(id);
      resyncingRuns.delete(id);
    }
    getWsClient(pinia).unsubscribe(branchIds);
  }

  function resetAll(): void {
    machineActivity.value = undefined;
    removedAt.clear();
    lastReset = ++lifetime;
    useTimelineStore(pinia).reset();
    runsById.value = {};
    activeRunIdByBranch.value = {};
    displayedSeqByRunId.value = {};
    streams.clear();
    renderEpoch.value = {};
    stopping.value = {};
    cancellations.clear();
    locallyCancelledRunIds.value = {};
    knownDeletedBranchIds.value = {};
    endConnection();
    subscribedBranchSet.clear();
    getWsClient(pinia).setSubscriptions([]);
  }

  function resetAllAndReconnect(): void {
    resetAll();
    getWsClient(pinia).reconnect();
  }

  return {
    machineActivity,
    wsState,
    syncingBranches,
    syncFailures,
    syncVisibleBranches,
    checkQuietRun,
    retrySync: (id: string) => syncBranchAfterSubscribed(id, true),
    runsById,
    activeRunIdByBranch,
    displayedSeqByRunId,
    renderEpoch,
    streamEdges,
    trackStream,
    stopping,
    stoppingRun,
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
    resetAll,
    resetAllAndReconnect,
  };
});
