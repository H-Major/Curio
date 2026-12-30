import { getActivePinia } from 'pinia';
import { ref } from 'vue';
import { getApiClient } from '@/api/transport';
import { createIdempotencyKey } from '@/api/idempotency';
import { ApiError } from '@/api/errors';
import { useCommandRecovery } from '@/lib/commandRecovery';
import { useProjectStore } from '@/stores/project';
import type { QueueCommand, QueueMeta, QueueReceipt, QueueSnapshot } from '@/types/api';
import type { QueueChanged } from '@/types/ws';

// Snapshots and command ownership are independent of the streaming answer.
// A lost HTTP response never makes the browser dispatch a second write.
export function useQuestionQueue(live: () => boolean, moved: (event: QueueChanged) => void) {
  const pinia=getActivePinia();
  const {readForCommand} = useCommandRecovery(pinia);
  const snapshots = ref<Record<string, QueueSnapshot>>({});
  const busy = ref<Record<string, string>>({});
  const versions = ref<Record<string, number>>({});
  const reads = new Map<string, { revision: number | undefined; work?: Promise<void> }>();
  const scopes = new Map<string, object>();

  function scope(id: string) {
    const marker = scopes.get(id) ?? {};
    scopes.set(id, marker);
    const library = useProjectStore(pinia).libraryId;
    return () => live() && scopes.get(id) === marker && library === useProjectStore(pinia).libraryId;
  }

  function refresh(id: string, force = false) {
    const revision = versions.value[id];
    const pending = reads.get(id);
    if (!force && pending && pending.revision === revision) return pending.work;
    const marker = { revision, work: undefined as Promise<void> | undefined };
    reads.set(id, marker);
    marker.work = readSnapshot(id, marker);
    return marker.work;
  }

  async function readSnapshot(id: string, marker: object) {
    const valid = scope(id);
    const current = () => valid() && reads.get(id) === marker;
    try {
      const data = await readForCommand(() => getApiClient(pinia).questionQueue(id), current);
      if (
        !current() ||
        data.branch_id !== id ||
        (useProjectStore(pinia).libraryId && data.library_id !== useProjectStore(pinia).libraryId) ||
        data.queue_revision < (versions.value[id] ?? 0)
      )
        return;
      versions.value[id] = data.queue_revision;
      snapshots.value[id] = data;
    } catch {
      // The next authorized branch snapshot or visibility change reconciles it.
    } finally {
      if (current()) reads.delete(id);
    }
  }

  function observe(id: string, hint: QueueMeta) {
    if (hint.queue_revision === undefined || hint.queue_revision < (versions.value[id] ?? 0))
      return;
    versions.value[id] = hint.queue_revision;
    if (!hint.has_queue_items) {
      reads.delete(id);
      delete snapshots.value[id];
    } else if (hint.queue_revision !== snapshots.value[id]?.queue_revision) void refresh(id);
  }

  function changed(event: QueueChanged) {
    if (event.moved_to_branch_id && event.item_id) moved(event);
    observe(event.branch_id, event);
  }

  async function commit(id: string, cmd: QueueCommand) {
    const api = getApiClient(pinia);
    const current = scope(id);
    const key = createIdempotencyKey('queue');
    const operation: QueueReceipt['operation'] = ('queue_' +
      cmd.action) as QueueReceipt['operation'];
    if (busy.value[id]) throw new Error('正在处理上一条排队操作');
    busy.value[id] = 'item' in cmd ? cmd.item : cmd.action;
    let accepted = false;
    try {
      let receipt: QueueReceipt;
      try {
        receipt = await api.queueCommand(id, cmd, versions.value[id] ?? 0, key);
        if (!receipt?.request_id || receipt.operation !== operation || receipt.branch_id !== id)
          throw new Error('回执不完整');
      } catch (err) {
        if (err instanceof ApiError && err.status && err.status < 500 && !err.ambiguous) throw err;
        const check = await readForCommand(() => api.queueReceipt(id, operation, key), current);
        if (
          check.status !== 'accepted' ||
          check.receipt.operation !== operation ||
          check.receipt.branch_id !== id
        )
          throw err;
        receipt = check.receipt;
      }
      if (!current()) return;
      versions.value[id] = Math.max(versions.value[id] ?? 0, receipt.queue_revision);
      accepted = true;
      return receipt;
    } finally {
      if (current()) {
        delete busy.value[id];
        if (!accepted || snapshots.value[id]?.queue_revision !== versions.value[id])
          void refresh(id, !accepted);
      }
    }
  }

  function clear(id: string) {
    scopes.delete(id);
    reads.delete(id);
    delete snapshots.value[id];
    delete busy.value[id];
    delete versions.value[id];
  }
  function reset() {
    scopes.clear();
    reads.clear();
    versions.value = {};
    snapshots.value = {};
    busy.value = {};
  }
  return { snapshots, busy, versions, refresh, observe, changed, commit, clear, reset };
}
