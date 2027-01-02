import { defineStore, getActivePinia } from 'pinia';
import { shallowReactive } from 'vue';
import { getApiClient } from '@/api/transport';
import { recoverRead } from '@/lib/readRecovery';
import { applyBatch, snapshotPage } from '@/engine/timeline';
import type { Batch, Invalidate, Snapshot, Delta, Page, Ref, InteractionDetail, ToolDetail } from '@/types/timeline';
import { generateUuid } from '@/lib/utils';

export const useTimelineStore = defineStore('timeline', () => {
  const pinia = getActivePinia();
  const workspaces = shallowReactive<
    Record<string, import('@/types/api').WorkingDirectory & { project_id: string }>
  >({});
  const views = shallowReactive<Record<string, Snapshot>>({});
  const buffered = new Map<string, Map<number, Batch>>();
  const reads = new Map<string, AbortController>();
  const epochs = new Map<string, Set<string>>();
  let publish: ((s: Snapshot) => void) | undefined;
  function listen(fn: (s: Snapshot) => void) {
    publish = fn;
  }

  function drop(branch: string) {
    delete workspaces[branch];
    for (const view of Object.values(views))
      if (view.head.branch_id === branch) {
        const id = view.execution_id;
        reads.get(id)?.abort();
        reads.delete(id);
        buffered.delete(id);
        epochs.delete(id);
        delete views[id];
      }
  }

  function reset() {
    reads.forEach((c) => c.abort());
    reads.clear();
    buffered.clear();
    epochs.clear();
    for (const key in workspaces) delete workspaces[key];
    for (const key in views) delete views[key];
  }

  function accept(s: Snapshot) {
    const id = s.execution_id;
    const old = views[id];
    if (epochs.get(id)?.has(s.epoch)) return;
    if (old?.epoch === s.epoch && old.cursor >= s.cursor) return;
    snapshotPage(s);
    if (old && old.epoch !== s.epoch) {
      const retired = epochs.get(id) ?? new Set();
      retired.add(old.epoch);
      epochs.set(id, retired);
    }
    views[id] = s;
    publish?.(s);
    drain(id);
  }

  function drain(id: string) {
    const frames = buffered.get(id);
    if (!frames) return;
    const current = views[id];
    for (const [cursor, frame] of frames) {
      if (current && (cursor <= current.cursor || current.epoch !== frame.epoch))
        frames.delete(cursor);
    }
    let cursor = (current?.cursor ?? 0) + 1;
    while (frames.has(cursor)) {
      const batch = frames.get(cursor)!;
      views[id] = applyBatch(views[id], batch);
      publish?.(views[id]);
      frames.delete(cursor++);
    }
    if (!frames.size) buffered.delete(id);
  }

  async function sync(id: string, force = false, older = false) {
    const api = getApiClient(pinia);
    if (!api.execution || (reads.has(id) && !force)) return;
    const ctrl = new AbortController();
    reads.get(id)?.abort();
    reads.set(id, ctrl);
    const live = () => reads.get(id) === ctrl && !ctrl.signal.aborted;
    try {
      while (live()) {
        const old = views[id];
        const params =
          !force && old
            ? '?epoch=' +
              encodeURIComponent(old.epoch) +
              (older ? '&before=' + old.before : '&after=' + old.cursor)
            : '';
        const response = await recoverRead(
          () =>
            api.execution!<Snapshot | Delta | Page>(
              id,
              'timeline' + params,
              undefined,
              ctrl.signal,
            ),
          live,
        );
        if (!live() || response.execution_id !== id) return;
        if (response.mode === 'snapshot') {
          accept(response);
          return;
        }
        const local = views[id];
        if (!local || response.epoch !== local.epoch) return;
        if (response.mode === 'older') {
          if (local.cursor !== response.cursor) {
            if (local.cursor < response.cursor) older = false;
            continue;
          }
          const items = new Map(
            [...response.items, ...local.items].map((item) => [item.item_id, item]),
          );
          views[id] = snapshotPage({
            ...local,
            items: [...items.values()].sort((a, b) => a.position - b.position),
            before: response.before,
          });
          return;
        }
        for (const frame of response.batches) ingest(frame);
        if (views[id].cursor >= response.head_cursor && !buffered.has(id)) return;
        if (old.cursor === views[id].cursor) force = true;
      }
    } catch {
      // A failed read never clears an already visible response.
    } finally {
      if (live()) reads.delete(id);
    }
  }

  function cancelExecution(id: string) {
    return getApiClient(pinia).execution!(id, 'cancel', { operation_id: generateUuid() });
  }

  function stopJob(id: string, job: string) {
    return getApiClient(pinia).execution!(id, 'jobs/' + encodeURIComponent(job) + '/stop', {
      operation_id: generateUuid(),
    });
  }

  function readInteraction(id: string, interaction: string, signal: AbortSignal) {
    const path = 'interactions/' + encodeURIComponent(interaction);
    return getApiClient(pinia).execution!<InteractionDetail>(id, path, undefined, signal);
  }

  function replyToInteraction(
    id: string,
    interaction: string,
    answers: Record<string, string | string[]>,
  ) {
    const path = 'interactions/' + encodeURIComponent(interaction) + '/reply';
    return getApiClient(pinia).execution!(id, path, { operation_id: generateUuid(), answers });
  }

  function readToolDetail(
    id: string,
    item: string,
    revision: number,
    offset: number,
    signal: AbortSignal,
  ) {
    const path = `items/${encodeURIComponent(item)}/detail?revision=${revision}&offset=${offset}`;
    return getApiClient(pinia).execution!<ToolDetail>(id, path, undefined, signal);
  }

  function readImage(id: string, media: string, variant: 'thumb' | 'original', signal: AbortSignal) {
    return getApiClient(pinia).executionMedia!(id, media, variant, signal);
  }

  async function previewImage(
    id: string,
    media: string,
    variant: 'thumb' | 'original',
    signal: AbortSignal,
  ) {
    const api = getApiClient(pinia);
    if (!api.executionMedia) return;
    return recoverRead(() => api.executionMedia!(id, media, variant, signal), () => !signal.aborted);
  }

  function ingest(frame: Batch | Invalidate) {
    const id = frame.execution_id;
    const old = views[id];
    if (epochs.get(id)?.has(frame.epoch)) return;
    if (old && old.epoch !== frame.epoch) {
      void sync(id, true);
      return;
    }
    if (frame.to_cursor <= (old?.cursor ?? 0)) return;
    if (frame.type === 'timeline.invalidate') {
      void sync(id, true);
      return;
    }
    const frames = buffered.get(id) ?? new Map<number, Batch>();
    const prior = frames.get(frame.to_cursor);
    if ((prior && JSON.stringify(prior) !== JSON.stringify(frame)) || frames.size >= 128) {
      buffered.delete(id);
      void sync(id, true);
      return;
    }
    frames.set(frame.to_cursor, frame);
    buffered.set(id, frames);
    try {
      drain(id);
    } catch {
      buffered.delete(id);
      void sync(id, true);
      return;
    }
    if (frames.size) {
      if (new TextEncoder().encode(JSON.stringify([...frames.values()])).byteLength > 1024 * 1024) {
        buffered.delete(id);
        void sync(id, true);
      } else void sync(id);
    }
  }

  function hydrate(refs?: Ref[], snapshots?: Snapshot[]) {
    if (!refs) return;
    for (const s of snapshots ?? []) {
      try {
        accept(s);
      } catch {
        void sync(s.execution_id, true);
      }
    }
    for (const r of refs) {
      const view = views[r.execution_id];
      if (!view || view.epoch !== r.epoch || view.cursor < r.cursor) void sync(r.execution_id);
    }
  }
  return {
    views,
    workspaces,
    drop,
    reset,
    sync,
    ingest,
    hydrate,
    listen,
    cancelExecution,
    stopJob,
    readInteraction,
    replyToInteraction,
    readToolDetail,
    readImage,
    previewImage,
  };
});
