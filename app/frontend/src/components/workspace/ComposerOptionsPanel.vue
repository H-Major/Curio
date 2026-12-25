<script lang="ts">
import type { ModelCapability, ResponseVerbosity } from '@/types/api';

export interface OptionPanelProps {
  mobile?: boolean;
  inline?: boolean;
  initialized: boolean;
  paged?: boolean;
  harnessIds: string[];
  harnessLabel: (id: string) => string;
  harnessIconKey: (id: string) => string;
  models: ModelCapability[];
  harnessId: string;
  canChangeHarness: boolean;
  model: string | null;
  effort: string | null;
  verbosity: ResponseVerbosity;
  disabled: boolean;
  saving: boolean;
}
export interface OptionPanelEvents {
  'update:harnessId': [id: string];
  'update:model': [id: string];
  'update:effort': [value: string | null];
  'update:verbosity': [value: ResponseVerbosity];
}
</script>

<script setup lang="ts">
import ModelPages from './ModelPages.vue';
import { computed, inject, nextTick, ref } from 'vue';
import { Box, Check, ChevronLeft, ChevronRight, Cpu, LockKeyhole, Text } from 'lucide-vue-next';
import ComposerEffort from './ComposerEffort.vue';
import { composerToolsSideKey } from './ComposerTools.vue';
import HarnessIcon from '@/components/modals/HarnessIcon.vue';
import { RESPONSE_VERBOSITY_OPTIONS } from '@/lib/verbosity';
const props = defineProps<OptionPanelProps>();
const emit = defineEmits<OptionPanelEvents>();
const sideSlot = inject(composerToolsSideKey, ref<HTMLElement>());

const current = computed(() => props.models.find((m) => m.id === props.model));

const fields = computed(() => ({
  harness: {
    label: 'Harness',
    icon: Box,
    value: props.initialized ? props.harnessLabel(props.harnessId) : 'Harness',
    disabled: !props.canChangeHarness || props.saving || !props.harnessIds.length,
  },
  model: {
    label: '模型',
    icon: Cpu,
    value: current.value?.label ?? (props.model ? '请重选模型' : '请选择模型'),
    disabled: props.saving || (!props.paged && !props.models.length),
  },
}));

type Field = keyof typeof fields.value;
type Picker = Field | 'effort';
const page = ref<Field | null>(null);
const panel = ref<HTMLElement>();
const list = ref<HTMLElement>();
const choices = computed(() => {
  switch (page.value) {
    case 'harness':
      return props.harnessIds.map((id) => ({
        value: id,
        label: props.harnessLabel(id),
        selected: id === props.harnessId,
        disabled: false,
        choose: () => emit('update:harnessId', id),
      }));
    case 'model':
      return props.models.map((m) => ({
        value: m.id,
        label: m.label,
        selected: m.id === props.model,
        disabled: !m.available,
        choose: () => emit('update:model', m.id),
      }));
    default:
      return [];
  }
});

async function navigate(to: Field | null, previous: Picker | null = page.value) {
  page.value = to;
  await nextTick();
  const target = to ? '[aria-pressed="true"]:enabled' : `[data-field="${previous}"]:enabled`;
  const root = to ? list.value : panel.value;
  const control =
    root?.querySelector<HTMLElement>(target) ??
    root?.querySelector<HTMLButtonElement>('input:enabled, button:enabled');
  control?.focus({ preventScroll: true });
  control?.scrollIntoView?.({ block: 'nearest' });
}

function escape(event: Event) {
  if (!page.value) return;
  event.preventDefault();
  void navigate(null);
}
function openPicker(field: Picker) {
  const to = field === 'effort' || fields.value[field].disabled ? null : field;
  void navigate(to, field);
}
defineExpose({ openPicker, escape });
</script>

<template>
  <div
    v-if="!mobile || !page"
    data-testid="composer-options-main"
    :class="
      inline
        ? 'mt-1 border-t border-[var(--border-default)] pt-1'
        : 'w-64 max-w-full shrink-0 overflow-hidden rounded-2xl border border-[var(--border-default)] bg-[var(--bg-surface)] p-1.5 shadow-[var(--shadow-popover)]'
    "
  >
    <div ref="panel" class="options" :class="!inline && 'overflow-y-auto overscroll-contain'">
      <button
        v-for="(field, key) in fields"
        :key="key"
        type="button"
        :data-field="key"
        :data-testid="`${key}-picker-trigger`"
        :disabled="disabled || field.disabled"
        :aria-expanded="mobile ? undefined : page === key"
        @keydown.right="!mobile && navigate(key)"
        @click="navigate(page === key ? null : key)"
      >
        <HarnessIcon
          v-if="key === 'harness' && initialized && harnessId"
          :harness="harnessIconKey(harnessId)"
          :size="17"
        />
        <component :is="field.icon" v-else :size="17" :stroke-width="1.7" aria-hidden="true" />
        <span class="sr-only">{{ field.label }}</span>
        <span class="min-w-0 flex-1 truncate text-left" :title="field.value">{{ field.value }}</span>
        <LockKeyhole
          v-if="key === 'harness' && !canChangeHarness"
          :size="14"
          aria-label="当前对话已锁定 Harness"
        />
        <ChevronRight v-else :size="15" class="text-[var(--text-muted)]" aria-hidden="true" />
      </button>
      <template v-if="!inline || current?.supports_effort">
        <div class="mx-2 my-1 border-t border-[var(--border-default)]" />
        <div class="px-2.5 pb-1">
          <ComposerEffort
            :key="current?.id"
            :model="current"
            :effort="effort"
            :disabled="disabled"
            :saving="saving"
            @select="emit('update:effort', $event)"
          />
          <div
            v-if="!inline"
            role="group"
            aria-label="回答篇幅"
            class="flex h-[2.625rem] items-center gap-2.5"
          >
            <Text :size="17" :stroke-width="1.7" aria-hidden="true" />
            <div class="segments grid min-w-0 flex-1 grid-cols-3 rounded-full p-0.5">
              <button
                v-for="option in RESPONSE_VERBOSITY_OPTIONS"
                :key="option.value"
                type="button"
                class="h-8 truncate rounded-full text-[13px] transition-colors"
                :data-testid="`verbosity-option-${option.value}`"
                :title="option.description"
                :aria-pressed="verbosity === option.value"
                :disabled="disabled"
                @click="emit('update:verbosity', option.value)"
              >
                {{ option.label }}
              </button>
            </div>
          </div>
        </div>
      </template>
    </div>
  </div>
  <Teleport :to="sideSlot" :disabled="!inline || !sideSlot">
    <div
      v-if="page"
      data-testid="composer-options-subpanel"
      class="w-64 max-w-full shrink-0 overflow-hidden rounded-2xl border border-[var(--border-default)] bg-[var(--bg-surface)] p-1.5 shadow-[var(--shadow-popover)]"
    >
      <div
        ref="list"
        role="group"
        :aria-label="fields[page].label"
        class="options back-list overflow-y-auto overscroll-contain"
      >
        <button
          v-if="mobile"
          type="button"
          class="back sticky top-0 z-10 bg-[var(--bg-surface)] font-medium"
          @click="navigate(null)"
        >
          <ChevronLeft :size="17" aria-hidden="true" />
          <component :is="fields[page].icon" :size="17" :stroke-width="1.7" aria-hidden="true" />
          <span class="sr-only">返回提问选项，</span>{{ fields[page].label }}
        </button>
        <div
          v-else
          data-testid="options-subpanel-header"
          class="sticky top-0 z-10 flex min-h-[2.625rem] items-center gap-2.5 bg-[var(--bg-surface)] px-2.5 py-2 font-medium text-[var(--text-primary)]"
        >
          <component :is="fields[page].icon" :size="17" :stroke-width="1.7" aria-hidden="true" />
          <span>{{ fields[page].label }}</span>
        </div>
        <div class="mx-2 my-1 border-t border-[var(--border-default)]" />
        <ModelPages
          :key="page"
          v-slot="{ visible }"
          :harness-id="page === 'model' && paged ? harnessId : undefined"
        >
          <button
            v-for="item in choices.filter((o) => visible(o.value))"
            :key="item.value"
            type="button"
            :data-testid="`${page}-option-${item.value}`"
            :aria-pressed="item.selected"
            @keydown.left="!mobile && escape($event)"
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
        </ModelPages>
      </div>
    </div>
  </Teleport>
</template>
<style scoped>
.options {
  max-height: min(22rem, calc(var(--reka-popover-content-available-height, 80dvh) - 1rem));
}
.back-list {
  scroll-padding-top: 3rem;
}
.options > button {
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
.options > button[aria-expanded='true'],
.options > button:enabled:hover,
.options > button:focus-visible {
  background: var(--bg-subtle);
}
.options button:disabled {
  color: var(--text-muted);
}
.options svg {
  flex-shrink: 0;
}
.segments {
  background: color-mix(in srgb, var(--text-primary) 7%, var(--bg-surface));
}
.segments button {
  color: var(--text-secondary);
}
.segments button:enabled:hover {
  color: var(--text-primary);
}
.segments button[aria-pressed='true'] {
  background: var(--bg-surface);
  color: var(--text-primary);
  font-weight: 500;
  box-shadow: 0 1px 4px rgb(0 0 0 / 15%);
}
</style>
