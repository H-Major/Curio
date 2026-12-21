<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { harnessLabel } from '@/lib/harnessLabel';
import { historicalModel, modelDetails } from '@/lib/opencode';
import { pushToast } from '@/lib/toast';
import { useSettingsStore } from '@/stores';
import BackgroundModelControls from './BackgroundModelControls.vue';

const settings = useSettingsStore();
const current = computed(() => settings.globalSettings.branch_summary);
function summaryModels(id: string) {
  return settings.modelsFor(id, 'summary');
}
const currentModel = computed(
  () =>
    current.value &&
    summaryModels(current.value.harness_id).find((m) => m.id === current.value?.model),
);
const harness = ref('');
const model = ref('');
const effort = ref('');
const models = computed(() => summaryModels(harness.value));
const selected = computed(() => models.value.find((m) => m.id === model.value));
const choices = computed(() => selected.value?.efforts ?? []);
const needsEffort = computed(
  () => selected.value?.supports_effort && !choices.value.some((o) => o.value === effort.value),
);
const lostEffort = computed(
  () =>
    currentModel.value?.available && !currentModel.value.supports_effort && current.value?.effort,
);

function restore() {
  harness.value = current.value?.harness_id ?? settings.activeHarnessId;
  model.value = current.value?.model ?? '';
  // Mirror the legacy scheduler when an older preference has no saved effort.
  effort.value = settings.accountCapabilities
    ? (current.value?.effort ?? '')
    : selected.value?.supports_effort
      ? (current.value?.effort ??
        choices.value.find((o) => o.value === 'default')?.value ??
        choices.value[0]?.value ??
        '')
      : '';
}
watch(
  [() => current.value?.harness_id, () => current.value?.model, () => current.value?.effort],
  restore,
  { immediate: true },
);

function selectModel(id: string) {
  model.value = id;
  effort.value = '';
  if (!id || !selected.value?.supports_effort) void save();
}

async function save() {
  if (
    settings.isSavingSettings ||
    (model.value && (!selected.value?.available || needsEffort.value))
  )
    return;
  try {
    await settings.patchGlobalSettings({
      branch_summary: model.value
        ? { harness_id: harness.value, model: model.value, effort: effort.value || null }
        : null,
    });
    restore();
  } catch (e) {
    if (!settings.accountCapabilities) restore();
    pushToast(e instanceof Error ? e.message : '摘要配置失败', { variant: 'danger' });
  }
}
</script>

<template>
  <section class="space-y-2 text-xs text-[var(--text-primary)]">
    <h3 class="text-sm font-semibold">分支摘要</h3>
    <p class="leading-relaxed text-[var(--text-secondary)]">
      新分支优先使用问答原文。仅超出预算时，所选摘要服务才会收到需要压缩的早期问答。会话重建使用本轮问答模型。
    </p>
    <BackgroundModelControls
      purpose="summary"
      :harness="harness"
      :can-clear="!!current"
      @select-harness="
        harness = $event;
        model = '';
        effort = '';
      "
      @clear="selectModel('')"
    >
      <select
        :value="selected ? model : ''"
        aria-label="分支摘要模型"
        class="min-w-0 rounded-md border border-[var(--border-default)] bg-[var(--bg-surface)] p-2"
        :disabled="settings.isSavingSettings"
        @change="selectModel(($event.target as HTMLSelectElement).value)"
      >
        <option value="">未设置</option>
        <option v-for="item in models" :key="item.id" :value="item.id" :disabled="!item.available">
          {{ item.label }}{{ item.native_id ? ' · ' + modelDetails(item) : '' }}
        </option>
      </select>
      <select
        v-model="effort"
        aria-label="分支摘要思考强度"
        class="max-w-full rounded-md border border-[var(--border-default)] bg-[var(--bg-surface)] p-2 disabled:opacity-55"
        :disabled="settings.isSavingSettings || !selected?.available || !selected.supports_effort"
        @change="save"
      >
        <option v-if="!selected" value="">请先选择模型</option>
        <option v-else-if="!selected.supports_effort" value="">模型默认</option>
        <option v-else-if="needsEffort" :value="effort" disabled>请选择思考强度</option>
        <option v-for="opt in choices" :key="opt.value" :value="opt.value">{{ opt.label }}</option>
      </select>
    </BackgroundModelControls>
    <p v-if="needsEffort" role="status" class="text-[var(--status-warning)]">
      请选择思考强度以保存
    </p>
    <p
      v-if="
        !settings.accountCapabilities &&
        (current?.harness_id === 'opencode' ||
          current?.harness_id === 'antigravity' ||
          current?.harness_id === 'dsh') &&
        !currentModel
      "
      class="text-[var(--status-warning)]"
    >
      原摘要模型已隐藏或提供商不可用。请在
      {{ harnessLabel(current.harness_id) }} 设置中恢复，或改选摘要模型。
    </p>
    <p v-else-if="lostEffort" class="text-[var(--status-warning)]">
      原摘要模型已不支持调整思考强度。请清空后重新选择，或改选模型。
    </p>
    <p v-else-if="current && !currentModel?.available" class="text-[var(--status-warning)]">
      原摘要模型 {{ historicalModel(current.model) }} 不可用。请重新连接或改选模型。
    </p>
    <p
      v-else-if="current && (current.harness_id !== harness || current.model !== model)"
      class="text-[var(--text-muted)]"
    >
      当前使用 {{ harnessLabel(current.harness_id) }} · {{ currentModel?.label }}
    </p>
  </section>
</template>
