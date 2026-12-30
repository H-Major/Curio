import { onScopeDispose, shallowReadonly, shallowRef, type ShallowRef } from 'vue';
import { interruptedRead } from '@/lib/readRecovery';
import { useAuthStore } from '@/stores/auth';
import type { HostProgram, ProgramStatus } from '@/composables/usePrograms';
import type { PersonalPage } from '@/types/api';
import type { Endpoint, NativeSnapshot } from '@/types/auth';

const revisitMs = 5000;

interface Entry<T> {
  snapshot: ShallowRef<T | undefined>;
  freshUntil: number;
  request?: {
    pending: Promise<T>;
    refreshing?: Promise<T>;
    readers: number;
    expires?: number;
  };
}

function settingsSnapshots<T>() {
  // IdentityClient aborts this lifetime on logout, session replacement or library restore.
  const sessions = new WeakMap<AbortSignal, Map<string, Entry<T>>>();

  return (harness: string, allowed: () => boolean = () => true) => {
    const auth = useAuthStore();
    const signal = auth.client.signal;
    let pages = sessions.get(signal);
    if (!pages) {
      const cache = new Map<string, Entry<T>>();
      sessions.set(signal, cache);
      signal.addEventListener(
        'abort',
        () => {
          for (const page of cache.values()) page.snapshot.value = undefined;
          sessions.delete(signal);
        },
        { once: true },
      );
      pages = cache;
    }
    const entry: Entry<T> = pages.get(harness) ?? { snapshot: shallowRef<T>(), freshUntil: 0 };
    pages.set(harness, entry);
    const { snapshot } = entry;
    let disposed = false;
    onScopeDispose(() => {
      disposed = true;
    });

    function invalidate() {
      entry.freshUntil = 0;
      entry.request = undefined;
    }

    function clear() {
      invalidate();
      snapshot.value = undefined;
    }

    function replace(value: T) {
      if (disposed || signal.aborted || auth.masked || !allowed())
        throw new DOMException('', 'AbortError');
      if (JSON.stringify(snapshot.value) !== JSON.stringify(value)) snapshot.value = value;
    }

    // Share only the requests. Each mount checks its own lifetime before publishing.
    async function read(
      current: () => boolean,
      load: () => Promise<T>,
      options: {
        opening: boolean;
        active?: boolean;
        received?: (value: T) => void;
        refresh?: (value: T) => Promise<T> | undefined;
      },
    ) {
      if (!options.opening) invalidate();
      else if (!options.active && snapshot.value && entry.freshUntil > Date.now()) return false;

      // A tab may have closed just before its response arrived. Only the next
      // live panel can adopt that result, within the same short revisit window.
      if (entry.request?.expires && entry.request.expires <= Date.now()) invalidate();
      const request: NonNullable<Entry<T>['request']> = (entry.request ??= {
        pending: load(),
        readers: 0,
      });
      request.expires = undefined;
      request.readers++;
      try {
        const value = await request.pending;
        if (!current() || request !== entry.request) return false;
        replace(value);
        options.received?.(value);
        const refresh = (request.refreshing ??= options.refresh?.(value));
        if (refresh) {
          const updated = await refresh;
          if (!current() || request !== entry.request) return false;
          replace(updated);
          options.received?.(updated);
        }
        entry.freshUntil = Date.now() + revisitMs;
        return true;
      } catch (error) {
        if (request === entry.request) {
          if (current() && !interruptedRead(error)) clear();
          else if (request.readers === 1) invalidate();
        }
        throw error;
      } finally {
        if (--request.readers === 0 && request === entry.request) {
          if (disposed && !signal.aborted && !auth.masked && allowed())
            request.expires = Date.now() + revisitMs;
          else entry.request = undefined;
        }
      }
    }

    return { snapshot: shallowReadonly(snapshot), replace, clear, invalidate, read };
  };
}

export const usePersonalConnectionSnapshot = settingsSnapshots<{
  page: PersonalPage;
  endpoints: Endpoint[];
}>();

export const useNativeConnectionSnapshot = settingsSnapshots<NativeSnapshot>();
export const useProgramSnapshot = settingsSnapshots<{
  versions: ProgramStatus;
  host: HostProgram;
}>();
