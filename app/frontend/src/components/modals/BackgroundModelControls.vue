<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import Button from '@/components/ui/Button.vue';
import ModelEffortPicker from '@/components/workspace/ModelEffortPicker.vue';
import { harnessLabel } from '@/lib/harnessLabel';
import { historicalModel, sourceKey, sourceLabel } from '@/lib/opencode';
import { pushToast } from '@/lib/toast';
import { useSettingsStore } from '@/stores';
import type { TitleConfig } from '@/types/api';

const props = defineProps<{ purpose: 'title' | 'summary' }>();
const settings = useSettingsStore();
const title = computed(() => props.purpose === 'title');
const heading = computed(() => (title.value ? '自动起标题' : '长对话自动总结'));
const saved = computed<TitleConfig | null>(() => {
  const s = settings.globalSettings;
  if (!title.value) {
    const summary = s.branch_summary;
    return summary ? { ...summary, effort: summary.effort ?? null } : null;
  }
  if (s.title_config) return s.title_config;
  return s.auxiliary_model
    ? { harness_id: settings.activeHarnessId, model: s.auxiliary_model, effort: s.auxiliary_effort }
    : null;
});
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
const grouped = computed(() =>
  settings.accountCapabilities
    ? settings.registered.get(harness.value)?.features.group_by === 'provider'
    : harness.value === 'opencode',
);
const models = computed(() => settings.modelsFor(harness.value, props.purpose));
const sources = computed(() => new Map(models.value.map((m) => [sourceKey(m), sourceLabel(m)])));
const selected = computed(() => models.value.find((m) => m.id === model.value));

function restore() {
  const config = saved.value;
  harness.value = config?.harness_id ?? settings.activeHarnessId;
  model.value = config?.model ?? null;
  source.value = grouped.value && active.value ? sourceKey(active.value) : '';
  effort.value = config?.effort ?? null;
  // Older simulator summaries used the native default or the first available effort.
  if (!settings.accountCapabilities && !effort.value && selected.value?.supports_effort) {
    const options = selected.value.efforts;
    if (!title.value) {
      effort.value = options.find((o) => o.value === 'default')?.value ?? options[0]?.value ?? null;
    } else if (grouped.value) effort.value = 'default';
  }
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
  if (next === effort.value) return;
  effort.value = next;
  void save();
}

async function save(clear = false) {
  if (settings.isSavingSettings) return;
  let config: TitleConfig | null = null;
  if (!clear) {
    const cap = selected.value;
    if (!cap?.available || (grouped.value && sourceKey(cap) !== source.value)) return;
    if (cap.supports_effort && !cap.efforts.some((o) => o.value === effort.value)) return;
    config = {
      harness_id: harness.value,
      model: cap.id,
      effort: cap.supports_effort ? effort.value : null,
    };
    if (title.value && !settings.accountCapabilities && grouped.value) {
      config.source = cap.source;
      config.connection_id = cap.connection_id;
    }
  }
  try {
    await settings.patchGlobalSettings(
      title.value ? { title_config: config } : { branch_summary: config },
    );
    restore();
  } catch (err) {
    if (!settings.accountCapabilities) restore();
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
      {{ historicalModel(saved.model) }} 不可用，请重新连接或改选模型。
    </p>
    <p
      v-else-if="active && !active.supports_effort && saved?.effort"
      class="text-[var(--status-warning)]"
    >
      原模型已不支持调整思考强度，请重新选择模型。
    </p>
    <p v-else class="break-words text-[var(--text-muted)]">
      当前{{ saved ? '使用 ' + harnessLabel(saved.harness_id) + ' · ' + active?.label : '未设置' }}
    </p>
    <div class="grid min-w-0 items-center gap-2 @min-[30rem]:grid-cols-[8rem_minmax(0,1fr)]">
      <select
        v-model="harness"
        :aria-label="title ? '自动起标题 Harness' : '长对话自动总结 Harness'"
        class="h-9 w-full min-w-0 rounded-md border border-[var(--border-default)] bg-[var(--bg-surface)] px-2"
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
        :aria-label="title ? '自动起标题服务商' : '长对话自动总结服务商'"
        :disabled="settings.isSavingSettings"
        class="h-9 w-full min-w-0 rounded-md border border-[var(--border-default)] bg-[var(--bg-surface)] px-2"
        @change="resetModel"
      >
        <option value="">选择服务商</option>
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
          :source="grouped ? source : undefined"
          :model="model"
          :effort="effort"
          :disabled="settings.isSavingSettings || !harness || (grouped && !source)"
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
