import { computed, onScopeDispose, reactive, ref, shallowReactive, watch } from 'vue';
import { useAuthStore } from '@/stores/auth';
import { useAcceptance, type Item, type Job, type Publication } from './useAcceptance';
import type { ProgramStatus } from './usePrograms';

export function pendingStage(stage: string) {
  return ['queued', 'discovering', 'verifying', 'testing', 'cleaning', 'needs_choice'].includes(
    stage,
  );
}

export interface QueueEntry {
  jobId: string;
  item: Item;
}
type Choice = 'confirm' | 'download' | 'recheck';

// Jobs are transport and revision boundaries. Only an item's own stage controls
// whether that Harness can be queued again, even inside a running batch.
export function useAcceptanceQueue(targets: () => string[]) {
  const auth = useAuthStore();
  const api = useAcceptance();
  const repositorySync = ref(false);
  const jobs = shallowReactive(new Map<string, Job>());
  const active = computed(() => [...jobs.values()].filter((job) => job.state === 'running'));
  const batches = reactive(new Set<string>());
  const starting = reactive(new Set<string>());
  const changing = reactive(new Set<string>());
  const errors = reactive(new Map<string, string>());
  const restoring = reactive(new Map<string, Promise<boolean>>());
  const pending = new Map<string, Promise<void>>();
  const writes = new Map<string, Promise<void>>();
  let ready = Promise.resolve(false);
  let disposed = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let opened = false;
  const publications = shallowReactive(new Map<string, Publication>());
  const publishing = computed(() =>
    [...publications.values()].filter((p) =>
      p.scope === 'instance'
        ? ['pending', 'signing', 'committed'].includes(p.state)
        : p.items.some((item) => item.state === 'pending'),
    ),
  );
  function track(publication: Publication) {
    if (!disposed) publications.set(publication.id, publication);
  }

  // Keep every pending item (including jobs submitted from another device),
  // otherwise show the most recent result for each program.
  const queued = computed(() =>
    active.value.flatMap((job) =>
      job.items.filter((i) => pendingStage(i.stage)).map((item) => ({ jobId: job.id, item })),
    ),
  );
  const entries = computed(() => {
    const latest = new Map<string, QueueEntry>();
    for (const job of [...jobs.values()].sort((a, b) => a.created_at - b.created_at)) {
      for (const item of job.items) latest.set(item.harness_id, { jobId: job.id, item });
    }
    return [...latest].flatMap(([id, entry]) => {
      const activeItems = queued.value.filter(({ item }) => item.harness_id === id);
      return activeItems.length ? activeItems : [entry];
    });
  });
  function remember(job: Job, batch = false) {
    if (disposed) return;
    if (batch || job.items.length > 1) batches.add(job.id);
    const previous = jobs.get(job.id);
    if (!previous || previous.revision <= job.revision) jobs.set(job.id, job);
  }
  function read(id: string) {
    return load<Job>('/jobs/' + id, remember);
  }
  function refreshPublication(previous: Publication) {
    return load<Publication>('/publications/' + previous.id, (next) => {
      if (publications.get(previous.id) === previous) track(next);
    });
  }
  function load<T>(path: string, accept: (value: T) => void) {
    if (!pending.has(path)) {
      pending.set(
        path,
        api
          .get<T>(path)
          .then(accept)
          .finally(() => pending.delete(path)),
      );
    }
    return pending.get(path)!;
  }
  function restore(target: string, request: Promise<ProgramStatus>) {
    const current = request
      .then(async ({ qualification }) => {
        if (disposed || !qualification) return false;
        repositorySync.value = !!qualification.repository_sync;
        const ids = new Set(qualification.active_job_ids);
        if (qualification.job_id) ids.add(qualification.job_id);
        await Promise.all([...ids].filter((id) => !jobs.has(id)).map(read));
        if (ready === current) errors.delete('restore');
        return true;
      })
      .catch(() => {
        if (ready === current && !disposed)
          errors.set('restore', '未能恢复验收队列，请重新选择程序。');
        return false;
      })
      .finally(() => {
        if (restoring.get(target) === current) restoring.delete(target);
      });
    restoring.set(target, current);
    ready = current;
  }
  async function openBatch() {
    if (opened) return;
    opened = true;
    const initial = ready;
    if (
      (await initial) &&
      ready === initial &&
      !batches.size &&
      !active.value.length &&
      !starting.size
    )
      await start('all');
  }
  function schedule() {
    clearTimeout(timer);
    if (
      disposed ||
      document.hidden ||
      auth.masked ||
      (!active.value.length && !publishing.value.length)
    )
      return;
    timer = setTimeout(() => {
      // A slow read should not hold up progress for unrelated jobs.
      void Promise.allSettled([
        ...active.value.map(({ id }) => read(id)),
        ...publishing.value.map(refreshPublication),
      ]);
      schedule();
    }, 1600);
  }
  watch([() => active.value.length, () => publishing.value.length, () => auth.masked], schedule);
  document.addEventListener('visibilitychange', schedule);
  onScopeDispose(() => {
    disposed = true;
    clearTimeout(timer);
    document.removeEventListener('visibilitychange', schedule);
  });

  function inQueue(target: string) {
    return queued.value.some(({ item }) => item.harness_id === target);
  }
  function available(id: string) {
    const switching = publishing.value.some(
      (p) => p.scope === 'instance' && p.items.some((item) => item.harness_id === id),
    );
    return !switching && !restoring.has(id) && !starting.has(id) && !inQueue(id);
  }
  function canStart(target: string) {
    if (disposed || auth.masked) return false;
    return target === 'all' ? !restoring.size && targets().some(available) : available(target);
  }
  async function start(
    target: string,
    force = false,
    version?: string,
    versions?: Record<string, string>,
  ) {
    if (!canStart(target)) return;
    const all = targets();
    const ids = target === 'all' ? all.filter(available) : [target];
    const full = target === 'all' && ids.length === all.length;
    for (const id of ids) {
      starting.add(id);
      errors.delete(id);
    }
    errors.delete(target);
    try {
      const job = await api.post<Job>('/jobs', {
        targets: full ? 'all' : ids.map((harness_id) => ({ harness_id, version, versions })),
        force,
      });
      remember(job, full);
    } catch (e) {
      errors.set(
        target,
        (version || versions) && (e as { status?: number })?.status === 422
          ? '请先核对官方版本号，当前格式无法用于下载。'
          : '未能启动验收，请核对程序和验收环境后重试。',
      );
    } finally {
      for (const id of ids) starting.delete(id);
    }
  }

  // Serialize writes to the same revision only. A late poll, a sibling's
  // progress or another device must never redirect a choice to a new candidate.
  function change(jobId: string, items: Item[], action: Choice | 'cancel' | 'cancelBatch') {
    const ids = items.map((item) => item.id);
    if (!ids.length || ids.some((id) => changing.has(id))) return;
    const key = action === 'cancelBatch' ? 'all' : items[0].harness_id;
    errors.delete(key);
    ids.forEach((id) => changing.add(id));
    const url = '/jobs/' + jobId;
    const operation = (writes.get(jobId) ?? Promise.resolve())
      .then(async () => {
        for (let attempt = 0; attempt < 2; attempt++) {
          if (disposed || auth.masked) return;
          const job = jobs.get(jobId)!;
          const item = job.items.find((i) => ids.includes(i.id) && cancellable(i));
          if (!item) return;
          const cancel = action === 'cancel' || action === 'cancelBatch';
          if (
            !cancel &&
            (item.stage !== 'needs_choice' ||
              !item.candidates.length ||
              item.candidate_id !== items[0].candidate_id)
          )
            return;
          try {
            const body = cancel
              ? action === 'cancelBatch'
                ? {}
                : { item_id: item.id }
              : { item_id: item.id, candidate_id: item.candidate_id, action };
            remember(
              await api.post<Job>(url + (cancel ? '/cancel' : '/choose'), body, 202, job.revision),
            );
            return;
          } catch (e) {
            if (attempt || (e as { code?: string })?.code !== 'REVISION_CONFLICT') throw e;
            remember(await api.get<Job>(url));
          }
        }
      })
      .catch(() => {
        errors.set(key, '操作未完成，请核对最新进度后重试。');
      })
      .finally(() => {
        ids.forEach((id) => changing.delete(id));
        if (writes.get(jobId) === operation) writes.delete(jobId);
      });
    writes.set(jobId, operation);
    return operation;
  }
  function cancellable(item: Item) {
    return pendingStage(item.stage) && item.stage !== 'cleaning';
  }
  function cancel(entry: QueueEntry) {
    return change(entry.jobId, [entry.item], 'cancel');
  }
  function cancelBatch(job: Job) {
    if (batches.has(job.id)) return change(job.id, job.items.filter(cancellable), 'cancelBatch');
  }
  function choose(entry: QueueEntry, action: Choice = 'confirm') {
    return change(entry.jobId, [entry.item], action);
  }
  return reactive({
    repositorySync,
    active,
    batches,
    entries,
    queued,
    starting,
    changing,
    errors,
    publications,
    publishing,
    track,
    restore,
    remember,
    inQueue,
    canStart,
    start,
    openBatch,
    cancellable,
    cancel,
    cancelBatch,
    choose,
  });
}
export type AcceptanceQueueState = ReturnType<typeof useAcceptanceQueue>;
