import { computed, onScopeDispose, reactive, ref, shallowReactive, watch } from 'vue';
import { useAuthStore } from '@/stores/auth';
import { useAcceptance, type Job } from './useAcceptance';
import type { ProgramStatus } from './usePrograms';

export function pendingStage(stage: string) {
  return ['queued', 'discovering', 'verifying', 'testing', 'cleaning', 'needs_choice'].includes(
    stage,
  );
}

// One queue per open settings category. A batch can be the latest job for
// several Harnesses. Changing tabs must neither restart it nor change its scope.
export function useAcceptanceQueue() {
  const auth = useAuthStore();
  const api = useAcceptance();
  const jobs = shallowReactive(new Map<string, Job>());
  const active = computed(() => [...jobs.values()].filter((job) => job.state === 'running'));
  const starting = ref('');
  const error = ref('');
  const restoring = ref(false);
  let ready = Promise.resolve(false);
  const batches = reactive(new Set<string>());
  const pending = new Map<string, Promise<void>>();
  let disposed = false;
  let timer: ReturnType<typeof setTimeout> | undefined;

  function remember(job: Job, all = false) {
    if (disposed) return;
    if (all || job.items.length > 1) batches.add(job.id);
    const previous = jobs.get(job.id);
    if (!previous || previous.revision <= job.revision) jobs.set(job.id, job);
  }
  function scope(job: Job) {
    return batches.has(job.id) ? 'all' : job.items[0].harness_id;
  }
  function latest(target: string) {
    return (
      active.value.find((job) => scope(job) === target) ??
      [...jobs.values()]
        .reverse()
        .sort((a, b) => b.created_at - a.created_at)
        .find((job) => scope(job) === target)
    );
  }
  function read(id: string) {
    if (!pending.has(id)) {
      pending.set(
        id,
        api
          .get<Job>('/jobs/' + id)
          .then((job) => remember(job))
          .finally(() => pending.delete(id)),
      );
    }
    return pending.get(id)!;
  }
  // Let the program render as soon as its metadata arrives. A click during
  // restoration waits for the existing task before deciding whether to create one.
  function restore(request: Promise<ProgramStatus>) {
    error.value = '';
    restoring.value = true;
    const current = request
      .then(async ({ qualification }) => {
        const id = qualification?.job_id;
        if (!disposed && id && !jobs.has(id)) await read(id);
        return !!qualification;
      })
      .catch(() => {
        if (ready === current && !disposed) error.value = '未能恢复验收队列，请重新选择程序。';
        return false;
      })
      .finally(() => {
        if (ready === current) restoring.value = false;
      });
    ready = current;
  }
  async function openBatch() {
    if (starting.value || active.value.length || latest('all')) return;
    const initial = ready;
    if ((await initial) && ready === initial && !latest('all')) await start('all');
  }
  function schedule() {
    clearTimeout(timer);
    if (disposed || document.hidden || auth.masked || !active.value.length) return;
    timer = setTimeout(async () => {
      // During a network interruption keep the last visible queue.
      await Promise.allSettled(active.value.map(({ id }) => read(id)));
      schedule();
    }, 1600);
  }
  watch([() => active.value.length, () => auth.masked], schedule);
  document.addEventListener('visibilitychange', schedule);
  onScopeDispose(() => {
    disposed = true;
    clearTimeout(timer);
    document.removeEventListener('visibilitychange', schedule);
  });

  function inQueue(target: string) {
    return active.value.some(
      (job) =>
        target === 'all' ||
        job.items.some((item) => item.harness_id === target && pendingStage(item.stage)),
    );
  }
  function canStart(target: string) {
    return !disposed && !auth.masked && !restoring.value && !starting.value && !inQueue(target);
  }
  async function start(
    target: string,
    force = false,
    version?: string,
    versions?: Record<string, string>,
  ) {
    if (!canStart(target)) return;
    starting.value = target;
    error.value = '';
    try {
      const job = await api.post<Job>('/jobs', {
        targets: target === 'all' ? 'all' : [{ harness_id: target, version, versions }],
        force,
      });
      remember(job, target === 'all');
    } catch (e) {
      error.value =
        (version || versions) && (e as { status?: number })?.status === 422
          ? '请先核对官方版本号，当前格式无法用于下载。'
          : '未能启动验收，请核对程序和验收环境后重试。';
    } finally {
      starting.value = '';
    }
  }
  return reactive({
    active,
    starting,
    error,
    scope,
    latest,
    restore,
    remember,
    inQueue,
    canStart,
    start,
    openBatch,
  });
}
export type AcceptanceQueueState = ReturnType<typeof useAcceptanceQueue>;
