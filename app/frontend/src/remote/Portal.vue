<script setup lang="ts">
import { ref, onBeforeUnmount, onMounted, shallowRef } from 'vue';
import { R, exchange, idPath, reason, RemoteError, type Login } from './protocol';
import MachineShell from './MachineShell.vue';
import RelayAccountForm from './RelayAccountForm.vue';
import { ArrowLeft, Monitor } from 'lucide-vue-next';
import { portalLinks } from '@/lib/projectLinks';
import { APP_VERSION } from '@/lib/appVersion';

const { home } = portalLinks(window.location.hostname);
const props = defineProps<{ handoff?: string }>();
const portal = shallowRef<{ login: Login; base: string }>();
const busy = ref(true);
const message = ref('');
const contextKey = 'curio.relay.context.v1';
let timer: number | undefined;
function forgetContext() {
  try {
    sessionStorage.removeItem(contextKey);
  } catch {
    /* private mode */
  }
}
function clear() {
  clearTimeout(timer);
  portal.value = undefined;
  forgetContext();
}
function adopt(login: Login, base = R) {
  if (!login?.login_id || !login.csrf_token || !login.site_id || !login.relay_account_id)
    throw new Error();
  if (!login.context_id && base === R) forgetContext();
  if (login.context_id) {
    base = R + '/contexts/' + idPath(login.context_id);
    try {
      sessionStorage.setItem(contextKey, login.context_id);
    } catch {
      /* Current view only. */
    }
  }
  message.value = '';
  portal.value = { base, login };
  clearTimeout(timer);
  const until = Date.parse(login.expires_at) - Date.now() - 30 * 86400000;
  if (Number.isFinite(until))
    timer = window.setTimeout(renew, Math.min(86400000, Math.max(60000, until)));
}
async function renew() {
  const current = portal.value;
  if (!current) return;
  const l = current.login;
  try {
    const soon = Date.parse(l.expires_at) - Date.now() <= 30 * 86400000;
    const next = await exchange<Login>(
      current.base,
      soon ? '/session/renew' : '/session',
      { id: l.login_id, csrf: l.csrf_token, expires: l.expires_at },
      soon ? 'POST' : 'GET',
      soon ? {} : undefined,
    );
    if (current !== portal.value) return;
    if (next.login_id !== l.login_id) return clear();
    Object.assign(l, next);
    adopt(l, current.base);
  } catch (e) {
    if (current !== portal.value) return;
    if (e instanceof RemoteError && e.status === 401) clear();
    else timer = window.setTimeout(renew, 60000);
  }
}
async function boot() {
  const handoff = props.handoff;
  let base = R;
  try {
    const id = sessionStorage.getItem(contextKey);
    if (id && !handoff) base += '/contexts/' + idPath(id);
  } catch {
    /* no context */
  }
  try {
    const original = await exchange<Login>(base, '/session').catch((e) => {
      if (e instanceof RemoteError && e.status === 401) return undefined;
      throw e;
    });
    if (handoff) {
      const auth = original
        ? { id: original.login_id, csrf: original.csrf_token, expires: original.expires_at }
        : undefined;
      const next = await exchange<Login>(R, '/sessions', auth, 'POST', {
        kind: 'browser_code',
        credential: handoff,
        client: 'web',
      });
      adopt(next);
    } else if (original) adopt(original, base);
  } catch (e) {
    message.value = reason(e);
  } finally {
    busy.value = false;
  }
}
onMounted(() => {
  document.getElementById('startup')?.remove();
  void boot();
});
onBeforeUnmount(() => clearTimeout(timer));
</script>
<template>
  <MachineShell v-if="portal" :portal="portal" @exit="clear" />
  <main
    v-else
    class="flex h-full flex-col items-center overflow-y-auto bg-[var(--bg-sidebar)] p-6 text-[var(--text-primary)]"
  >
    <div class="my-auto flex w-full max-w-sm flex-col gap-4">
      <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
        <a :href="home" class="flex items-center gap-2 text-xl font-semibold">
          <img src="/favicon.svg" alt="" class="size-7" />Curio
          <span class="text-xs font-normal text-[var(--text-muted)]">{{ APP_VERSION }}</span>
        </a>
        <a
          :href="home"
          class="inline-flex min-h-11 items-center gap-1.5 rounded-lg border border-[var(--border-strong)] px-3 text-sm text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]"
        >
          <ArrowLeft :size="16" aria-hidden="true" />返回官网
        </a>
      </div>
      <h1 class="flex items-center gap-2 text-2xl font-semibold">
        <Monitor aria-hidden="true" />连接我的电脑
      </h1>
      <p v-if="message" role="alert" class="auth-error">{{ message }}</p>
      <p v-if="busy" role="status" class="auth-note">正在恢复登录…</p>
      <RelayAccountForm v-else @login="adopt" />
    </div>
  </main>
</template>
