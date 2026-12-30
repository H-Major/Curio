<script setup lang="ts">
import { ref, onBeforeUnmount, onMounted, shallowRef } from 'vue';
import { R, exchange, idPath, reason, RemoteError, type Login } from './protocol';
import MachineShell from './MachineShell.vue';
import { ArrowRight, Monitor } from 'lucide-vue-next';
import { APP_VERSION } from '@/lib/appVersion';

const props = defineProps<{ handoff?: string }>();
const portal = shallowRef<{ login: Login; base: string }>();
const kind = ref('pass');
const credential = ref('');
const siteToken = ref('');
const tokenRequired = ref(false);
const busy = ref(true);
const message = ref('');
const contextKey = 'curio.relay.context.v1';
let timer: number | undefined;
function clear() {
  clearTimeout(timer);
  portal.value = undefined;
  try {
    sessionStorage.removeItem(contextKey);
  } catch {
    /* private mode */
  }
}
function adopt(login: Login, base = R) {
  if (!login?.login_id || !login.csrf_token || !login.site_id || !login.relay_account_id)
    throw new Error();
  if (login.context_id) {
    base = R + '/contexts/' + idPath(login.context_id);
    try {
      sessionStorage.setItem(contextKey, login.context_id);
    } catch {
      /* Current view only. */
    }
  }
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
async function login() {
  if (!credential.value.trim() || busy.value) return;
  busy.value = true;
  message.value = '';
  try {
    const result = await exchange<Login>(R, '/sessions', undefined, 'POST', {
      kind: kind.value,
      credential: credential.value.trim(),
      client: 'web',
      ...(tokenRequired.value && kind.value !== 'browser_code' && { site_token: siteToken.value }),
    });
    adopt(result);
    siteToken.value = '';
    credential.value = '';
  } catch (e) {
    message.value = reason(e);
  } finally {
    busy.value = false;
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
  void exchange<{ auth_mode: string }>(R, '/meta')
    .then((meta) => (tokenRequired.value = meta.auth_mode === 'static_token'))
    .catch(() => {});
  void boot();
});
onBeforeUnmount(() => clearTimeout(timer));
</script>
<template>
  <MachineShell v-if="portal" :portal="portal" @exit="clear" />
  <main
    v-else
    class="flex min-h-full items-center justify-center bg-[var(--bg-sidebar)] p-6 text-[var(--text-primary)]"
  >
    <form class="flex w-full max-w-sm flex-col gap-4" @submit.prevent="login">
      <a href="/" class="mb-3 flex items-center gap-2 text-xl font-semibold"
        ><img src="/favicon.svg" alt="" class="size-7" />Curio
        <span class="text-xs font-normal text-[var(--text-muted)]">{{ APP_VERSION }}</span></a
      >
      <h1 class="flex items-center gap-2 text-2xl font-semibold">
        <Monitor aria-hidden="true" />连接我的电脑
      </h1>
      <p class="text-sm leading-6 text-[var(--text-secondary)]">
        在电脑的「设置 → 远程连接」中开户或登录，开启允许连接，再复制登录凭据。
      </p>
      <select v-model="kind" class="field" aria-label="登录方式">
        <option value="pass">个人通行证</option>
        <option value="recovery">恢复码</option>
        <option value="browser_code">浏览器登录码</option>
      </select>
      <input
        v-model="credential"
        type="password"
        class="field"
        autocomplete="off"
        placeholder="粘贴登录凭据"
        aria-label="登录凭据"
        required
      />
      <input
        v-if="tokenRequired && kind !== 'browser_code'"
        v-model="siteToken"
        type="password"
        class="field"
        autocomplete="off"
        placeholder="站点访问令牌"
        aria-label="站点访问令牌"
        required
      />
      <p v-if="message" role="alert" class="text-sm text-[var(--status-danger)]">{{ message }}</p>
      <button
        type="submit"
        :disabled="busy"
        class="flex items-center justify-center gap-2 rounded-xl bg-[var(--text-primary)] p-3 font-medium text-[var(--bg-canvas)] disabled:opacity-50"
      >
        {{ busy ? '正在连接…' : '登录' }}<ArrowRight :size="17" />
      </button>
    </form>
  </main>
</template>
<style scoped>
.field {
  width: 100%;
  padding: 0.7rem;
  border-radius: 10px;
  background: var(--bg-canvas);
  border: 1px solid var(--border-default);
}
</style>
