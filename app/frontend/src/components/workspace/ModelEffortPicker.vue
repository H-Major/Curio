<script setup lang="ts">
import { useModelChoices } from '@/composables/useModelChoices';
import ModelPages from './ModelPages.vue';
import { computed, ref, watch } from 'vue';
import { AlertCircle, Check, ChevronDown, Cpu, Sparkles } from 'lucide-vue-next';
import DropdownMenu from '@/components/ui/DropdownMenu.vue';
import Tooltip from '@/components/ui/Tooltip.vue';
import { sortEfforts } from '@/lib/effortOrder';
import { sourceKey, sourceNames } from '@/lib/opencode';
import { useSettingsStore } from '@/stores';
import type { ModelCapability } from '@/types/api';

const props = withDefaults(
  defineProps<{
    model: string | null;
    effort: string | null;
    harnessId?: string;
    source?: string;
    disabled?: boolean;
    compact?: boolean;
    lightText?: boolean;
    defaultModels?: ModelCapability[];
    auxiliary?: 'title' | 'summary' | 'configuration';
    stacked?: boolean;
    embedded?: boolean;
    formFields?: boolean;
    menuSide?: 'top' | 'bottom';
    modelAlign?: 'left' | 'right';
  }>(),
  {
    harnessId: undefined,
    source: undefined,
    disabled: false,
    compact: false,
    lightText: false,
    auxiliary: undefined,
    stacked: false,
    embedded: false,
    formFields: false,
    menuSide: 'bottom',
    modelAlign: 'left',
  },
);

const emit = defineEmits<{
  'update:model': [model: string];
  'update:effort': [effort: string | null];
}>();

const settingsStore = useSettingsStore();
watch(
  [
    () => props.harnessId,
    () => props.model,
    () => settingsStore.harness(props.harnessId)?.catalog?.revision,
  ],
  () => {
    void settingsStore.resolveModels(props.harnessId, props.model);
  },
  { immediate: true },
);

const triggerStyle = computed(() =>
  props.lightText
    ? 'border-[var(--border-default)] text-[var(--composer-picker-text)]'
    : 'border-[var(--border-default)] text-[var(--text-primary)]',
);

const settingsMode = computed(() => !!(props.auxiliary || props.defaultModels));
const pickerLabels = computed(() => {
  if (props.defaultModels) return ['默认模型', '默认思考强度'];
  if (props.auxiliary === 'configuration') return ['辅助配置模型', '辅助配置模型思考强度'];
  if (props.auxiliary === 'summary') return ['长对话自动总结模型', '长对话自动总结思考强度'];
  if (props.auxiliary === 'title') return ['自动起标题模型', '自动起标题思考强度'];
  return ['选择模型', '选择思考强度'];
});
const settingsTrigger =
  'h-9 w-full min-w-0 rounded-md border bg-[var(--bg-surface)] p-2 text-xs hover:bg-[var(--bg-subtle)]';
const fullWidthTrigger = computed(() =>
  props.formFields
    ? 'h-11 w-full min-w-0 rounded-[var(--radius-md)] border bg-[var(--bg-surface)] px-3 text-sm hover:bg-[var(--bg-subtle)]'
    : settingsMode.value && props.embedded
      ? settingsTrigger
      : '',
);
const modelTrigger = ref<HTMLButtonElement>();
const effortTrigger = ref<HTMLButtonElement>();
defineExpose({
  focus(field: 'model' | 'effort') {
    const trigger = field === 'model' ? modelTrigger.value : effortTrigger.value;
    if (!trigger || trigger.disabled) return false;
    trigger.focus();
    return true;
  },
});

const modelRows = useModelChoices();
const models = computed(() => {
  // The management list includes hidden models and excludes unauthorized connections.
  if (props.defaultModels) return props.defaultModels;
  const all = settingsStore.modelsFor(props.harnessId, props.auxiliary ?? 'ask');
  return props.source === undefined ? all : all.filter((m) => sourceKey(m) === props.source);
});
const hidden = computed(() => !!props.model && !models.value.some((m) => m.id === props.model));

const activeModelCap = computed(() => models.value.find((m) => m.id === props.model) ?? null);
const effortOptions = computed(() => sortEfforts(activeModelCap.value?.efforts ?? []));

const modelMenuDisabled = computed(
  () =>
    props.disabled ||
    (models.value.length === 0 &&
      !settingsStore.harness(props.harnessId)?.catalog?.next_cursor &&
      !(props.auxiliary && props.model)),
);

const effortDisabled = computed(() => {
  if (props.disabled || hidden.value) return true;
  if (!activeModelCap.value) return !!props.auxiliary || props.formFields;
  return (
    (!activeModelCap.value.supports_effort && !props.effort) ||
    (settingsMode.value && !activeModelCap.value.available)
  );
});

const effortMismatch = computed(() => {
  const cap = activeModelCap.value;
  if (!cap || !props.effort) return false;
  if (!cap.supports_effort) return true;
  return !cap.efforts.some((e) => e.value === props.effort);
});

const effortDisabledReason = computed(
  () =>
    activeModelCap.value?.effort_disabled_reason ||
    '这个模型不支持调节思考强度，将按默认强度回答。',
);

function connectionLabel(model: ModelCapability) {
  const provider =
    (props.auxiliary || props.formFields) &&
    settingsStore.registered.get(props.harnessId ?? '')?.features.group_by === 'provider';
  const source = provider && model.source && sourceNames[model.source];
  return [model.connection_label, source].filter(Boolean).join(' · ');
}

const displayModelLabel = computed(() => {
  if (hidden.value) return '请重选模型';
  if (activeModelCap.value) {
    const model = activeModelCap.value;
    const connection = props.auxiliary && !props.source && connectionLabel(model);
    return [model.label, connection].filter(Boolean).join(' · ') + (model.available ? '' : '（不可用）');
  }
  if (props.defaultModels) return '未设置';
  if (props.auxiliary) {
    return props.model ? `${props.model}（不可用）` : '未设置';
  }
  if (settingsStore.accountCapabilities && !props.model) return '请选择模型';
  return props.model || '默认模型';
});

const displayEffortLabel = computed(() => {
  if (hidden.value) return '请先选择模型';
  if (activeModelCap.value && !activeModelCap.value.supports_effort) {
    return effortMismatch.value ? '请重选思考强度' : '默认';
  }
  if (activeModelCap.value) {
    const value = props.effort ?? activeModelCap.value.default_effort;
    const matched = activeModelCap.value.efforts.find((opt) => opt.value === value);
    return matched ? matched.label : props.effort ? '请重选思考强度' : '模型默认';
  }
  if (props.auxiliary || settingsStore.accountCapabilities) return '请先选择模型';
  return props.effort || '默认';
});

function selectModel(nextModel: string, close: () => void) {
  if (!nextModel && !props.auxiliary) return;
  emit('update:model', nextModel);
  close();
}

function selectEffort(nextEffort: string | null, close: () => void) {
  emit('update:effort', nextEffort || null);
  close();
}
</script>

<template>
  <div
    :class="
      stacked
        ? 'flex w-full flex-col divide-y divide-[var(--border-default)]/60 rounded-[var(--radius-md)] border border-[var(--border-default)] bg-[var(--bg-surface)]/90'
        : embedded
          ? 'contents'
          : 'inline-flex flex-wrap items-center gap-1.5'
    "
  >
    <!-- 模型选择（与 WebApp DropdownMenu 统一的纸感菜单） -->
    <DropdownMenu
      :side="menuSide"
      :align="modelAlign"
      :disabled="modelMenuDisabled"
      :wrapper-class="stacked || settingsMode || formFields ? 'block w-full min-w-0' : 'inline-block'"
      :class="stacked ? 'w-full min-w-[200px]' : formFields ? 'w-full max-w-[75vw]' : settingsMode ? 'min-w-0 w-full' : 'w-56'"
      @opening="settingsStore.syncNative(harnessId)"
    >
      <template #trigger="{ open }">
        <span v-if="formFields" class="mb-1.5 block text-xs font-medium text-[var(--text-secondary)]">
          模型
        </span>
        <button
          ref="modelTrigger"
          type="button"
          data-testid="model-picker-trigger"
          :disabled="modelMenuDisabled"
          :aria-label="pickerLabels[0]"
          :aria-expanded="open"
          aria-haspopup="menu"
          class="flex items-center justify-between gap-2 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent-primary)] disabled:cursor-not-allowed disabled:opacity-50"
          :class="[
            fullWidthTrigger ||
              (stacked
                ? 'h-8 w-full rounded-t-[calc(var(--radius-md)-1px)] px-2.5 text-xs font-medium hover:bg-[var(--bg-subtle)]/80'
                : compact
                  ? 'h-7 max-w-[144px] rounded-[var(--radius-md)] border bg-[var(--bg-surface)] px-2 text-xs font-medium hover:bg-[var(--bg-subtle)]'
                  : 'h-7 max-w-[196px] rounded-[var(--radius-md)] border bg-[var(--bg-surface)] px-2.5 text-xs font-medium hover:bg-[var(--bg-subtle)]'),
            !stacked &&
              (activeModelCap && !activeModelCap.available
                ? 'border-[var(--status-danger)] text-[var(--status-danger)]'
                : triggerStyle),
            stacked &&
              (activeModelCap && !activeModelCap.available
                ? 'text-[var(--status-danger)]'
                : 'text-[var(--text-secondary)]'),
          ]"
        >
          <span class="flex min-w-0 items-center gap-1.5">
            <Cpu
              v-if="!compact"
              :size="13"
              :stroke-width="1.75"
              class="shrink-0 text-[var(--text-muted)]"
            />
            <span class="truncate">{{ displayModelLabel }}</span>
          </span>
          <ChevronDown
            :size="13"
            :stroke-width="1.75"
            class="shrink-0 text-[var(--text-muted)] transition-transform duration-150"
            :class="open ? 'rotate-180' : ''"
          />
        </button>
      </template>

      <template #default="{ close }">
        <div class="max-h-56 overflow-y-auto py-0.5">
          <button
            v-if="auxiliary"
            type="button"
            role="menuitem"
            data-testid="model-option-empty"
            class="flex w-full items-center justify-between gap-2 rounded-[var(--radius-sm)] px-2.5 py-1.5 text-left text-xs transition-colors hover:bg-[var(--bg-subtle)]"
            :class="
              !model
                ? 'bg-[var(--accent-primary-soft)] font-medium text-[var(--accent-primary)]'
                : 'text-[var(--text-primary)]'
            "
            @click="selectModel('', close)"
          >
            <span class="truncate">未设置</span>
            <Check v-if="!model" :size="13" :stroke-width="2" class="shrink-0" />
          </button>

          <button
            v-else-if="!model && !settingsStore.accountCapabilities"
            type="button"
            role="menuitem"
            data-testid="model-option-default"
            class="flex w-full items-center justify-between gap-2 rounded-[var(--radius-sm)] bg-[var(--accent-primary-soft)] px-2.5 py-1.5 text-left text-xs font-medium text-[var(--accent-primary)]"
            @click="close()"
          >
            <span class="truncate">默认模型</span>
            <Check :size="13" :stroke-width="2" class="shrink-0" />
          </button>

          <div v-if="models.length === 0" class="px-2.5 py-2 text-xs text-[var(--text-muted)]">
            暂无可用模型
          </div>

          <ModelPages v-slot="{ visible }" :harness-id="harnessId">
            <button
              v-for="m in modelRows(models.filter((row) => visible(row.id)), model)"
              :key="m.id"
              type="button"
              role="menuitem"
              :data-testid="`model-option-${m.id}`"
              :disabled="!m.available"
              class="flex w-full items-center justify-between gap-2 rounded-[var(--radius-sm)] px-2.5 py-1.5 text-left text-xs transition-colors"
              :class="
                !m.available
                  ? 'cursor-not-allowed text-[var(--text-muted)] opacity-55'
                  : model === m.id
                    ? 'bg-[var(--accent-primary-soft)] font-medium text-[var(--accent-primary)]'
                    : 'text-[var(--text-primary)] hover:bg-[var(--bg-subtle)]'
              "
              :aria-expanded="m.expanded"
              @click="m.toggle ? m.toggle() : selectModel(m.id, close)"
            >
              <span class="min-w-0 break-words [overflow-wrap:anywhere]" :title="m.label">
                {{ m.label }}
                <small v-if="connectionLabel(m)" class="block truncate text-[var(--text-muted)]">
                  {{ connectionLabel(m) }}
                </small>
              </span>
              <ChevronDown v-if="m.toggle" :size="13" />
              <Check v-else-if="model === m.id" :size="13" :stroke-width="2" class="shrink-0" />
            </button>
          </ModelPages>
        </div>
      </template>
    </DropdownMenu>

    <span v-if="!stacked && !embedded" class="text-xs text-[var(--text-muted)]" aria-hidden="true"
      >·</span
    >

    <!-- 思考强度选择（与 WebApp DropdownMenu 统一的纸感菜单） -->
    <Tooltip
      v-if="!defaultModels || activeModelCap?.supports_effort || effortMismatch"
      :text="activeModelCap && !activeModelCap.supports_effort ? effortDisabledReason : ''"
      :disabled="!(activeModelCap && !activeModelCap.supports_effort)"
      position="top"
      :class="stacked || settingsMode || formFields ? 'block w-full min-w-0' : 'inline-block'"
    >
      <DropdownMenu
        :side="menuSide"
        :align="settingsMode || formFields ? 'right' : 'left'"
        :disabled="effortDisabled"
        :wrapper-class="stacked || formFields || (settingsMode && embedded) ? 'block w-full' : 'inline-block'"
        :class="stacked ? 'w-full min-w-[180px]' : settingsMode ? 'min-w-0 w-full' : 'w-44'"
      >
        <template #trigger="{ open }">
          <span v-if="formFields" class="mb-1.5 block text-xs font-medium text-[var(--text-secondary)]">
            思考强度
          </span>
          <button
            ref="effortTrigger"
            type="button"
            data-testid="effort-picker-trigger"
            :disabled="effortDisabled"
            :aria-label="pickerLabels[1]"
            :aria-expanded="open"
            aria-haspopup="menu"
            class="flex items-center justify-between gap-2 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent-primary)] disabled:cursor-not-allowed disabled:opacity-55"
            :class="[
              fullWidthTrigger ||
                (stacked
                  ? 'h-8 w-full rounded-b-[calc(var(--radius-md)-1px)] px-2.5 text-xs hover:bg-[var(--bg-subtle)]/80'
                  : compact
                    ? 'h-7 max-w-[106px] rounded-[var(--radius-md)] border bg-[var(--bg-surface)] px-2 text-xs hover:bg-[var(--bg-subtle)]'
                    : 'h-7 max-w-[152px] rounded-[var(--radius-md)] border bg-[var(--bg-surface)] px-2.5 text-xs hover:bg-[var(--bg-subtle)]'),
              !stacked &&
                (effortMismatch && !formFields
                  ? 'border-[var(--status-warning)] font-medium text-[var(--status-warning)]'
                  : triggerStyle),
              stacked &&
                (effortMismatch
                  ? 'font-medium text-[var(--status-warning)]'
                  : 'text-[var(--text-secondary)]'),
            ]"
          >
            <span class="flex min-w-0 items-center gap-1.5">
              <Sparkles
                v-if="!compact"
                :size="13"
                :stroke-width="1.75"
                class="shrink-0 text-[var(--text-muted)]"
              />
              <span class="truncate">{{ displayEffortLabel }}</span>
            </span>
            <ChevronDown
              :size="13"
              :stroke-width="1.75"
              class="shrink-0 text-[var(--text-muted)] transition-transform duration-150"
              :class="open ? 'rotate-180' : ''"
            />
          </button>
        </template>

        <template #default="{ close }">
          <div class="max-h-56 overflow-y-auto py-0.5">
            <button
              v-if="effortMismatch && !activeModelCap?.supports_effort"
              type="button"
              role="menuitem"
              class="w-full px-2.5 py-1.5 text-left text-xs hover:bg-[var(--bg-subtle)]"
              @click="selectEffort(null, close)"
            >
              使用模型默认
            </button>
            <template v-else-if="activeModelCap && activeModelCap.supports_effort">
              <button
                v-if="!activeModelCap.efforts.some((o) => o.value === 'default')"
                type="button"
                role="menuitem"
                class="w-full px-2.5 py-1.5 text-left text-xs hover:bg-[var(--bg-subtle)]"
                @click="selectEffort(null, close)"
              >
                模型默认
              </button>
              <button
                v-for="opt in effortOptions"
                :key="opt.value"
                type="button"
                role="menuitem"
                :data-testid="`effort-option-${opt.value}`"
                class="flex w-full items-center justify-between gap-2 rounded-[var(--radius-sm)] px-2.5 py-1.5 text-left text-xs transition-colors"
                :class="
                  effort === opt.value
                    ? 'bg-[var(--accent-primary-soft)] font-medium text-[var(--accent-primary)]'
                    : 'text-[var(--text-primary)] hover:bg-[var(--bg-subtle)]'
                "
                @click="selectEffort(opt.value, close)"
              >
                <span class="truncate">{{ opt.label }}</span>
                <Check v-if="effort === opt.value" :size="13" :stroke-width="2" class="shrink-0" />
              </button>
            </template>
            <div v-else class="px-2.5 py-2 text-xs text-[var(--text-muted)]">
              {{ displayEffortLabel }}
            </div>
          </div>
        </template>
      </DropdownMenu>
    </Tooltip>

    <span
      v-if="effortMismatch && !formFields"
      :class="
        stacked
          ? 'inline-flex items-center gap-1 px-2.5 py-1.5 text-[11px] font-medium text-[var(--status-warning)]'
          : 'inline-flex items-center gap-1 text-[11px] font-medium text-[var(--status-warning)]'
      "
      class="order-last col-span-full"
      role="status"
    >
      <AlertCircle :size="12" :stroke-width="1.75" />
      {{ auxiliary ? '请选择思考强度后保存' : '原思考强度不适用，请重选' }}
    </span>
  </div>
</template>
