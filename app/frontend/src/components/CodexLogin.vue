<script setup lang="ts">
import { ref, watch } from 'vue';
import ConfirmDialog from '@/components/modals/ConfirmDialog.vue';
import { Copy, LogIn, LogOut } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import { useSettingsStore } from '@/stores';
import { pushToast } from '@/lib/toast';

const props = defineProps<{ inSettings?: boolean }>();
const confirmLogout = ref(false);
const showReusePrompt = ref(false);
const settings = useSettingsStore();
const local = ['127.0.0.1', 'localhost'].includes(window.location.hostname);

watch(
  () => [
    props.inSettings,
    local,
    settings.isInitialized,
    settings.capabilities?.auth_status,
    settings.capabilities?.host_login_available,
    settings.loginPending,
    settings.reusePromptHandled,
  ],
  ([inSettingsVal, isLocal, initialized, authStatus, hostAvail, pending, handled]) => {
    if (
      !inSettingsVal &&
      isLocal &&
      initialized &&
      authStatus === 'unauthenticated' &&
      hostAvail &&
      !pending &&
      !handled
    ) {
      showReusePrompt.value = true;
    } else if (authStatus === 'authenticated') {
      showReusePrompt.value = false;
    }
  },
  { immediate: true },
);

async function confirmReuse() {
  await settings.reuseHostCodexLogin();
  showReusePrompt.value = false;
}

async function declineReuseAndCreateNew() {
  showReusePrompt.value = false;
  settings.dismissReusePrompt();
  await settings.startLogin();
}

function handlePromptOpenChange(open: boolean) {
  showReusePrompt.value = open;
  if (!open) {
    settings.dismissReusePrompt();
  }
}

async function signOut() {
  await settings.logoutCodex();
  confirmLogout.value = false;
}

async function recheck() {
  try {
    const caps = await settings.recheckConnection();
    if (caps.auth_status === 'authenticated') pushToast('Codex 已登录', { variant: 'success' });
  } catch {
    pushToast('检测失败，请稍后重试', { variant: 'danger' });
  }
}

function copyCodeAndOpen() {
  if (settings.loginCode && typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
    void navigator.clipboard.writeText(settings.loginCode).then(
      () => pushToast('已复制授权码，请在新页面粘贴完成授权', { variant: 'info' }),
      () => undefined,
    );
  }
  if (settings.loginUrl && typeof window !== 'undefined' && typeof window.open === 'function') {
    window.open(settings.loginUrl, '_blank', 'noopener,noreferrer');
  }
}
</script>

<template>
  <template v-if="inSettings && local && settings.capabilities?.supports_logout && settings.capabilities.auth_status === 'authenticated'">
    <Button variant="outline" size="xs" :disabled="settings.isCheckingConnection || settings.signingOut" @click="confirmLogout = true">
      <LogOut :size="14" />退出登录
    </Button>
    <ConfirmDialog
      v-model:open="confirmLogout"
      title="退出 Codex 登录？"
      description="仅退出 CurioTree。本机 Codex CLI 会保持登录。重新登录 CurioTree 后即可继续提问。"
      confirm-label="确认退出"
      :loading="settings.signingOut"
      @confirm="signOut"
    />
  </template>
  <div
    v-else-if="settings.capabilities?.auth_status === 'unauthenticated' || settings.loginPending"
    class="flex shrink-0 flex-wrap items-center justify-center gap-2 text-sm text-[var(--text-primary)]"
    :class="inSettings ? '' : 'bg-[var(--accent-primary-soft)] px-4 py-2'"
    role="status"
  >
    <template v-if="!local">
      请在启动服务的电脑上打开 Local 地址登录 Codex，再点重新检测。
    </template>
    <template v-else-if="settings.loginPending">
      <span v-if="settings.isCheckingConnection">正在连接 Codex…</span>
      <template v-else-if="settings.loginUrl && settings.loginCode">
        <span>请打开授权页面并输入一次性授权码：</span>
        <code
          data-testid="codex-device-code"
          class="rounded border border-[var(--border-default)] bg-[var(--bg-canvas)] px-2 py-0.5 font-mono text-xs font-semibold tracking-wider text-[var(--text-primary)]"
        >
          {{ settings.loginCode }}
        </code>
        <Button data-testid="codex-copy-open-btn" size="xs" @click="copyCodeAndOpen">
          <Copy :size="13" />复制授权码并打开登录页
        </Button>
        <a :href="settings.loginUrl" target="_blank" rel="noopener noreferrer" class="text-xs underline">
          仅打开页面
        </a>
        <Button variant="ghost" size="xs" @click="settings.cancelLogin">取消</Button>
      </template>
      <template v-else-if="settings.loginUrl">
        请在浏览器中完成授权，登录后将自动连接。
        <a :href="settings.loginUrl" target="_blank" rel="noopener noreferrer" class="underline">
          手动打开登录页
        </a>
        <Button variant="ghost" size="xs" @click="settings.cancelLogin">取消</Button>
      </template>
      <template v-else>
        正在获取 Codex 授权链接，请稍候…
        <Button variant="ghost" size="xs" @click="settings.cancelLogin">取消</Button>
      </template>
    </template>
    <template v-else-if="settings.capabilities?.host_login_available">
      <span>{{ settings.loginMessage || (inSettings ? '检测到本机已有 Codex 登录' : '检测到本机已有 Codex 登录，可直接使用或新建独立凭据。') }}</span>
      <Button
        data-testid="codex-reuse-btn"
        :size="inSettings ? 'xs' : 'sm'"
        :disabled="settings.isCheckingConnection || settings.reusingHostLogin"
        @click="settings.reuseHostCodexLogin"
      >
        {{ settings.reusingHostLogin ? '验证中…' : '直接使用本机登录' }}
      </Button>
      <Button
        data-testid="codex-login-btn"
        variant="outline"
        :size="inSettings ? 'xs' : 'sm'"
        :disabled="settings.isCheckingConnection || settings.reusingHostLogin"
        @click="settings.startLogin"
      >
        <LogIn :size="15" />新建独立登录
      </Button>
    </template>
    <template v-else>
      {{ settings.loginMessage || (inSettings ? '' : '登录 Codex 后即可开始提问。') }}
      <Button
        data-testid="codex-login-btn"
        :size="inSettings ? 'xs' : 'sm'"
        :disabled="settings.isCheckingConnection || settings.reusingHostLogin"
        @click="settings.startLogin"
      >
        <LogIn :size="15" />{{ inSettings ? '登录' : '登录 Codex' }}
      </Button>
    </template>
    <Button v-if="!inSettings && !settings.loginPending" variant="ghost" size="xs" :disabled="settings.isCheckingConnection || settings.reusingHostLogin" @click="recheck">
      {{ settings.isCheckingConnection ? '检测中…' : '重新检测' }}
    </Button>

    <ConfirmDialog
      v-if="!inSettings"
      :open="showReusePrompt"
      title="检测到本机已有 Codex 登录"
      description="检测到当前电脑上已有可用的 Codex CLI 登录凭据，是否直接使用？"
      detail="如果直接使用，当本机已有的 Codex CLI 登录凭据失效时会影响 CurioTree。"
      confirm-label="是，直接使用"
      cancel-label="否，新建凭据"
      :danger="false"
      :loading="settings.reusingHostLogin"
      @update:open="handlePromptOpenChange"
      @confirm="confirmReuse"
      @cancel="declineReuseAndCreateNew"
    />
  </div>
</template>
