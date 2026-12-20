import { defineStore } from 'pinia';
import { markRaw, ref, shallowRef } from 'vue';
import { IdentityClient } from '@/api/auth';
import type { SessionView } from '@/types/auth';

export const useAuthStore = defineStore('auth', () => {
  const view = shallowRef<SessionView | null>(null);
  const failed = ref(false);
  const client = markRaw(
    new IdentityClient(undefined, (next) => {
      view.value = next;
      failed.value = false;
    }),
  );

  async function check() {
    failed.value = false;
    try {
      await client.check();
    } catch (error) {
      if (!(error instanceof DOMException && error.name === 'AbortError')) failed.value = true;
    }
  }

  return { view, failed, check, client };
});
