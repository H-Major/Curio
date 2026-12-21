<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import ModelEffortPicker from '@/components/workspace/ModelEffortPicker.vue';
import { harnessLabel } from '@/lib/harnessLabel';
import { GO_WARNING, historicalModel, sourceKey, sourceLabel } from '@/lib/opencode';
import { pushToast } from '@/lib/toast';
import { useSettingsStore } from '@/stores';
import type { TitleConfig } from '@/types/api';
import BackgroundModelControls from './BackgroundModelControls.vue';

const settings = useSettingsStore();
const saved = computed<TitleConfig | null>(() => {
  const s = settings.globalSettings;
  if (s.title_config) return s.title_config;
  return s.auxiliary_model
    ? { harness_id: settings.activeHarnessId, model: s.auxiliary_model, effort: s.auxiliary_effort }
    : null;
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
const models = computed(() => settings.modelsFor(harness.value, 'title'));
const sources = computed(() =>
  Array.from(new Map(models.value.map((m) => [sourceKey(m), sourceLabel(m)]))),
);
const selected = computed(() => models.value.find((m) => m.id === model.value));
const valid = computed(() => {
  const cap = selected.value;
  return (
    cap?.available &&
    (!grouped.value || (source.value && sourceKey(cap) === source.value)) &&
    (!cap.supports_effort || cap.efforts.some((e) => e.value === effort.value))
  );
});
const active = computed(
  () =>
    saved.value &&
    settings.modelsFor(saved.value.harness_id, 'title').find((m) => m.id === saved.value?.model),
);

function resetModel() {
  model.value = null;
  effort.value = null;
}

function selectModel(id: string) {
  if (!id) {
    resetModel();
    if (saved.value) void save(true);
    return;
  }
  if (id === model.value) return;
  model.value = id;
  effort.value = null;
  if (valid.value) void save();
}

function selectEffort(value: string | null) {
  if (value === effort.value) return;
  effort.value = value;
  if (valid.value) void save();
}

function restore() {
  harness.value = saved.value?.harness_id ?? settings.activeHarnessId;
  source.value =
    grouped.value && saved.value
      ? settings.accountCapabilities
        ? active.value
          ? sourceKey(active.value)
          : ''
        : [saved.value.connection_id, saved.value.source].join(':')
      : '';
  model.value = saved.value?.model ?? null;
  effort.value =
    saved.value?.effort ??
    (!settings.accountCapabilities && grouped.value && model.value ? 'default' : null);
}
// Updating other settings also replaces the settings object. Keep an incomplete choice local.
watch(
  [() => saved.value?.harness_id, () => saved.value?.model, () => saved.value?.effort],
  restore,
  { immediate: true },
);

async function save(clear = false) {
  if (settings.isSavingSettings) return;
  if (!clear && (!valid.value || !selected.value)) return;
  const cap = selected.value;
  const config: TitleConfig | null =
    clear || !cap
      ? null
      : {
          harness_id: harness.value,
          model: cap.id,
          effort: effort.value,
          ...(!settings.accountCapabilities &&
          grouped.value &&
          cap.source !== 'google' &&
          cap.source !== 'gemini_key'
            ? { source: cap.source, connection_id: cap.connection_id }
            : {}),
        };
  try {
    await settings.patchGlobalSettings({ title_config: config });
    restore();
  } catch (err) {
    if (!settings.accountCapabilities) restore();
    pushToast(err instanceof Error ? err.message : '标题辅助保存失败', { variant: 'danger' });
  }
}
</script>

<template>
  <section class="space-y-2 text-xs">
    <h3 class="text-sm font-semibold text-[var(--text-primary)]">标题辅助</h3>
    <p class="leading-relaxed text-[var(--text-secondary)]">
      后台会将「新建会话」和未命名子分支的首问发给所选模型，生成约 10
      字的标题，可能额外计费。未设置时，新会话用首问开头命名。
    </p>
    <p v-if="saved && !active?.available" class="text-[var(--status-warning)]">
      {{ historicalModel(saved.model) }} 不可用，已暂停自动命名。请重新连接或改选。
    </p>
    <p v-else class="text-[var(--text-muted)]">
      当前{{ saved ? '使用 ' + harnessLabel(saved.harness_id) + ' · ' + active?.label : '未设置' }}
    </p>
    <BackgroundModelControls
      purpose="title"
      :harness="harness"
      :can-clear="!!saved"
      @select-harness="
        harness = $event;
        source = '';
        resetModel();
      "
      @clear="save(true)"
    >
      <template v-if="grouped" #source>
        <select
          v-model="source"
          aria-label="标题来源"
          :disabled="settings.isSavingSettings"
          class="col-span-full min-w-0 rounded-md border border-[var(--border-default)] bg-[var(--bg-surface)] p-2 @min-[30rem]:col-span-1"
          @change="resetModel"
        >
          <option value="">选择来源</option>
          <option v-for="[id, label] in sources" :key="id" :value="id">{{ label }}</option>
        </select>
      </template>
      <ModelEffortPicker
        auxiliary
        embedded
        :harness-id="harness"
        :source="grouped ? source : undefined"
        :model="model"
        :effort="effort"
        :disabled="settings.isSavingSettings || (grouped && !source)"
        @update:model="selectModel"
        @update:effort="selectEffort"
      />
    </BackgroundModelControls>
    <p v-if="grouped && !sources.length" class="text-[var(--text-secondary)]">
      请先在 {{ harnessLabel(harness) }} 设置中连接服务并勾选要展示的模型。
    </p>
    <p v-if="selected?.source === 'go'" class="text-[var(--status-warning)]">{{ GO_WARNING }}</p>
  </section>
</template>
