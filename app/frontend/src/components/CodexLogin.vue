<script setup lang="ts">
import { ref } from 'vue';
import ConfirmDialog from '@/components/modals/ConfirmDialog.vue';
import { LogIn, LogOut } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import { useSettingsStore } from '@/stores';
import { pushToast } from '@/lib/toast';

defineProps<{ inSettings?: boolean }>();
const confirmLogout = ref(false);
const settings = useSettingsStore();
const local = ['127.0.0.1', 'localhost'].includes(window.location.hostname);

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
      <template v-else>
        请在浏览器中完成授权，登录后将自动连接。
        <a v-if="settings.loginUrl" :href="settings.loginUrl" target="_blank" rel="noopener noreferrer" class="underline">
          手动打开登录页
        </a>
        <Button variant="ghost" size="xs" @click="settings.cancelLogin">取消</Button>
      </template>
    </template>
    <template v-else>
      {{ settings.loginMessage || (inSettings ? '' : '登录 Codex 后即可开始提问。') }}
      <Button :size="inSettings ? 'xs' : 'sm'" :disabled="settings.isCheckingConnection" @click="settings.startLogin">
        <LogIn :size="15" />{{ inSettings ? '登录' : '登录 Codex' }}
      </Button>
    </template>
    <Button v-if="!inSettings && !settings.loginPending" variant="ghost" size="xs" :disabled="settings.isCheckingConnection" @click="recheck">
      {{ settings.isCheckingConnection ? '检测中…' : '重新检测' }}
    </Button>
  </div>
</template>
