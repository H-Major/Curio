<script setup lang="ts">
import { computed, ref } from 'vue';
import { ArrowRight, CheckCircle2, RefreshCw, Save, XCircle } from 'lucide-vue-next';
import CodexLogin from '@/components/CodexLogin.vue';
import Badge from '@/components/ui/Badge.vue';
import Button from '@/components/ui/Button.vue';
import Input from '@/components/ui/Input.vue';
import { pushToast } from '@/lib/toast';
import { formatDateTime } from '@/lib/utils';
import { useSettingsStore } from '@/stores';

const emit = defineEmits<{ models: [] }>();
const settingsStore = useSettingsStore();
const codexPathInput = ref(settingsStore.globalSettings.codex_path);
const acpPathInput = ref(settingsStore.globalSettings.acp_adapter_path);

const connectionBadge = computed(() => {
  const status = settingsStore.capabilities?.connection_status;
  if (status === 'connected') return { variant: 'success' as const, label: '已连接' };
  if (status === 'error') return { variant: 'danger' as const, label: '连接异常' };
  return { variant: 'danger' as const, label: '未连接' };
});

const authBadge = computed(() => {
  const status = settingsStore.capabilities?.auth_status;
  if (status === 'authenticated') return { variant: 'success' as const, label: '已认证' };
  if (status === 'unauthenticated') return { variant: 'warning' as const, label: '未认证' };
  return { variant: 'default' as const, label: '未知' };
});

async function handleSavePaths() {
  try {
    await settingsStore.updateProgramPaths(codexPathInput.value, acpPathInput.value);
    pushToast('程序路径已保存', { variant: 'success' });
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '保存路径失败', { variant: 'danger' });
  }
}

async function handleRecheckConnection() {
  try {
    await settingsStore.updateProgramPaths(codexPathInput.value, acpPathInput.value);
    const res = await settingsStore.recheckConnection();
    pushToast(res.connection_message || '连接检测完成', {
      variant: res.connection_status === 'connected' ? 'success' : 'danger',
    });
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '连接检测失败', { variant: 'danger' });
  }
}
</script>

<template>
  <section class="space-y-4 text-[var(--text-primary)]">
    <header class="flex flex-wrap items-center justify-between gap-2">
      <h3 class="text-base font-semibold">
        <span class="font-normal text-[var(--text-muted)]">Codex / </span>连接
      </h3>
      <Button
        v-if="settingsStore.allModels.length"
        variant="outline"
        size="xs"
        @click="emit('models')"
      >
        查看模型 <ArrowRight :size="13" />
      </Button>
    </header>
    <div
      class="rounded-[var(--radius-lg)] border border-[var(--border-default)] bg-[var(--bg-canvas)] p-3.5 space-y-2.5"
    >
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex flex-wrap items-center gap-2">
          <Badge :variant="connectionBadge.variant">
            <CheckCircle2 v-if="connectionBadge.variant === 'success'" :size="12" />
            <XCircle v-else :size="12" />
            连接：{{ connectionBadge.label }}
          </Badge>
          <Badge :variant="authBadge.variant"> 认证：{{ authBadge.label }} </Badge>
        </div>
        <div class="flex flex-wrap items-center gap-2">
          <CodexLogin in-settings />
          <Button
            variant="outline"
            size="xs"
            :disabled="
              settingsStore.isCheckingConnection ||
              settingsStore.loginPending ||
              settingsStore.signingOut ||
              settingsStore.reusingHostLogin
            "
            @click="handleRecheckConnection"
          >
            <RefreshCw
              :size="13"
              :stroke-width="1.75"
              :class="settingsStore.isCheckingConnection ? 'animate-spin' : ''"
            />
            {{ settingsStore.isCheckingConnection ? '检测中…' : '重新检测' }}
          </Button>
        </div>
      </div>

      <p class="text-xs text-[var(--text-secondary)]">
        {{
          settingsStore.capabilities?.connection_message ||
          '点击「重新检测」核验本地 Codex 与 ACP 适配器状态。'
        }}
      </p>
      <div class="flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-[var(--text-muted)]">
        <span v-if="settingsStore.capabilities?.auth_account">
          账号：{{ settingsStore.capabilities.auth_account }}
        </span>
        <span v-if="settingsStore.capabilities?.checked_at">
          上次检测：{{ formatDateTime(settingsStore.capabilities.checked_at) }}
        </span>
        <span>
          {{
            settingsStore.capabilities?.auth_mode === 'reuse'
              ? '当前直接使用本机 Codex CLI 凭据，退出仅断开本应用'
              : 'CurioTree 独立保存登录状态，退出仅影响本应用'
          }}
        </span>
      </div>
    </div>

    <div class="space-y-3">
      <div class="space-y-1">
        <label
          for="codex-program-path"
          class="block text-xs font-medium text-[var(--text-secondary)]"
        >
          Codex 程序路径
        </label>
        <Input
          id="codex-program-path"
          v-model="codexPathInput"
          placeholder="例如 /usr/local/bin/codex"
        />
      </div>

      <div class="space-y-1">
        <label for="codex-acp-path" class="block text-xs font-medium text-[var(--text-secondary)]">
          ACP 适配器路径 / 命令
        </label>
        <Input
          id="codex-acp-path"
          v-model="acpPathInput"
          placeholder="例如 npx @agentclientprotocol/codex-acp"
        />
      </div>

      <div class="flex justify-end">
        <Button size="sm" :disabled="settingsStore.isSavingSettings" @click="handleSavePaths">
          <Save :size="14" :stroke-width="1.75" />
          保存路径
        </Button>
      </div>
    </div>
  </section>
</template>
