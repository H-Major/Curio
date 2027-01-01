import { computed, ref, watch, type Ref } from 'vue';
import type { Head } from '@/types/timeline';

export function useTimelineElapsed(head: () => Head | undefined, active: Ref<boolean>) {
  const timer = ref(0);
  watch(
    [head, active],
    ([h, running], _, cleanup) => {
      timer.value = 0;
      if (!h?.ticking || !running) return;
      const start = performance.now();
      const interval = setInterval(() => (timer.value = performance.now() - start), 1000);
      cleanup(() => clearInterval(interval));
    },
    { immediate: true },
  );
  return computed(() => (head()?.duration_ms ?? 0) + timer.value);
}
