<script setup lang="ts">
import { LogIn } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import { useSettingsStore } from '@/stores';
import { pushToast } from '@/lib/toast';

const settings = useSettingsStore();
const local = ['127.0.0.1', 'localhost'].includes(window.location.hostname);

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
  <div
    v-if="settings.capabilities?.auth_status === 'unauthenticated' || settings.loginPending"
    class="flex shrink-0 flex-wrap items-center justify-center gap-2 bg-[var(--accent-primary-soft)] px-4 py-2 text-sm text-[var(--text-primary)]"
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
      {{ settings.loginMessage || '登录 Codex 后即可开始提问。' }}
      <Button size="sm" :disabled="settings.isCheckingConnection" @click="settings.startLogin">
        <LogIn :size="15" />登录 Codex
      </Button>
    </template>
    <Button v-if="!settings.loginPending" variant="ghost" size="xs" :disabled="settings.isCheckingConnection" @click="recheck">
      {{ settings.isCheckingConnection ? '检测中…' : '重新检测' }}
    </Button>
  </div>
</template>
