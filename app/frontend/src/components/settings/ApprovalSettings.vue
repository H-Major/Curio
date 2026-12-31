<script setup lang="ts">
import { computed, ref } from 'vue';
import { Check } from 'lucide-vue-next';
import ConfirmDialog from '@/components/modals/ConfirmDialog.vue';
import { useSettingsStore } from '@/stores/settings';
import type { ApprovalMode } from '@/types/api';
import SettingRow from './SettingRow.vue';

defineProps<{ demo: boolean }>();
const settings = useSettingsStore();
const selected = computed(() => settings.globalSettings.approval_mode ?? 'auto');
const confirming = ref(false);
const saving = ref<ApprovalMode>();
const checked = computed(() => (confirming.value ? 'auto' : (saving.value ?? selected.value)));
const error = ref('');
const options = [
  { id: 'auto', label: '自动审批', detail: '允许 AI 直接执行读写文件和命令，减少弹窗打断。' },
  { id: 'manual', label: '手动审批', detail: '逐次确认 Harness 发来的权限请求。原生配置已允许的操作可能直接执行。' },
] as const;

function choose(mode: ApprovalMode) {
  if (mode === selected.value) return;
  if (mode === 'auto') confirming.value = true;
  else void save(mode);
}

async function save(mode: ApprovalMode) {
  saving.value = mode;
  confirming.value = false;
  error.value = '';
  try {
    await settings.savePreferences({ approval_mode: mode });
  } catch (err) {
    error.value = err instanceof Error ? err.message : '未能保存工具权限，请重新选择。';
  } finally {
    saving.value = undefined;
  }
}
</script>

<template>
  <SettingRow
v-if="!demo" label="原生工具权限" wide
    description="对话、自动命名和摘要均可使用所选 Harness 的原生工具，包括读写文件和执行命令。长期授权和需要填写的问题仍由你决定。">
    <span class="text-sm text-[var(--text-secondary)]">已开放</span>
  </SettingRow>
  <SettingRow
v-else
    label="工具权限"
    wide
    :description="
      demo ? '所有 Harness 共用，仅限本次体验登录。' : '所有 Harness 共用，同一账号跨设备同步。'
    "
  >
    <div
      role="radiogroup"
      aria-label="工具权限"
      class="grid grid-cols-[repeat(auto-fit,minmax(min(165px,100%),1fr))] gap-2"
    >
      <label
        v-for="option in options"
        :key="option.id"
        class="relative flex cursor-pointer flex-col gap-1 rounded-[var(--radius-md)] border px-3 py-2 focus-within:ring-2 focus-within:ring-[var(--accent-primary)] has-disabled:cursor-wait"
        :class="
          checked === option.id
            ? 'border-[var(--accent-primary)] bg-[var(--accent-primary-soft)] text-[var(--text-primary)]'
            : 'border-[var(--border-default)] bg-[var(--bg-canvas)] text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)]'
        "
      >
        <input
          type="radio"
          name="approval-mode"
          class="sr-only"
          :aria-label="option.label"
          :value="option.id"
          :checked="checked === option.id"
          :disabled="!settings.accountSettings || settings.isSavingSettings"
          @change="choose(option.id)"
        />
        <span class="flex items-center justify-between text-xs font-semibold">
          {{ option.label }}
          <Check v-if="checked === option.id" :size="14" aria-hidden="true" />
        </span>
        <span class="text-[11px] leading-snug text-[var(--text-muted)]">{{ option.detail }}</span>
      </label>
    </div>
    <p class="text-xs leading-relaxed text-[var(--text-secondary)]">
      从下一次发送起生效。自动审批可能直接运行命令或修改文件，长期授权仍需确认。
    </p>
    <p v-if="error" role="alert" class="text-xs text-[var(--status-danger)]">{{ error }}</p>
  </SettingRow>
  <ConfirmDialog
    v-model:open="confirming"
    title="开启自动审批？"
    description="所有 Harness 都可以在已有权限内直接执行操作，可能会运行命令或修改这台电脑上的文件。"
    confirm-label="开启自动审批"
    focus-cancel
    @confirm="save('auto')"
  />
</template>
