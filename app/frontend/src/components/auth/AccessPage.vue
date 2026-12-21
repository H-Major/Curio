<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, reactive, ref } from 'vue';
import { ArrowLeft, LoaderCircle } from 'lucide-vue-next';
import BrandWave from '@/components/intro/BrandWave.vue';
import curioIcon from '@/components/intro/curio.svg';
import BrandBadge from '@/components/layout/BrandBadge.vue';
import Button from '@/components/ui/Button.vue';
import { useAuthStore } from '@/stores/auth';
import {
  authMessage,
  authFailure,
  confirmationError,
  emailError,
  passwordError,
  passwordHint,
  passwordMinimum,
  registrationMinimum,
} from '@/lib/authForms';
import type { AccessRoute } from '@/router/identity';
import OneTimeCode from './OneTimeCode.vue';
import PasswordField from './PasswordField.vue';

const props = defineProps<{ page: AccessRoute; notice: string }>();
const emit = defineEmits<{
  complete: [message: string];
  submitting: [active: boolean];
}>();
const auth = useAuthStore();
const minimum = computed(() => (props.page === 'register' ? registrationMinimum : passwordMinimum));
const login = computed(() => props.page === 'login');
const branded = computed(() => login.value || props.page === 'register');
const setup = computed(() => props.page === 'setup');
const recover = computed(() => props.page === 'recover');
const disabled = computed(() => !login.value && !setup.value && !auth.view?.user_access_enabled);
const titles = { setup: '创建管理员账号', login: '登录', register: '注册', recover: '重设密码' };
const codeLabel = computed(() =>
  setup.value ? '初始化码' : recover.value ? '密码重置码' : '邀请码',
);
const newPasswordLabel = computed(() => (recover.value ? '新密码' : '密码'));
const email = ref('');
const password = ref('');
const confirmation = ref('');
const code = ref('');
const remember = ref(true);
const busy = ref(false);
const problem = ref('');
const faults = reactive({ code: '', email: '', password: '', confirm: '' });
const form = ref<HTMLFormElement>();
const failed = ref<HTMLElement>();
let disposed = false;

function clearSecrets() {
  password.value = confirmation.value = code.value = '';
}
onBeforeUnmount(() => {
  disposed = true;
  clearSecrets();
  email.value = '';
});
function compare() {
  faults.confirm = confirmationError(password.value, confirmation.value);
}
function validate() {
  faults.email = emailError(email.value);
  faults.code = !login.value && !code.value.trim() ? '请输入' + codeLabel.value + '。' : '';
  faults.password = login.value
    ? password.value
      ? ''
      : '请输入密码。'
    : passwordError(password.value, email.value, minimum.value);
  if (!login.value) compare();
  return !Object.values(faults).some(Boolean);
}
function keydown(event: KeyboardEvent) {
  if (event.isComposing || event.keyCode === 229) event.preventDefault();
}
function uncertainMessage() {
  if (recover.value) return '暂时无法确认密码是否已重设，请先尝试用新密码登录。';
  return '暂时无法确认是否已提交成功，请稍后尝试登录，不要重复提交。';
}
async function submit() {
  if (busy.value || disabled.value || auth.masked) return;
  problem.value = '';
  if (!validate()) {
    await nextTick();
    form.value?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus();
    return;
  }
  busy.value = true;
  try {
    const details = { email: email.value.trim().toLowerCase(), password: password.value };
    if (login.value) {
      emit('submitting', true);
      await auth.client.login({ ...details, remember: remember.value });
      clearSecrets();
      return;
    }
    const pair = { ...details, password_confirm: confirmation.value };
    let message = '';
    if (recover.value) {
      await auth.client.recover({ ...pair, recovery_code: code.value.trim() });
      message = '密码已重设，请使用新密码登录。';
    } else {
      const result = setup.value
        ? await auth.client.setup({ ...pair, setup_code: code.value.trim() })
        : await auth.client.register({ ...pair, invite_code: code.value.trim() });
      message =
        result.state === 'provisioning'
          ? '账号已创建，正在准备你的工作区，请稍候再登录。'
          : setup.value
            ? '管理员账号已创建，请登录。'
            : '注册成功，请登录。';
    }
    clearSecrets();
    if (!disposed) emit('complete', message);
  } catch (err) {
    if (disposed) return;
    const issue = authFailure(err);
    if (
      login.value &&
      (issue.uncertain || issue.checkSession || issue.code === 'SESSION_INVALID')
    ) {
      // A missing response can still mean the server set the login cookie.
      // Observe it once. Session recovery handles any further interruption.
      clearSecrets();
      await auth.check();
      if (!disposed && !auth.masked && auth.view?.state === 'anonymous') emit('submitting', false);
      return;
    }
    emit('submitting', false);
    if (issue.invalid && !login.value) {
      faults.password = '请检查邮箱和密码，避免使用过于简单或常见的密码。';
    } else {
      if (issue.uncertain) clearSecrets();
      problem.value = authMessage(err, uncertainMessage());
      if (issue.checkSession || issue.uncertain) await auth.check();
    }
  } finally {
    busy.value = false;
  }
  if (disposed) return;
  await nextTick();
  (failed.value ?? form.value?.querySelector<HTMLElement>('[aria-invalid="true"]'))?.focus();
}
</script>

<template>
  <main class="access-screen" :class="{ branded }">
    <template v-if="branded">
      <BrandWave class="access-wave" />
      <header
        class="mx-auto flex min-h-17 w-full max-w-400 items-center justify-between px-4 sm:px-9"
      >
        <a href="/" aria-label="Curio 首页" class="flex min-h-11 items-center">
          <BrandBadge prominent :icon="curioIcon" />
        </a>
        <a
          href="/"
          class="inline-flex min-h-11 items-center gap-2 rounded-full border border-white/15 bg-white/6 px-4 text-sm font-medium hover:bg-white/12"
        >
          <ArrowLeft :size="16" aria-hidden="true" />返回首页
        </a>
      </header>
    </template>
    <section class="access-card" aria-labelledby="access-title">
      <BrandBadge v-if="!branded" />
      <h1
        id="access-title"
        class="font-semibold tracking-tight"
        :class="branded ? 'text-center text-3xl' : 'mt-6 text-2xl'"
      >
        {{ titles[page] }} <span v-if="branded" class="highlight">Curio</span>
      </h1>
      <p v-if="notice" role="status" class="auth-notice mt-3">{{ notice }}</p>
      <p v-if="recover" class="auth-note mt-2">
        管理员如果忘记密码，请先在运行 Curio 的电脑上停止服务，再通过命令行重置管理员密码。
      </p>
      <p v-if="disabled" class="mt-4 text-sm" role="status">
        管理员暂未开放普通用户注册和登录，如有需要请联系管理员。
      </p>
      <template v-else>
        <p v-if="setup" class="auth-note mt-2">
          个人使用只需创建这个管理员账号。请在运行 Curio 的电脑启动界面查看初始化码（10
          分钟内有效，过期可重启服务重新获取）。
        </p>
        <p v-else-if="page === 'register'" class="auth-note mt-2">
          邮箱只作为登录账号使用，无需验证，也不会发送验证邮件。
        </p>
        <p v-else-if="recover" class="auth-note mt-2">
          普通用户请联系管理员获取你专用的密码重置码（15 分钟内有效）。
        </p>
        <p v-else class="sr-only">请登录后继续。</p>

        <form
          ref="form"
          method="post"
          novalidate
          class="mt-5 grid gap-4"
          :aria-busy="busy"
          @submit.prevent="submit"
          @keydown.enter="keydown"
        >
          <fieldset class="grid min-w-0 gap-4" :disabled="busy">
            <OneTimeCode
              v-if="setup"
              id="setup-code"
              v-model="code"
              :label="codeLabel"
              :error="faults.code"
              @update:model-value="faults.code = ''"
            />
            <div class="auth-field">
              <label for="email">邮箱</label>
              <input
                id="email"
                v-model="email"
                type="email"
                name="email"
                autocomplete="username"
                inputmode="email"
                autocapitalize="none"
                spellcheck="false"
                class="auth-input"
                required
                :aria-invalid="!!faults.email"
                :aria-describedby="faults.email ? 'email-error' : undefined"
                @input="faults.email = ''"
              />
              <p v-if="faults.email" id="email-error" role="alert" class="auth-error">
                {{ faults.email }}
              </p>
            </div>
            <OneTimeCode
              v-if="recover"
              id="recovery-code"
              v-model="code"
              :label="codeLabel"
              :error="faults.code"
              @update:model-value="faults.code = ''"
            />
            <PasswordField
              id="password"
              v-model="password"
              :label="newPasswordLabel"
              :autocomplete="login ? 'current-password' : 'new-password'"
              :hint="login ? undefined : passwordHint(minimum)"
              :error="faults.password"
              @update:model-value="
                faults.password = '';
                faults.confirm = '';
              "
            />
            <PasswordField
              v-if="!login"
              id="password-confirm"
              v-model="confirmation"
              :label="'确认' + newPasswordLabel"
              autocomplete="new-password"
              :error="faults.confirm"
              @update:model-value="faults.confirm = ''"
              @blur="compare"
            />
            <OneTimeCode
              v-if="page === 'register'"
              id="invite-code"
              v-model="code"
              :label="codeLabel"
              :error="faults.code"
              @update:model-value="faults.code = ''"
            />
            <div v-if="login" class="-mt-1">
              <label
                class="inline-flex min-h-11 cursor-pointer items-center gap-2 text-sm font-medium"
              >
                <input
                  v-model="remember"
                  type="checkbox"
                  class="size-[18px] accent-[var(--accent-primary)]"
                  aria-describedby="keep-hint"
                />保持登录
              </label>
              <p id="keep-hint" class="auth-note">
                {{
                  remember
                    ? '14 天不使用会自动退出，最长保持 90 天。在公用电脑上请取消勾选。'
                    : '仅在本次打开浏览器期间有效，30 分钟不使用或满 12 小时会自动退出。'
                }}
              </p>
            </div>
          </fieldset>
          <p v-if="problem" ref="failed" role="alert" tabindex="-1" class="auth-error">
            {{ problem }}
          </p>
          <Button
            type="submit"
            class="min-h-11 w-full"
            :class="
              branded ? 'min-h-12 rounded-full bg-white text-base text-black hover:bg-zinc-200' : ''
            "
            :disabled="busy"
          >
            <LoaderCircle v-if="busy" :size="17" class="animate-spin" aria-hidden="true" />
            {{ busy ? '正在提交…' : titles[page] }}
          </Button>
        </form>
      </template>
      <nav v-if="!setup && !busy" class="access-links" aria-label="登录与注册">
        <template v-if="login">
          <RouterLink to="/recover">忘记密码</RouterLink>
          <RouterLink v-if="auth.view?.user_access_enabled" to="/register"
            >有邀请码？注册</RouterLink
          >
          <span v-else class="auth-note">暂未开放普通用户访问</span>
        </template>
        <RouterLink v-else to="/login">{{
          page === 'register' && !disabled ? '已有账号？登录' : '返回登录'
        }}</RouterLink>
      </nav>
    </section>
  </main>
</template>

<style scoped>
/* The public pages stay dark even when the last workspace used a light canvas. */
.branded {
  --text-primary: #fafafa;
  --text-secondary: #b4b4bf;
  --text-muted: #a1a1aa;
  --bg-surface: #1b1b20;
  --border-default: #3b3b44;
  --accent-primary: #a6c4ff;
  --accent-primary-soft: #799fff24;
  --status-danger: #ff969b;
  position: relative;
  isolation: isolate;
  overflow: clip;
  background: #09090b;
  color: var(--text-primary);
  color-scheme: dark;
  padding: env(safe-area-inset-top) env(safe-area-inset-right)
    max(32px, env(safe-area-inset-bottom)) env(safe-area-inset-left);
  gap: 24px;
}
.access-wave {
  inset: 50% 0 auto;
  height: min(80%, 780px);
  transform: translateY(-45%);
  opacity: 0.85;
}
.branded .access-card {
  width: min(440px, 100% - 32px);
  padding: 36px 36px 22px;
  border-radius: 24px;
  border: 1px solid #ffffff21;
  background: #111114f7;
  box-shadow:
    0 24px 72px #0008,
    0 0 0 5px #ffffff04;
}
.highlight {
  background: linear-gradient(110deg, #b8f1ff, #92b5ff 50%, #c2a1ff);
  background-clip: text;
  color: transparent;
}
.branded :deep(.auth-input) {
  border-radius: 12px;
  height: 48px;
}
.branded :deep(.auth-input:focus) {
  outline: 2px solid var(--accent-primary);
  outline-offset: 1px;
}
.branded .access-links {
  justify-content: center;
}
.branded .access-links a + a,
.branded .access-links span {
  margin-left: auto;
}
@media (max-width: 480px) {
  .branded {
    gap: 16px;
  }
  .access-wave {
    inset: 0;
    height: 420px;
    transform: none;
    opacity: 0.5;
  }
  .branded .access-card {
    padding: 26px 18px 12px;
    border-radius: 20px;
  }
}
</style>
