import { computed, ref, watch, type Ref } from 'vue';
import type { Head } from '@/types/timeline';

export function useTimelineElapsed(
  head: () => Head | undefined,
  active: Ref<boolean>,
  options?: {
    fallbackTicking?: Ref<boolean>;
    resetKey?: () => string;
  },
) {
  const timer = ref(0);
  const fallbackMs = ref<number | null>(null);

  if (options?.resetKey) {
    watch(options.resetKey, () => {
      timer.value = 0;
      fallbackMs.value = null;
    });
  }

  watch(
    [head, active, () => options?.fallbackTicking?.value ?? false],
    ([h, running, fallback], _, cleanup) => {
      timer.value = 0;
      if (h) {
        fallbackMs.value = null;
        if (!h.ticking || !running) return;
        const start = performance.now();
        const interval = setInterval(() => {
          timer.value = performance.now() - start;
        }, 1000);
        cleanup(() => clearInterval(interval));
        return;
      }
      if (!running || !fallback) return;
      const base = fallbackMs.value ?? 0;
      fallbackMs.value = base;
      const start = performance.now();
      const interval = setInterval(() => {
        fallbackMs.value = base + (performance.now() - start);
      }, 1000);
      cleanup(() => {
        fallbackMs.value = base + (performance.now() - start);
        clearInterval(interval);
      });
    },
    { immediate: true },
  );

  return computed<number | null>(() => {
    const h = head();
    if (h) return h.duration_ms + timer.value;
    return fallbackMs.value;
  });
}
