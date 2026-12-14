<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import ModelEffortPicker from '@/components/workspace/ModelEffortPicker.vue';
import { pushToast } from '@/lib/toast';
import { useSettingsStore } from '@/stores';

const settings = useSettingsStore();
const pending = ref<string | null>(null);
const model = computed(() => pending.value ?? settings.globalSettings.auxiliary_model);
watch(
  () => settings.globalSettings,
  () => {
    pending.value = null;
  },
);

async function save(id: string | null, effort: string | null) {
  try {
    await settings.patchGlobalSettings({ auxiliary_model: id, auxiliary_effort: effort });
  } catch (err) {
    pending.value = null;
    pushToast(err instanceof Error ? err.message : '辅助模型设置保存失败', { variant: 'danger' });
  }
}

function selectModel(id: string) {
  const cap = settings.getModelCapabilityById(id);
  const effort = settings.globalSettings.auxiliary_effort;
  if (cap?.supports_effort && !cap.efforts.some((e) => e.value === effort)) {
    pending.value = id;
    return;
  }
  return save(id || null, cap?.supports_effort ? effort : null);
}
</script>

<template>
  <div class="space-y-2">
    <h3 class="text-sm font-semibold text-[var(--text-primary)]">辅助模型与思考强度</h3>
    <p class="text-xs leading-relaxed text-[var(--text-secondary)]">
      请选用轻量、低消耗的模型，建议搭配较低的思考强度。辅助模型会根据节点首问在后台生成约 10 字的关键词标题。未设置时保留原有标题或选文摘要。
    </p>
    <div class="pt-1">
      <ModelEffortPicker
        auxiliary
        :model="model"
        :effort="pending ? null : settings.globalSettings.auxiliary_effort"
        :disabled="settings.isSavingSettings"
        @update:model="selectModel"
        @update:effort="save(model, $event)"
      />
    </div>
  </div>
</template>
