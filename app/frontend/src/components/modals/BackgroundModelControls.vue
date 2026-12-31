<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import Button from '@/components/ui/Button.vue';
import ModelEffortPicker from '@/components/workspace/ModelEffortPicker.vue';
import { modelName } from '@/composables/useModelChoices';
import { harnessLabel, historicalModelLabel } from '@/lib/harnessLabel';
import { sourceKey, sourceLabel } from '@/lib/opencode';
import { pushToast } from '@/lib/toast';
import { useSettingsStore } from '@/stores';
import type { TitleConfig } from '@/types/api';

const props = defineProps<{ purpose: 'title' | 'summary' | 'configuration' }>();
const settings = useSettingsStore();
const fields = {
  title: ['title_config', '自动起标题'],
  summary: ['branch_summary', '长对话自动总结'],
  configuration: ['configuration_model', '辅助配置模型'],
} as const;
const heading = computed(() => fields[props.purpose][1]);
const saved = computed<TitleConfig | null>(
  () => settings.globalSettings[fields[props.purpose][0]] ?? null,
);
const active = computed(() => {
  const config = saved.value;
  return (
    config &&
    settings.modelsFor(config.harness_id, props.purpose).find((m) => m.id === config.model)
  );
});
const harness = ref('');
const source = ref('');
const model = ref<string | null>(null);
const effort = ref<string | null>(null);
const grouped = computed(
  () => settings.registered.get(harness.value)?.features.group_by === 'provider',
);
const models = computed(() => settings.modelsFor(harness.value, props.purpose));
const sources = computed(() => new Map(models.value.map((m) => [sourceKey(m), sourceLabel(m)])));
const selected = computed(() => models.value.find((m) => m.id === model.value));

function restore() {
  const config = saved.value;
  harness.value = config?.harness_id ?? settings.configuredHarnessIds[0] ?? '';
  model.value = config?.model ?? null;
  source.value =
    props.purpose === 'configuration' && grouped.value && active.value ? sourceKey(active.value) : '';
  effort.value = config?.effort ?? null;
}

// A save for the other purpose must leave a partially edited choice intact.
watch(
  [() => saved.value?.harness_id, () => saved.value?.model, () => saved.value?.effort],
  restore,
  { immediate: true },
);

function resetModel() {
  model.value = effort.value = null;
}
function selectModel(id: string) {
  if (!id) {
    resetModel();
    if (saved.value) void save(true);
    return;
  }
  if (model.value === id && selected.value?.supports_effort) return;
  model.value = id;
  effort.value = null;
  if (!selected.value?.supports_effort) void save();
}
function selectEffort(next: string | null) {
  if (
    next === effort.value &&
    model.value === saved.value?.model &&
    harness.value === saved.value?.harness_id &&
    next === saved.value?.effort
  )
    return;
  effort.value = next;
  void save();
}

async function save(clear = false) {
  if (settings.isSavingSettings) return;
  let config: TitleConfig | null = null;
  if (!clear) {
    const cap = selected.value;
    if (!cap?.available || (grouped.value && source.value && sourceKey(cap) !== source.value))
      return;
    if (
      effort.value !== null &&
      cap.supports_effort &&
      !cap.efforts.some((o) => o.value === effort.value)
    )
      return;
    config = {
      harness_id: harness.value,
      model: cap.id,
      effort: cap.supports_effort ? effort.value : null,
    };
  }
  try {
    await settings.patchGlobalSettings({ [fields[props.purpose][0]]: config });
    restore();
  } catch (err) {
    restore();
    pushToast(err instanceof Error ? err.message : heading.value + '保存失败', {
      variant: 'danger',
    });
  }
}
</script>

<template>
  <section class="@container space-y-2 text-xs text-[var(--text-primary)]">
    <div class="flex min-h-7 items-center justify-between gap-2">
      <h3 class="text-sm font-semibold">{{ heading }}</h3>
      <Button
        v-if="saved"
        size="xs"
        variant="ghost"
        :aria-label="'清空' + heading"
        :disabled="settings.isSavingSettings"
        @click="save(true)"
        >清空</Button
      >
    </div>
    <p class="leading-relaxed text-[var(--text-secondary)]"><slot /></p>
    <p v-if="saved && !active?.available" class="text-[var(--status-warning)]">
      {{ historicalModelLabel(saved.harness_id, saved.model) }} 不可用，请重新连接或改选模型。
    </p>
    <p
      v-else-if="active && !active.supports_effort && saved?.effort"
      class="text-[var(--status-warning)]"
    >
      原模型已不支持调整思考强度，请重新选择模型。
    </p>
    <p v-else class="break-words text-[var(--text-muted)]">
      当前{{ saved && active ? '使用 ' + harnessLabel(saved.harness_id) + ' · ' + modelName(active) : '未设置' }}
    </p>
    <div class="grid min-w-0 items-center gap-2 @min-[30rem]:grid-cols-[8rem_minmax(0,1fr)]">
      <select
        v-model="harness"
        :aria-label="heading + ' Harness'"
        class="curio-select h-9 w-full min-w-0 pl-2.5"
        :disabled="settings.isSavingSettings"
        @change="
          source = '';
          resetModel();
        "
      >
        <option v-if="!harness" value="" disabled>选择 Harness</option>
        <option
          v-if="harness && !settings.configuredHarnessIds.includes(harness)"
          :value="harness"
          disabled
        >
          {{ harness }}
        </option>
        <option v-for="id in settings.configuredHarnessIds" :key="id" :value="id">
          {{ harnessLabel(id) }}
        </option>
      </select>
      <select
        v-if="grouped"
        v-model="source"
        :aria-label="heading + '服务商'"
        :disabled="settings.isSavingSettings"
        class="curio-select h-9 w-full min-w-0 pl-2.5"
        @change="resetModel"
      >
        <option value="">全部服务商</option>
        <option v-for="[id, label] in sources" :key="id" :value="id">{{ label }}</option>
      </select>
      <div
        class="grid min-w-0 items-center gap-2 @min-[25rem]:grid-cols-[minmax(0,1fr)_10rem]"
        :class="{ 'col-span-full': grouped }"
      >
        <ModelEffortPicker
          :auxiliary="purpose"
          embedded
          :harness-id="harness"
          :source="grouped && source ? source : undefined"
          :model="model"
          :effort="effort"
          :disabled="settings.isSavingSettings || !harness"
          @update:model="selectModel"
          @update:effort="selectEffort"
        />
      </div>
    </div>
    <p v-if="harness && !models.length" class="text-[var(--text-secondary)]">
      请先在 {{ harnessLabel(harness) }} 设置中检查连接和可用模型。
    </p>
  </section>
</template>
