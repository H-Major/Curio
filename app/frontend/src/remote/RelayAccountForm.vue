<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { generateUuid } from '@/lib/utils';
import PasswordField from '@/components/auth/PasswordField.vue';
import type { Controls } from './controller';
import { possibleMismatch } from './upgrade';
import { R, exchange, reason, RemoteError, type Login, type NodeState } from './protocol';

const props = defineProps<{
  node?: Controls['node'];
  prepare?: () => Promise<NodeState>;
  server?: string;
  mode?: string;
  disabled?: boolean;
}>();
const emit = defineEmits<{ login: [login: Login]; register: [active: boolean] }>();
type Meta = {
  version?: { app_version?: string };
  password_login?: boolean;
  auth_mode: 'invite_code' | 'none' | 'static_token';
};
const meta = ref<Meta>();
const remember = ref(true);
const registering = ref(false);
const username = ref('');
const password = ref('');
const confirmation = ref('');
const invite = ref('');
const showInvite = ref(false);
const admission = computed(() => meta.value?.auth_mode || props.mode);
const siteToken = ref('');
const busy = ref(false);
const problem = ref('');
const notice = ref('');
let registrationId = generateUuid();
let reading: Promise<void> | undefined;
let checkedRevision: number | undefined;
let disposed = false;
onBeforeUnmount(() => {
  disposed = true;
});

function loadMode() {
  if (!reading) {
    const lookup = props.node ? props.node.request<Meta>('/meta') : exchange<Meta>(R, '/meta');
    reading = lookup
      .then((value) => {
        meta.value = value;
      })
      .finally(() => {
        reading = undefined;
      });
  }
  return reading;
}
onMounted(() => {
  if (!props.node) void loadMode().catch(() => {});
});
watch(
  () => props.server,
  () => {
    if (busy.value) return;
    meta.value = undefined;
    showInvite.value = false;
    password.value = confirmation.value = invite.value = siteToken.value = '';
    notice.value = problem.value = '';
  },
);

// An ambiguous result may be retried explicitly with the same id, never automatically.
watch([username, password, invite, siteToken], () => {
  registrationId = generateUuid();
});
function switchForm() {
  if (!props.node) return;
  registering.value = !registering.value;
  meta.value = undefined;
  showInvite.value = false;
  emit('register', registering.value);
  password.value = confirmation.value = invite.value = '';
  problem.value = notice.value = '';
}

async function submit() {
  if (props.disabled || busy.value) return;
  problem.value = notice.value = '';
  const name = username.value.trim();
  if (!/^[A-Za-z_]{3,32}$/.test(name) || !/[A-Za-z]/.test(name)) {
    problem.value = '用户名需为 3～32 个英文字母或下划线，至少包含一个字母。';
    return;
  }
  const length = Array.from(password.value).length;
  if (length < 8 || length > 128) {
    problem.value = '密码需为 8～128 个字符。';
    return;
  }
  if (registering.value && password.value !== confirmation.value) {
    problem.value = '两次输入的密码不一致。';
    return;
  }
  busy.value = true;
  const node = props.node;
  let submitted = false;
  try {
    // Resolve the selected server first. Bind the credential request to that exact revision.
    const state = await props.prepare?.();
    if (disposed) return;
    const headers = state ? { 'If-Match': '"' + state.revision + '"' } : undefined;
    if (
      reading ||
      !meta.value ||
      checkedRevision !== state?.revision ||
      !meta.value.password_login ||
      (registering.value && meta.value.auth_mode === 'invite_code' && !invite.value.trim())
    ) {
      await loadMode();
      checkedRevision = state?.revision;
    }
    if (disposed) return;
    if (!meta.value?.password_login) {
      problem.value = '中转站尚未支持用户名和密码，请联系站点管理者升级。';
      return;
    }
    const mode = meta.value.auth_mode;
    if (mode === 'static_token' && !siteToken.value.trim()) {
      problem.value = '请输入站点访问令牌。';
      return;
    }
    const account = {
      username: name,
      password: password.value,
      ...(mode === 'static_token' && { site_token: siteToken.value.trim() }),
    };
    if (node && registering.value) {
      if (mode === 'invite_code' && !invite.value.trim()) {
        problem.value = '请输入邀请码。';
        return;
      }
      const body = {
        ...account,
        enrollment_id: registrationId,
        ...(mode !== 'static_token' && invite.value.trim() && { invite_code: invite.value.trim() }),
      };
      submitted = true;
      await node.request('/enroll', 'POST', body, headers);
      switchForm();
      username.value = name;
      notice.value = '注册成功，请输入密码登录。';
    } else if (node) {
      node.replace(await node.request<NodeState>('/login', 'POST', account, headers));
    } else {
      emit(
        'login',
        await exchange<Login>(R, '/sessions', undefined, 'POST', {
          ...account,
          client: 'web',
          ...(!remember.value && { cookie_lifetime: 'session' }),
        }),
      );
    }
  } catch (error) {
    if (error instanceof RemoteError && error.code === 'LOGIN_INVALID') {
      problem.value = '用户名或密码有误。';
    } else if (
      error instanceof RemoteError &&
      error.code === 'ADMISSION_DENIED' &&
      registering.value &&
      submitted
    ) {
      // The last place may have gone while the user was filling in the form.
      const supplied = meta.value?.auth_mode !== 'static_token' && !!invite.value.trim();
      await loadMode().catch(() => {});
      if (meta.value?.auth_mode === 'static_token') {
        problem.value = '请检查站点访问令牌。';
      } else if (supplied) {
        showInvite.value = true;
        problem.value = '邀请码无效、已过期或使用次数已用完。';
      } else if (meta.value?.auth_mode === 'invite_code') {
        problem.value = '现在需要邀请码，请填写后注册。';
      } else {
        problem.value = reason(error);
      }
    } else if (submitted && (!(error instanceof RemoteError) || error.status >= 500)) {
      problem.value = '暂时无法确认注册结果，请先尝试用刚填写的账号登录。';
    } else {
      problem.value = reason(error);
    }
    if (
      !disposed &&
      node &&
      !registering.value &&
      checkedRevision === node.state.value?.revision &&
      possibleMismatch(error)
    )
      node.upgrade?.suggest(
        meta.value?.version?.app_version,
        error instanceof RemoteError && error.code === 'WIRE_INCOMPATIBLE',
      );
    if (node) void node.refresh().catch(() => {});
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <form @submit.prevent="submit">
    <fieldset class="flex min-w-0 flex-col gap-3" :disabled="busy || disabled">
      <slot />
      <div class="auth-field">
        <label for="relay-username">用户名</label>
        <input
          id="relay-username"
          v-model="username"
          class="auth-input"
          name="username"
          autocomplete="username"
          autocapitalize="none"
          spellcheck="false"
          required
          :aria-describedby="registering ? 'relay-name-hint' : undefined"
        />
        <p v-if="registering" id="relay-name-hint" class="auth-note">
          3～32 个英文字母或下划线，至少一个字母，不区分大小写。
        </p>
      </div>
      <PasswordField
        id="relay-password"
        :key="String(registering)"
        v-model="password"
        label="密码"
        :autocomplete="registering ? 'new-password' : 'current-password'"
        :hint="registering ? '8～128 个字符' : undefined"
      />
      <PasswordField
        v-if="registering"
        id="relay-confirm"
        v-model="confirmation"
        label="确认密码"
        autocomplete="new-password"
      />
      <div v-if="registering && admission === 'none' && !showInvite && !invite" class="auth-field">
        <button type="button" class="text-left text-sm underline" @click="showInvite = true">
          有邀请码？
        </button>
      </div>
      <div
        v-else-if="registering && (admission === 'invite_code' || admission === 'none')"
        class="auth-field"
      >
        <label
          v-if="admission === 'invite_code'"
          for="relay-invite"
          class="text-[var(--status-danger)]"
        >
          <span aria-hidden="true" class="mr-1">*</span>邀请码
        </label>
        <label v-else for="relay-invite">邀请码（选填）</label>
        <input
          id="relay-invite"
          :aria-required="admission === 'invite_code'"
          v-model="invite"
          class="auth-input"
          autocomplete="off"
          spellcheck="false"
        />
        <p v-if="admission === 'none'" class="auth-note">
          填写后使用邀请码对应的套餐，留空可免邀请码注册。
        </p>
      </div>
      <div v-if="admission === 'static_token'" class="auth-field">
        <label for="relay-token">站点访问令牌</label>
        <input
          id="relay-token"
          v-model="siteToken"
          type="password"
          class="auth-input"
          autocomplete="off"
          required
        />
      </div>
      <p v-if="node" class="auth-note">
        请确认服务器地址。本机会保持登录，并默认允许同一账号的其他设备连接。
      </p>
      <label
        v-else
        class="inline-flex min-h-11 cursor-pointer items-center gap-2 text-sm font-medium"
      >
        <input
          v-model="remember"
          type="checkbox"
          class="size-[18px] accent-[var(--control-outline)]"
        />保持登录状态
      </label>
      <p v-if="notice" role="status" class="auth-notice">{{ notice }}</p>
      <p v-if="problem" role="alert" class="auth-error">{{ problem }}</p>
      <button
        type="submit"
        class="mt-3 min-h-10 w-36 max-w-full self-center rounded-lg bg-[var(--text-primary)] px-4 py-2 text-sm font-medium text-[var(--bg-canvas)] disabled:opacity-60"
      >
        {{ registering ? (busy ? '正在注册…' : '注册') : busy ? '正在登录…' : '登录' }}
      </button>
      <button
        v-if="node"
        type="button"
        class="min-h-11 self-center px-2 text-sm"
        @click="switchForm"
      >
        {{ registering ? '已有账号？' : '没有账号？' }}<span class="underline underline-offset-4">{{
          registering ? '登录' : '注册'
        }}</span>
      </button>
      <p v-else class="auth-note text-center">
        还没有账号？请在电脑上的 Curio 客户端中打开「设置 → 远程连接」注册。
      </p>
    </fieldset>
  </form>
</template>
