<script setup lang="ts">
import { computed, nextTick, ref } from 'vue';
import {
  Box,
  Brain,
  Check,
  ChevronLeft,
  ChevronRight,
  Cpu,
  LockKeyhole,
  Text,
} from 'lucide-vue-next';
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui';
import HarnessIcon from '@/components/modals/HarnessIcon.vue';
import { harnessIconKey, harnessLabel } from '@/lib/harnessLabel';
import { RESPONSE_VERBOSITY_OPTIONS, useSettingsStore } from '@/stores/settings';
import type { ResponseVerbosity } from '@/types/api';

const props = defineProps<{
  harnessId: string;
  canChangeHarness: boolean;
  model: string | null;
  effort: string | null;
  verbosity: ResponseVerbosity;
  disabled: boolean;
  saving: boolean;
}>();
const emit = defineEmits<{
  'update:harnessId': [id: string];
  'update:model': [id: string];
  'update:effort': [value: string];
  'update:verbosity': [value: ResponseVerbosity];
}>();

const settings = useSettingsStore();
const models = computed(() => settings.modelsFor(props.harnessId));
const current = computed(() => models.value.find((m) => m.id === props.model));
const harness = computed(() =>
  settings.isInitialized ? harnessLabel(props.harnessId) : 'Harness',
);
const fields = computed(() => ({
  harness: {
    label: 'Harness',
    icon: Box,
    value: harness.value,
    disabled: !props.canChangeHarness || props.saving || !settings.availableHarnessIds.length,
  },
  model: {
    label: '模型',
    icon: Cpu,
    value: current.value?.label ?? (props.model ? '请重选模型' : '请选择模型'),
    disabled: props.saving || !models.value.length,
  },
  effort: {
    label: '思考强度',
    icon: Brain,
    value: !current.value
      ? '请先选择模型'
      : !current.value.supports_effort
        ? '默认'
        : (current.value.efforts.find((e) => e.value === props.effort)?.label ?? '请选择'),
    disabled: props.saving || !current.value?.supports_effort,
  },
  verbosity: {
    label: '回答篇幅',
    icon: Text,
    value: RESPONSE_VERBOSITY_OPTIONS.find((v) => v.value === props.verbosity)?.label,
    disabled: false,
  },
}));

type Field = keyof typeof fields.value;
const open = ref(false);
const page = ref<Field | null>(null);
const panel = ref<HTMLElement>();
const choices = computed(() => {
  switch (page.value) {
    case 'harness':
      return settings.availableHarnessIds.map((id) => ({
        value: id,
        label: harnessLabel(id),
        selected: id === props.harnessId,
        disabled: false,
        choose: () => emit('update:harnessId', id),
      }));
    case 'model':
      return models.value.map((m) => ({
        value: m.id,
        label: m.label,
        selected: m.id === props.model,
        disabled: !m.available,
        choose: () => emit('update:model', m.id),
      }));
    case 'effort':
      return (current.value?.efforts ?? []).map(({ value, label }) => ({
        value,
        label,
        selected: value === props.effort,
        disabled: false,
        choose: () => emit('update:effort', value),
      }));
    case 'verbosity':
      return RESPONSE_VERBOSITY_OPTIONS.map(({ value, label }) => ({
        value,
        label,
        selected: value === props.verbosity,
        disabled: false,
        choose: () => emit('update:verbosity', value),
      }));
    default:
      return [];
  }
});

async function navigate(to: Field | null) {
  const previous = page.value;
  page.value = to;
  await nextTick();
  const target = to ? '[aria-pressed="true"]:enabled' : `[data-field="${previous}"]:enabled`;
  const button =
    panel.value?.querySelector<HTMLButtonElement>(target) ??
    panel.value?.querySelector<HTMLButtonElement>('button:enabled');
  button?.focus({ preventScroll: true });
  button?.scrollIntoView({ block: 'nearest' });
}

function openPicker(field: Field) {
  if (props.disabled) return;
  open.value = true;
  void navigate(fields.value[field].disabled ? null : field);
}

defineExpose({ openPicker });
</script>

<template>
  <PopoverRoot v-model:open="open" @update:open="page = null">
    <PopoverTrigger as-child>
      <button
        type="button"
        data-testid="composer-harness"
        :disabled="disabled"
        :aria-busy="!settings.isInitialized"
        :aria-label="settings.isInitialized ? `提问选项，当前 Harness：${harness}` : '提问选项'"
        class="flex h-8 min-w-0 max-w-[min(9rem,40cqi)] cursor-pointer items-center gap-1.5 rounded-full border border-transparent bg-[var(--bg-subtle)] px-3 text-sm text-[var(--text-muted)] transition-colors hover:bg-[var(--border-default)] hover:text-[var(--text-primary)] focus-visible:border-[var(--accent-primary)] disabled:cursor-default aria-expanded:bg-[var(--border-default)]"
      >
        <HarnessIcon v-if="settings.isInitialized && harnessId" :harness="harnessIconKey(harnessId)" :size="16" />
        <span class="truncate">{{ harness }}</span>
      </button>
    </PopoverTrigger>
    <PopoverPortal>
      <PopoverContent
        side="top"
        align="end"
        :side-offset="8"
        :collision-padding="12"
        hide-when-detached
        aria-label="提问选项"
        data-testid="composer-options"
        class="z-50 w-[16rem] max-w-[calc(100vw-1.5rem)] overflow-hidden rounded-2xl border border-[var(--border-default)] bg-[var(--bg-surface)] p-1.5 text-sm text-[var(--text-primary)] shadow-[var(--shadow-popover)]"
        @escape-key-down="
          (event) => {
            if (page) {
              event.preventDefault();
              navigate(null);
            }
          }
        "
      >
        <div ref="panel" class="options overflow-y-auto overscroll-contain">
          <template v-if="page">
            <button
              type="button"
              class="back sticky top-0 bg-[var(--bg-surface)] font-medium"
              @click="navigate(null)"
            >
              <ChevronLeft :size="17" aria-hidden="true" />
              <component :is="fields[page].icon" :size="17" :stroke-width="1.7" aria-hidden="true" />
              <span class="sr-only">返回提问选项，</span>{{ fields[page].label }}
            </button>
            <div class="mx-2 my-1 border-t border-[var(--border-default)]" />
            <button
              v-for="item in choices"
              :key="item.value"
              type="button"
              :data-testid="`${page}-option-${item.value}`"
              :aria-pressed="item.selected"
              :disabled="disabled || fields[page].disabled || item.disabled"
              @click="
                item.choose();
                navigate(null);
              "
            >
              <HarnessIcon v-if="page === 'harness'" :harness="harnessIconKey(item.value)" :size="17" />
              <span class="min-w-0 flex-1 break-words">{{ item.label }}</span>
              <Check v-if="item.selected" :size="17" aria-hidden="true" />
            </button>
          </template>
          <template v-else>
            <button
              v-for="(field, key) in fields"
              :key="key"
              type="button"
              :data-field="key"
              :data-testid="`${key}-picker-trigger`"
              :disabled="disabled || field.disabled"
              @click="navigate(key)"
            >
              <HarnessIcon
                v-if="key === 'harness' && settings.isInitialized && harnessId"
                :harness="harnessIconKey(harnessId)"
                :size="17"
              />
              <component v-else :is="field.icon" :size="17" :stroke-width="1.7" aria-hidden="true" />
              <span class="sr-only">{{ field.label }}</span>
              <span
                class="min-w-0 flex-1 truncate text-left"
                :title="field.value"
                >{{ field.value }}</span
              >
              <LockKeyhole
                v-if="key === 'harness' && !canChangeHarness"
                :size="14"
                aria-label="当前对话已锁定 Harness"
              />
              <ChevronRight v-else :size="15" class="text-[var(--text-muted)]" aria-hidden="true" />
            </button>
          </template>
        </div>
      </PopoverContent>
    </PopoverPortal>
  </PopoverRoot>
</template>

<style scoped>
.options {
  max-height: min(22rem, calc(var(--reka-popover-content-available-height, 80dvh) - 1rem));
  scroll-padding-top: 3rem;
}
.options button {
  display: flex;
  align-items: center;
  width: 100%;
  min-height: 2.625rem;
  gap: 0.625rem;
  padding: 0.5rem 0.625rem;
  border-radius: 0.625rem;
  text-align: left;
}
.options button:enabled {
  cursor: pointer;
}
.options button:enabled:hover,
.options button:focus-visible {
  background: var(--bg-subtle);
}
.options button:disabled {
  color: var(--text-muted);
}
.options svg {
  flex-shrink: 0;
}
</style>
