<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, reactive, ref } from 'vue';
import { ArrowLeft, ArrowRight, ArrowUpRight, LoaderCircle } from 'lucide-vue-next';
import BrandWave from '@/components/intro/BrandWave.vue';
import BrandBadge from '@/components/layout/BrandBadge.vue';
import Button from '@/components/ui/Button.vue';
import { APP_VERSION } from '@/lib/appVersion';
import { deploymentGuide } from '@/lib/projectLinks';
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
          <BrandBadge prominent />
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
      <div v-if="branded" class="access-heading">
        <img src="/favicon.svg" alt="" width="48" height="48" />
        <h1 id="access-title">{{ login ? '欢迎回来' : '创建 Curio 账号' }}</h1>
        <p v-if="login">登录 Curio，继续你的对话</p>
        <p v-else-if="!disabled">邮箱仅用于登录，无需验证，也不会收到邮件。</p>
      </div>
      <template v-else>
        <div class="flex items-center gap-2">
          <img
            src="/favicon.svg"
            alt=""
            width="26"
            height="26"
            class="rounded-[var(--radius-sm)]"
          />
          <div class="flex items-baseline gap-1.5">
            <span class="text-base font-semibold tracking-tight text-[var(--text-primary)]">
              Curio
            </span>
            <span
              v-if="APP_VERSION"
              class="text-[13px] leading-none tabular-nums text-[var(--text-muted)]"
            >
              {{ APP_VERSION }}
            </span>
          </div>
        </div>
        <h1 id="access-title" class="mt-6 text-2xl font-semibold tracking-tight">
          {{ titles[page] }}
        </h1>
      </template>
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
        <p v-else-if="recover" class="auth-note mt-2">
          普通用户请联系管理员获取你专用的密码重置码（15 分钟内有效）。
        </p>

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
                :placeholder="branded ? 'name@example.com' : undefined"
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
              :placeholder="branded ? (login ? '输入密码' : '设置密码') : undefined"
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
              :placeholder="branded ? '再次输入密码' : undefined"
              autocomplete="new-password"
              :error="faults.confirm"
              @update:model-value="faults.confirm = ''"
              @blur="compare"
            />
            <OneTimeCode
              v-if="page === 'register'"
              id="invite-code"
              placeholder="输入管理员提供的邀请码"
              v-model="code"
              :label="codeLabel"
              :error="faults.code"
              @update:model-value="faults.code = ''"
            />
            <div v-if="login" class="-mt-1">
              <div class="flex items-center justify-between gap-2">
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
                <RouterLink v-if="!busy" class="reset-link" to="/recover">忘记密码</RouterLink>
              </div>
              <p id="keep-hint" class="auth-note">
                {{
                  remember
                    ? '14 天未使用将自动退出，最长保持 90 天。公用设备请取消勾选。'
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
              branded
                ? 'submit-action group rounded-xl bg-white text-[15px] font-semibold text-black hover:bg-zinc-100'
                : ''
            "
            :disabled="busy"
          >
            <LoaderCircle v-if="busy" :size="17" class="animate-spin" aria-hidden="true" />
            {{ busy ? '正在提交…' : titles[page] }}
            <ArrowRight
              v-if="branded && !busy"
              :size="17"
              aria-hidden="true"
              class="motion-safe:transition-transform group-hover:translate-x-0.5"
            />
          </Button>
        </form>
      </template>
      <nav v-if="!setup && !busy" class="access-links" aria-label="登录与注册">
        <template v-if="login">
          <RouterLink
            v-if="auth.view?.user_access_enabled"
            to="/register"
            aria-label="有邀请码？注册"
            >有邀请码？<strong>注册</strong></RouterLink
          >
          <span v-else class="auth-note">暂未开放普通用户访问</span>
        </template>
        <RouterLink
          v-else-if="page === 'register' && !disabled"
          to="/login"
          aria-label="已有账号？登录"
          >已有账号？<strong>登录</strong></RouterLink
        >
        <RouterLink v-else to="/login">返回登录</RouterLink>
        <a
          v-if="branded"
          :href="deploymentGuide"
          target="_blank"
          rel="noopener noreferrer"
          class="deploy-link"
        >
          没有邀请码？<span>去 GitHub 下载并自行部署</span>
          <ArrowUpRight :size="14" aria-hidden="true" />
        </a>
      </nav>
    </section>
  </main>
</template>

<style scoped>
.branded {
  position: relative;
  isolation: isolate;
  overflow: clip;
  background: var(--brand-canvas);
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
  --inset: 36px;
  width: min(424px, 100% - 32px);
  padding: 32px var(--inset) 0;
  border-radius: 22px;
  border: 1px solid var(--brand-card-border);
  background: var(--brand-card-background);
  box-shadow: var(--brand-card-shadow);
}
.access-heading {
  text-align: center;
}
.access-heading img {
  display: block;
  margin: 0 auto 16px;
  border-radius: 25%;
  box-shadow: var(--brand-icon-shadow);
}
.access-heading h1 {
  font-size: 26px;
  font-weight: 600;
  line-height: 1.35;
  letter-spacing: -0.02em;
}
.access-heading p {
  margin-top: 6px;
  font-size: 14px;
  color: var(--text-secondary);
  text-wrap: balance;
}
.branded form {
  margin-block: 24px;
}
.branded :deep(.auth-field label) {
  color: var(--brand-label);
}
.branded :deep(.auth-input) {
  border-radius: 11px;
  height: 46px;
  padding-inline: 14px;
  background-color: var(--brand-input);
  transition:
    border-color 150ms,
    box-shadow 150ms;
}
.branded :deep(.auth-input::placeholder) {
  color: var(--brand-placeholder);
  font-size: 14px;
}
.branded :deep(.auth-input:hover:not([aria-invalid='true'])) {
  border-color: var(--brand-input-hover);
}
.branded :deep(.auth-input:focus) {
  outline: 2px solid var(--accent-primary);
  outline-offset: 1px;
  box-shadow: var(--brand-focus-shadow);
}
.branded :deep(.auth-note) {
  color: var(--brand-note);
  text-wrap: pretty;
}
.reset-link {
  display: inline-flex;
  align-items: center;
  min-height: 44px;
  font-size: 14px;
  color: var(--brand-link);
}
.reset-link:hover {
  text-decoration: underline;
}
.submit-action {
  min-height: 46px;
  gap: 8px;
}
.branded .access-links {
  flex-direction: column;
  justify-content: center;
  padding: 6px 0;
  margin: 22px calc(-1 * var(--inset)) 0;
  border-top: 1px solid var(--brand-footer-border);
  border-radius: 0 0 22px 22px;
  background: var(--brand-footer-background);
}
.branded .access-links a {
  color: var(--text-secondary);
}
.branded .access-links .deploy-link {
  font-size: 13px;
  gap: 3px;
}
.deploy-link span,
.deploy-link svg {
  color: var(--brand-link);
}
.branded .access-links strong {
  margin-left: 4px;
  font-weight: 600;
  color: white;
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
    --inset: clamp(18px, 6vw, 26px);
    padding-top: 26px;
  }
  .access-heading img {
    width: 40px;
    height: 40px;
    margin-bottom: 12px;
  }
  .access-heading h1 {
    font-size: 24px;
  }
  .branded form {
    margin-block: 18px;
  }
  .branded .access-links {
    margin-top: 18px;
  }
}
</style>
