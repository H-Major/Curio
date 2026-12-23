import { inject, nextTick, provide, ref, watch, type InjectionKey, type Ref } from 'vue';
import { recoverRead } from '@/lib/readRecovery';

interface Task {
  row: Ref<HTMLElement | undefined>;
  current: () => boolean;
  read: () => Promise<void>;
}
const queueKey: InjectionKey<(task: Task) => void> = Symbol('sidebar-reads');

// Only background expansion uses these slots. Interactive navigation never queues behind it.
export function provideSidebarReads() {
  const queue: Task[] = [];
  let running = 0;
  function drain() {
    while (running < 3 && queue.length) {
      const next = queue.findIndex((task) => {
        if (!task.current()) return false;
        const rect = task.row.value?.getBoundingClientRect();
        return rect && rect.bottom >= 0 && rect.top <= window.innerHeight;
      });
      const [job] = queue.splice(Math.max(0, next), 1);
      if (!job.current()) continue;
      running++;
      void job.read().finally(() => {
        running--;
        drain();
      });
    }
  }
  provide(queueKey, (task) => {
    queue.push(task);
    void nextTick(drain);
  });
}

export function useSidebarRead(key: () => string, read: () => Promise<unknown>) {
  const enqueue = inject(queueKey, (task: Task) => void task.read());
  const row = ref<HTMLElement>();
  const failed = ref(false);
  const attempt = ref(0);
  watch(
    [key, attempt],
    ([target], _, cleanup) => {
      failed.value = false;
      if (!target) return;
      let cancelled = false;
      cleanup(() => {
        cancelled = true;
      });
      const current = () => !cancelled && key() === target;
      enqueue({
        row,
        current,
        async read() {
          try {
            await recoverRead(read, current);
          } catch {
            if (current()) failed.value = true;
          }
        },
      });
    },
    { immediate: true },
  );
  return { row, failed, retry: () => attempt.value++ };
}
