import { onScopeDispose, shallowReadonly, shallowRef, type ShallowRef } from 'vue';
import { interruptedRead } from '@/lib/readRecovery';
import { useAuthStore } from '@/stores/auth';
import type { PersonalPage } from '@/types/api';
import type { Endpoint, NativeListing, NativeMode } from '@/types/auth';

function connectionSnapshots<T>() {
  // IdentityClient aborts this lifetime on logout, session replacement or library restore.
  const sessions = new WeakMap<AbortSignal, Map<string, ShallowRef<T | undefined>>>();

  return (harness: string, allowed: () => boolean = () => true) => {
    const auth = useAuthStore();
    const signal = auth.client.signal;
    let pages = sessions.get(signal);
    if (!pages) {
      const cache = new Map<string, ShallowRef<T | undefined>>();
      sessions.set(signal, cache);
      signal.addEventListener(
        'abort',
        () => {
          for (const page of cache.values()) page.value = undefined;
          sessions.delete(signal);
        },
        { once: true },
      );
      pages = cache;
    }
    const snapshot = pages.get(harness) ?? shallowRef<T>();
    pages.set(harness, snapshot);
    let disposed = false;
    onScopeDispose(() => {
      disposed = true;
    });

    function clear() {
      snapshot.value = undefined;
    }

    function replace(value: T) {
      if (disposed || signal.aborted || auth.masked || !allowed())
        throw new DOMException('', 'AbortError');
      if (JSON.stringify(snapshot.value) !== JSON.stringify(value)) snapshot.value = value;
    }

    async function read(load: () => Promise<void>) {
      try {
        await load();
      } catch (error) {
        if (!disposed && !signal.aborted && !interruptedRead(error)) clear();
        throw error;
      }
    }

    return { snapshot: shallowReadonly(snapshot), replace, clear, read };
  };
}

export const usePersonalConnectionSnapshot = connectionSnapshots<{
  page: PersonalPage;
  endpoints: Endpoint[];
}>();

export const useNativeConnectionSnapshot = connectionSnapshots<{
  mode: NativeMode;
  listing?: NativeListing;
}>();
