<script setup lang="ts">
import { computed, ref } from 'vue';
import { useSettingsStore } from '@/stores';
import ModelEffortPicker from '../workspace/ModelEffortPicker.vue';
import { pushToast } from '@/lib/toast';
const props = defineProps<{ harnessId: string }>();
const settings = useSettingsStore();
const caps = computed(() => settings.harness(props.harnessId));
const saved = computed(() => settings.defaultsFor(props.harnessId));
const pending = ref<string | null>(null);
const hidden = computed(
  () => settings.globalSettings.harness_preferences?.[props.harnessId]?.hidden_models ?? [],
);
async function save(model: string | null, effort: string | null, hiddenModels = hidden.value) {
  const cap = caps.value?.models.find((m) => m.id === model);
  if (!model || !cap?.available) return;
  if (cap.supports_effort && !cap.efforts.some((e) => e.value === effort)) {
    pending.value = model;
    return;
  }
  try {
    await settings.patchGlobalSettings({
      harness_preferences: {
        [props.harnessId]: {
          model,
          effort: cap.supports_effort ? effort : null,
          hidden_models: hiddenModels,
        },
      },
    });
    pending.value = null;
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '保存失败', { variant: 'danger' });
  }
}
async function toggle(id: string, event: Event) {
  const input = event.target as HTMLInputElement;
  const next = new Set(hidden.value);
  if (input.checked) next.delete(id);
  else next.add(id);
  await save(saved.value.model, saved.value.effort, [...next]);
  input.checked = !hidden.value.includes(id);
}
</script>
<template>
  <section class="space-y-3 text-sm">
    <h3 class="text-lg font-semibold">默认模型与思考强度</h3>
    <ModelEffortPicker
      :harness-id="harnessId"
      :model="pending ?? saved.model"
      :effort="pending ? null : saved.effort"
      :disabled="settings.isSavingSettings"
      @update:model="save($event, saved.effort)"
      @update:effort="save(pending ?? saved.model, $event)"
    />
    <p class="text-xs text-[var(--text-muted)]">已开始的对话会保留原来的模型设置。取消勾选不影响「长对话自动总结」。</p>
    <label v-for="model in caps?.models" :key="model.id" class="flex items-center gap-2">
      <input
        type="checkbox"
        :checked="!hidden.includes(model.id)"
        :disabled="!!pending || settings.isSavingSettings || model.id === saved.model"
        @change="toggle(model.id, $event)"
      />
      {{ model.label }} {{ model.id === saved.model ? ' · 默认' : '' }}
    </label>
  </section>
</template>
