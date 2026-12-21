<script setup lang="ts">
import { ref } from 'vue';
import ConfirmDialog from '@/components/modals/ConfirmDialog.vue';
import { Copy, LogIn, LogOut } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import { useSettingsStore } from '@/stores';
import { pushToast } from '@/lib/toast';
import { localClient } from '@/composables/useConnectionSettings';

defineProps<{ inSettings?: boolean }>();
const confirmLogout = ref(false);
const showReusePrompt = ref(false);
const settings = useSettingsStore();
const local = localClient();

function signIn() {
  if (settings.capabilities?.host_login_available) showReusePrompt.value = true;
  else void settings.startLogin();
}

async function confirmReuse() {
  await settings.reuseHostCodexLogin();
  showReusePrompt.value = false;
}

async function declineReuseAndCreateNew() {
  showReusePrompt.value = false;
  await settings.startLogin();
}

async function signOut() {
  await settings.logoutCodex();
  confirmLogout.value = false;
}

async function recheck() {
  try {
    const caps = await settings.recheckConnection();
    if ('auth_status' in caps && caps.auth_status === 'authenticated') pushToast('Codex 已登录', { variant: 'success' });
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
    <Button variant="outline" size="sm" :disabled="settings.isCheckingConnection || settings.signingOut" @click="confirmLogout = true">
      <LogOut :size="13" />退出登录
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
    :class="
      inSettings
        ? settings.loginPending
          ? 'w-full space-y-2 rounded-lg bg-[var(--bg-subtle)] p-3 text-xs leading-relaxed text-[var(--text-primary)]'
          : 'flex shrink-0 flex-wrap items-center gap-2 text-xs text-[var(--text-primary)]'
        : 'flex shrink-0 flex-wrap items-center justify-center gap-2 bg-[var(--accent-primary-soft)] px-4 py-2 text-sm text-[var(--text-primary)]'
    "
    role="status"
  >
    <template v-if="!local">
      请在运行 CurioTree 的电脑上登录 Codex。
    </template>
    <template v-else-if="settings.loginPending">
      <template v-if="inSettings">
        <p v-if="settings.isCheckingConnection">正在连接 Codex…</p>
        <template v-else-if="settings.loginUrl && settings.loginCode">
          <p>请打开授权页面并输入一次性授权码：</p>
          <code
            data-testid="codex-device-code"
            class="block select-all font-mono text-base font-semibold tracking-wider text-[var(--text-primary)]"
          >
            {{ settings.loginCode }}
          </code>
          <div class="flex flex-wrap items-center gap-2">
            <Button data-testid="codex-copy-open-btn" size="xs" @click="copyCodeAndOpen">
              <Copy :size="13" />复制授权码并打开登录页
            </Button>
            <a
              :href="settings.loginUrl"
              target="_blank"
              rel="noopener noreferrer"
              class="text-[var(--accent-primary)] underline"
            >
              仅打开页面
            </a>
            <Button variant="outline" size="xs" @click="settings.cancelLogin">取消</Button>
          </div>
        </template>
        <template v-else-if="settings.loginUrl">
          <p>请在浏览器中完成授权，登录后将自动连接。</p>
          <div class="flex flex-wrap items-center gap-2">
            <a
              :href="settings.loginUrl"
              target="_blank"
              rel="noopener noreferrer"
              class="text-[var(--accent-primary)] underline"
            >
              手动打开登录页
            </a>
            <Button variant="outline" size="xs" @click="settings.cancelLogin">取消</Button>
          </div>
        </template>
        <template v-else>
          <p>正在获取 Codex 授权链接，请稍候…</p>
          <Button variant="outline" size="xs" @click="settings.cancelLogin">取消</Button>
        </template>
      </template>
      <template v-else>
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
    </template>
    <template v-else>
      <span v-if="inSettings && settings.loginMessage" class="text-[var(--status-warning)]">
        {{ settings.loginMessage }}
      </span>
      <template v-else-if="!inSettings">
        {{ settings.loginMessage || '登录 Codex 后即可开始提问。' }}
      </template>
      <Button
        data-testid="codex-login-btn"
        size="sm"
        :disabled="settings.isCheckingConnection || settings.reusingHostLogin"
        @click="signIn"
      >
        <LogIn :size="inSettings ? 14 : 15" />{{ inSettings ? '登录' : '登录 Codex' }}
      </Button>
    </template>
    <Button v-if="local && !inSettings && !settings.loginPending" variant="ghost" size="xs" :disabled="settings.isCheckingConnection || settings.reusingHostLogin" @click="recheck">
      {{ settings.isCheckingConnection ? '检测中…' : '重新检测' }}
    </Button>

    <ConfirmDialog
      v-if="local"
      v-model:open="showReusePrompt"
      title="检测到本机已有 Codex 登录"
      description="检测到当前电脑上已有可用的 Codex CLI 登录凭据，是否直接使用？"
      detail="如果直接使用，当本机已有的 Codex CLI 登录凭据失效时会影响 CurioTree。"
      confirm-label="是，直接使用"
      cancel-label="否，新建凭据"
      :danger="false"
      :loading="settings.reusingHostLogin"
      @confirm="confirmReuse"
      @cancel="declineReuseAndCreateNew"
    />
  </div>
</template>
