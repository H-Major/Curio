import { defineStore } from 'pinia';
import { ref, shallowRef } from 'vue';
import { readSession } from '@/api/auth';
import type { SessionView } from '@/types/auth';

export const useAuthStore = defineStore('auth', () => {
  const view = shallowRef<SessionView | null>(null);
  const failed = ref(false);
  let pending: Promise<void> | undefined;

  function check() {
    if (pending) return pending;
    failed.value = false;
    pending = readSession()
      .then((value) => {
        view.value = value;
      })
      .catch(() => {
        view.value = null;
        failed.value = true;
      })
      .finally(() => {
        pending = undefined;
      });
    return pending;
  }

  return { view, failed, check };
});
