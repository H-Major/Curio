<script setup lang="ts">
import { computed, defineAsyncComponent, onBeforeUnmount, ref, watch } from 'vue';
import { useRouter } from 'vue-router';
import { useAuthStore } from '@/stores/auth';
import { accessDenied, libraryChanged } from '@/lib/workspaceAccess';
import { accessRoute, safeTarget } from '@/router/identity';
import BrandBadge from '@/components/layout/BrandBadge.vue';
import Button from '@/components/ui/Button.vue';
import ReauthBoundary from '@/components/auth/ReauthBoundary.vue';

const auth = useAuthStore();
const router = useRouter();
const route = router.currentRoute;
let first = safeTarget(router.resolve(router.options.history.location || '/'));
const notice = ref('');
const leaving = ref(false);
const loadFailed = ref(false);
const Workspace = defineAsyncComponent({
  loader: () => import('./Workspace.vue'),
  onError(_error, _retry, fail) {
    loadFailed.value = true;
    fail();
  },
});
const page = computed(() => (accessRoute(route.value.name) ? route.value.name : null));
const wasPrivate = ref(false);
const covered = computed(
  () => leaving.value || auth.masked || auth.failed || auth.logoutPending || loadFailed.value,
);
const workspace = computed(
  () =>
    !leaving.value &&
    !page.value &&
    route.value.name &&
    auth.view?.state === 'authenticated' &&
    (!covered.value || wasPrivate.value),
);
const stop = auth.start();
let submitting = false;

function retire() {
  if (leaving.value) return;
  leaving.value = true;
  // Document replacement also discards singleton module state. The barrier
  // stays up while the new page loads, including during offline transitions.
  window.location.replace('/');
}
window.addEventListener(accessDenied, retire);
window.addEventListener(libraryChanged, retire);
watch(
  covered,
  (hidden) => {
    document.documentElement.toggleAttribute('data-curio-covered', hidden);
  },
  { immediate: true, flush: 'sync' },
);
watch(
  workspace,
  (active) => {
    if (active) wasPrivate.value = true;
  },
  { flush: 'sync' },
);

watch(
  () => auth.view,
  async (next, last) => {
    if (leaving.value) return;
    if (!next || next.state === 'refresh_required') return;
    await router.isReady();
    if (leaving.value || auth.view !== next) return;
    if (next.state === 'authenticated' && page.value) {
      notice.value = '';
      await router.replace(submitting || !last ? first : { name: 'home' });
    } else if (next.state === 'anonymous') {
      if (next.entry === 'local' && next.setup_required && page.value !== 'setup') {
        await router.replace({ name: 'setup' });
      } else if ((!next.setup_required && page.value === 'setup') || !page.value) {
        await router.replace({ name: 'login' });
      }
    }
  },
  { flush: 'sync' },
);

watch(page, (next, prev) => {
  if (prev && next !== 'login') notice.value = '';
  document.title = __RUN_MODE__ === 'development' ? '开发 · CurioTree' : 'CurioTree';
});
async function completed(message: string) {
  first = { name: 'home' };
  notice.value = message;
  submitting = false;
  await auth.check();
  if (auth.view?.state === 'anonymous' && !auth.view.setup_required) {
    await router.replace({ name: 'login' });
  }
}
function retry() {
  if (auth.logoutPending) return void auth.retryLogout();
  if (loadFailed.value) return window.location.reload();
  return void auth.check();
}
void auth.check();
onBeforeUnmount(() => {
  stop();
  window.removeEventListener(accessDenied, retire);
  window.removeEventListener(libraryChanged, retire);
  document.documentElement.removeAttribute('data-curio-covered');
});
</script>

<template>
  <div v-if="!leaving" class="identity-content" :inert="covered">
    <ReauthBoundary v-if="workspace"><Workspace /></ReauthBoundary>
    <RouterView
      v-else-if="page && auth.view?.state === 'anonymous'"
      :key="page"
      :page="page"
      :notice="notice"
      @complete="completed"
      @revisit="auth.check()"
      @submitting="submitting = $event"
    />
  </div>
  <main
    v-show="covered || !auth.view || (!page && !workspace) || auth.view.state === 'refresh_required'"
    class="identity-shell"
  >
    <BrandBadge />
    <p v-if="leaving" role="status">正在重新加载…</p>
    <p v-else-if="auth.logoutPending" role="alert">尚未确认退出结果，请恢复网络后重试退出。</p>
    <p v-else-if="auth.failed" role="alert">暂时无法确认登录状态，请稍后重试。</p>
    <p v-else-if="loadFailed" role="alert">无法加载工作区，请刷新页面。</p>
    <p v-else role="status">正在确认登录状态…</p>
    <Button
      v-if="!leaving && (auth.failed || auth.logoutPending || loadFailed)"
      class="min-h-11"
      @click="retry"
    >
      {{ auth.logoutPending ? '重试退出' : '重试' }}
    </Button>
  </main>
</template>
