<script setup lang="ts">
import { computed } from 'vue';
import { AlertCircle, Cpu, Sparkles } from 'lucide-vue-next';
import Tooltip from '@/components/ui/Tooltip.vue';
import { useSettingsStore } from '@/stores';

const props = withDefaults(
  defineProps<{
    model: string | null;
    effort: string | null;
    disabled?: boolean;
    compact?: boolean;
    auxiliary?: boolean;
  }>(),
  {
    disabled: false,
    compact: false,
  },
);

const emit = defineEmits<{
  'update:model': [model: string];
  'update:effort': [effort: string | null];
}>();

const settingsStore = useSettingsStore();

const models = computed(() => settingsStore.availableModels);

const activeModelCap = computed(() => models.value.find((m) => m.id === props.model) ?? null);

const effortDisabled = computed(() => {
  if (props.disabled) return true;
  if (!activeModelCap.value) return !!props.auxiliary;
  return !activeModelCap.value.supports_effort;
});

const effortMismatch = computed(() => {
  const cap = activeModelCap.value;
  if (!cap || !cap.supports_effort) return false;
  if (!props.effort) return true;
  return !cap.efforts.some((e) => e.value === props.effort);
});

const effortDisabledReason = computed(
  () =>
    activeModelCap.value?.effort_disabled_reason ||
    '该模型不支持调节思考强度，将按模型默认行为运行。',
);

function onModelChange(event: Event) {
  const nextModel = (event.target as HTMLSelectElement).value;
  if (!nextModel && !props.auxiliary) return;
  emit('update:model', nextModel);
}

function onEffortChange(event: Event) {
  const nextEffort = (event.target as HTMLSelectElement).value;
  emit('update:effort', nextEffort || null);
}
</script>

<template>
  <div class="inline-flex flex-wrap items-center gap-1.5">
    <!-- 模型选择 -->
    <label class="inline-flex items-center gap-1">
      <Cpu v-if="!compact" :size="14" :stroke-width="1.75" class="text-[var(--text-muted)]" />
      <select
        :value="model ?? ''"
        :disabled="disabled || (models.length === 0 && !(auxiliary && model))"
        :aria-label="auxiliary ? '选择辅助模型' : '选择模型'"
        class="h-7 max-w-[170px] rounded-[var(--radius-sm)] border bg-[var(--bg-surface)] px-2 text-xs text-[var(--text-primary)] transition-colors focus:border-[var(--accent-primary)] focus:outline-none disabled:cursor-not-allowed disabled:opacity-50"
        :class="
          activeModelCap && !activeModelCap.available
            ? 'border-[var(--status-danger)]'
            : 'border-[var(--border-default)]'
        "
        @change="onModelChange"
      >
        <option v-if="auxiliary" value="">未设置</option>
        <option v-else-if="!model" value="">使用 Harness 默认值</option>
        <option v-if="auxiliary && model && !activeModelCap" :value="model" disabled>
          {{ model }}（不可用）
        </option>
        <option v-for="m in models" :key="m.id" :disabled="auxiliary && !m.available" :value="m.id">
          {{ m.label }}{{ !m.available ? '（不可用）' : '' }}
        </option>
      </select>
    </label>

    <span class="text-xs text-[var(--text-muted)]" aria-hidden="true">·</span>

    <!-- 思考强度选择 -->
    <Tooltip
      :text="activeModelCap && !activeModelCap.supports_effort ? effortDisabledReason : ''"
      :disabled="!(activeModelCap && !activeModelCap.supports_effort)"
      position="top"
    >
      <label class="inline-flex items-center gap-1">
        <Sparkles
          v-if="!compact"
          :size="13"
          :stroke-width="1.75"
          class="text-[var(--text-muted)]"
        />
        <select
          :value="effort ?? ''"
          :disabled="effortDisabled"
          :aria-label="auxiliary ? '选择辅助思考强度' : '选择思考强度'"
          class="h-7 max-w-[138px] rounded-[var(--radius-sm)] border bg-[var(--bg-surface)] px-2 text-xs text-[var(--text-primary)] transition-colors focus:border-[var(--accent-primary)] focus:outline-none disabled:cursor-not-allowed disabled:opacity-55"
          :class="
            effortMismatch
              ? 'border-[var(--status-warning)] text-[var(--status-warning)]'
              : 'border-[var(--border-default)]'
          "
          @change="onEffortChange"
        >
          <template v-if="activeModelCap && !activeModelCap.supports_effort">
            <option value="">模型默认（不可调）</option>
          </template>
          <template v-else-if="activeModelCap">
            <option value="" disabled>请选择思考强度</option>
            <option v-for="opt in activeModelCap.efforts" :key="opt.value" :value="opt.value">
              {{ opt.label }}
            </option>
          </template>
          <template v-else>
            <option value="">{{ auxiliary ? '请先选择模型' : '使用 Harness 默认值' }}</option>
          </template>
        </select>
      </label>
    </Tooltip>

    <span
      v-if="effortMismatch"
      class="inline-flex items-center gap-1 text-[11px] font-medium text-[var(--status-warning)]"
      role="status"
    >
      <AlertCircle :size="12" :stroke-width="1.75" />
      {{ auxiliary ? '请选择思考强度以保存' : '原档位不适用，请重选' }}
    </span>
  </div>
</template>
