<script setup lang="ts">
import { ref } from 'vue';
import { CheckCircle2 } from 'lucide-vue-next';
import Alert from '@/components/ui/Alert.vue';
import Button from '@/components/ui/Button.vue';
import { pushToast } from '@/lib/toast';
import { useSettingsStore } from '@/stores';
import ModelEffortPicker from './ModelEffortPicker.vue';
import UsageBar from './UsageBar.vue';

const settingsStore = useSettingsStore();
const containerRef = ref<HTMLElement | null>(null);

async function handleConfirmFirstUse() {
  try {
    await settingsStore.confirmFirstUse();
    pushToast('已确认默认模型与思考强度', { variant: 'success' });
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '确认默认组合失败', { variant: 'danger' });
  }
}

function focusModelPicker() {
  const selectEl = containerRef.value?.querySelector('select');
  selectEl?.focus();
}

defineExpose({
  focusModelPicker,
});
</script>

<template>
  <footer
    ref="containerRef"
    aria-label="全局模型与额度状态栏"
    data-testid="workspace-status-bar"
    class="shrink-0 border-t border-[var(--border-default)] bg-[var(--bg-sidebar)]/85 px-3 py-2 sm:px-4"
  >
    <div class="space-y-2">
      <!-- 首次使用模型与档位确认横幅（全局仅展示一次，对齐 PRD §5.8 AC-25） -->
      <Alert v-if="settingsStore.needsFirstUseConfirmation" variant="info" class="items-center py-2">
        <CheckCircle2 :size="15" :stroke-width="1.75" class="shrink-0 text-[var(--accent-primary)]" />
        <div class="min-w-0 flex-1 text-xs">
          <span class="font-medium">首次使用前请确认模型与思考强度：</span>
          <span class="text-[var(--text-secondary)]">
            已为您预选 {{ settingsStore.effectiveModelLabel }} · {{ settingsStore.effectiveEffortLabel }}，可直接确认或在下方改选。
          </span>
        </div>
        <Button size="xs" @click="handleConfirmFirstUse">
          确认当前组合
        </Button>
      </Alert>

      <!-- 底部统一状态栏：左侧全局模型与思考强度，右侧全局 5h / Week 额度余量 -->
      <div class="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
        <ModelEffortPicker
          :model="settingsStore.globalSettings.model"
          :effort="settingsStore.globalSettings.effort"
          @update:model="settingsStore.selectGlobalModel($event)"
          @update:effort="settingsStore.selectGlobalEffort($event)"
        />
        <UsageBar :show-context="false" />
      </div>
    </div>
  </footer>
</template>
