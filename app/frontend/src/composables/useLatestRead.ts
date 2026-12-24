import { onScopeDispose, ref } from 'vue';
import { recoverRead } from '@/lib/readRecovery';

// Only for repeatable reads. A superseded request owns neither the result nor the busy state.
export function useLatestRead() {
  const reading = ref(false);
  let active: AbortController | undefined;
  let disposed = false;

  function cancel() {
    active?.abort();
    active = undefined;
    reading.value = false;
  }

  onScopeDispose(() => {
    disposed = true;
    cancel();
  });

  async function read<T>(fetch: (signal: AbortSignal) => Promise<T>): Promise<T | undefined> {
    if (disposed) return;
    active?.abort();
    const controller = new AbortController();
    active = controller;
    reading.value = true;
    const current = () => active === controller;
    try {
      const value = await recoverRead(() => fetch(controller.signal), current);
      if (current()) return value;
    } catch (e) {
      if (current()) throw e;
    } finally {
      if (current()) {
        active = undefined;
        reading.value = false;
      }
    }
  }
  return { reading, read, cancel };
}
