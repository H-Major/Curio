<script setup lang="ts">
import {
  computed,
  onBeforeUnmount,
  ref,
  shallowRef,
  watch,
  watchEffect,
  type Component,
} from 'vue';
import { useRouter } from 'vue-router';
import { useAuthStore } from '@/stores/auth';
import { accessDenied, libraryChanged } from '@/lib/workspaceAccess';
import { accessRoute, safeTarget } from '@/router/identity';
import { readRecovery } from '@/lib/readRecovery';
import { warmRoute } from '@/router';
import { lastCanvas, rememberCanvas } from '@/lib/canvas';
import ReauthBoundary from '@/components/auth/ReauthBoundary.vue';
import type { WorkspaceReads } from '@/api/transport';

const auth = useAuthStore();
const router = useRouter();
const route = router.currentRoute;
const initialRoute = router.resolve(router.options.history.location || { name: 'home' });
let first = safeTarget(initialRoute);
const notice = ref('');
const leaving = ref(false);
const Workspace = shallowRef<Component>();
const page = computed(() => (accessRoute(route.value.name) ? route.value.name : null));
const wasPrivate = ref(false);
let initialReads: WorkspaceReads | undefined;
let wasDemo = false;
watch(
  () => auth.view,
  (view) => {
    if (view?.state === 'authenticated') wasDemo = view.user.role === 'demo';
  },
  { immediate: true, flush: 'sync' },
);
// A temporary verification gates network work, never the mounted UI.
const access = computed(() => (auth.view?.state === 'anonymous' ? page.value : null));
const workspace = computed(
  () =>
    Workspace.value &&
    !leaving.value &&
    !page.value &&
    route.value.name &&
    auth.view?.state === 'authenticated' &&
    (!auth.masked || wasPrivate.value),
);
const stop = auth.start();
if (!wasDemo) void auth.check();
let submitting = false;

// A return visit can fetch cached code while the session request is in flight.
// This hint carries no account information and cannot authorize a data read.
const canvas = lastCanvas();
const modules = readRecovery(loadWorkspace);
function loadWorkspace() {
  if (leaving.value || Workspace.value) return;
  void import('./Workspace.vue').then(
    (loaded) => {
      modules.reset();
      Workspace.value = loaded.default;
    },
    () => {
      if (!leaving.value && auth.view?.state === 'authenticated') modules.schedule();
    },
  );
}
function prepareWorkspace() {
  void import('./api/transport').catch(() => {});
  warmRoute(first.name);
  loadWorkspace();
}
watch(
  () => auth.view?.state === 'authenticated' && !auth.masked,
  (allowed, _, cleanup) => {
    initialReads = undefined;
    if (!allowed || wasPrivate.value) return;
    let cancelled = false;
    cleanup(() => {
      cancelled = true;
      initialReads = undefined;
    });
    void import('./api/transport').then(({ startWorkspaceReads }) => {
      if (!cancelled && !leaving.value && !wasPrivate.value && !auth.masked)
        initialReads = startWorkspaceReads();
    }).catch(() => {
      // The workspace can still start its own reads after a module retry.
    });
  },
  { immediate: true, flush: 'sync' },
);
function takeReads() {
  const reads = initialReads;
  initialReads = undefined;
  return reads;
}
function signingIn(active: boolean) {
  submitting = active;
  if (active) prepareWorkspace();
}
if (canvas) {
  document.documentElement.classList.toggle('dark', canvas === 'dark');
  if (!accessRoute(initialRoute.name)) {
    // Let the session fetch take a connection before the cached route imports.
    queueMicrotask(prepareWorkspace);
  }
}
watch(
  () => auth.view?.state,
  (state) => {
    if (state === 'authenticated') loadWorkspace();
    if (state === 'anonymous') modules.reset();
  },
  { immediate: true },
);

const startup = document.getElementById('startup');
watchEffect(() => {
  if (startup) startup.hidden = !!(access.value || workspace.value);
});

function retire() {
  if (leaving.value) return;
  leaving.value = true;
  modules.reset();
  // Only an actual change of account or library retires the document.
  rememberCanvas(null);
  window.location.replace(wasDemo ? '/' : router.resolve({ name: 'home' }).href);
}
window.addEventListener(accessDenied, retire);
window.addEventListener(libraryChanged, retire);
watch(
  workspace,
  (active) => {
    if (active) wasPrivate.value = true;
  },
  { flush: 'sync' },
);

// Preserve the original login, registration or deep link on initial navigation.
const initialNavigation = router.isReady().then(
  () => true,
  () => false,
);
const routeRecovery = readRecovery(() => void alignRoute());
async function alignRoute() {
  const next = auth.view;
  if (leaving.value || !next || next.state === 'refresh_required' || auth.masked) return;
  try {
    if (!(await initialNavigation) && !route.value.name) {
      await router.replace(router.options.history.location || { name: 'home' });
    }
    if (leaving.value || auth.view !== next || auth.masked) return;
    if (next.state === 'authenticated' && page.value) {
      notice.value = '';
      await router.replace(submitting || !hadGuestPage ? first : { name: 'home' });
    } else if (next.state === 'anonymous') {
      hadGuestPage = true;
      if (next.entry === 'local' && next.setup_required && page.value !== 'setup') {
        await router.replace({ name: 'setup' });
      } else if ((!next.setup_required && page.value === 'setup') || !page.value) {
        await router.replace({ name: 'login' });
      }
    }
    routeRecovery.reset();
  } catch {
    if (!leaving.value) routeRecovery.schedule();
  }
}
let hadGuestPage = false;
watch([() => auth.view, () => auth.masked], () => void alignRoute());

watch(page, (next, prev) => {
  if (prev && next !== 'login') notice.value = '';
  document.title = __RUN_MODE__ === 'development' ? '开发 · Curio · 好奇树' : 'Curio · 好奇树';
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

onBeforeUnmount(() => {
  stop();
  window.removeEventListener(accessDenied, retire);
  window.removeEventListener(libraryChanged, retire);
  routeRecovery.reset();
  modules.reset();
});
</script>

<template>
  <div v-if="!leaving" class="identity-content">
    <ReauthBoundary v-if="workspace"><Workspace :take-reads="takeReads" /></ReauthBoundary>
    <RouterView
      v-else-if="access"
      :key="access"
      :page="access"
      :notice="notice"
      @complete="completed"
      @submitting="signingIn"
    />
  </div>
</template>
