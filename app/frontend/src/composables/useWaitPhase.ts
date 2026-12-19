import { ref, watch } from 'vue';

const thresholds = [180, 1200, 8000] as const;
type Phase = 'idle' | 'immediate' | 'outline' | 'slow' | 'long';

// The owner supplies the original monotonic start, even when moving to another pane.
export function useWaitPhase(start: () => number | undefined) {
  const phase = ref<Phase>('idle');
  watch(
    start,
    (at, _, cleanup) => {
      if (at === undefined) {
        phase.value = 'idle';
        return;
      }
      let timer: ReturnType<typeof setTimeout>;
      const tick = () => {
        clearTimeout(timer);
        const elapsed = performance.now() - at;
        const next = thresholds.find((ms) => ms > elapsed);
        phase.value =
          next === 180 ? 'immediate' : next === 1200 ? 'outline' : next ? 'slow' : 'long';
        if (next) timer = setTimeout(tick, Math.ceil(next - elapsed));
      };
      tick();
      document.addEventListener('visibilitychange', tick);
      cleanup(() => {
        clearTimeout(timer);
        document.removeEventListener('visibilitychange', tick);
      });
    },
    { immediate: true, flush: 'sync' },
  );
  return phase;
}
