<script setup lang="ts">
import ModelPages from './ModelPages.vue';
import { computed, nextTick, ref } from 'vue';
import { Box, Check, ChevronLeft, ChevronRight, Cpu, LockKeyhole, Text } from 'lucide-vue-next';
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui';
import ComposerEffort from './ComposerEffort.vue';
import HarnessIcon from '@/components/modals/HarnessIcon.vue';
import { RESPONSE_VERBOSITY_OPTIONS } from '@/lib/verbosity';
import type { ModelCapability, ResponseVerbosity } from '@/types/api';

const props = defineProps<{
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
}>();
const emit = defineEmits<{
  'update:harnessId': [id: string];
  'update:model': [id: string];
  'update:effort': [value: string | null];
  'update:verbosity': [value: ResponseVerbosity];
}>();

const current = computed(() => props.models.find((m) => m.id === props.model));
const harness = computed(() =>
  props.initialized ? props.harnessLabel(props.harnessId) : 'Harness',
);
const fields = computed(() => ({
  harness: {
    label: 'Harness',
    icon: Box,
    value: harness.value,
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
let initialFocus: Picker | null = null;
const open = ref(false);
const page = ref<Field | null>(null);
const panel = ref<HTMLElement>();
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
  const control =
    panel.value?.querySelector<HTMLElement>(target) ??
    panel.value?.querySelector<HTMLButtonElement>('button:enabled');
  control?.focus({ preventScroll: true });
  control?.scrollIntoView?.({ block: 'nearest' });
}

function openPicker(field: Picker) {
  if (props.disabled) return;
  const to = field === 'effort' || fields.value[field].disabled ? null : field;
  if (open.value) return void navigate(to, field);
  initialFocus = field;
  page.value = to;
  open.value = true;
}

function focusOnOpen(event: Event) {
  if (!initialFocus) return;
  event.preventDefault();
  void navigate(page.value, initialFocus);
  initialFocus = null;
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
        :aria-busy="!initialized"
        :aria-label="initialized ? `提问选项，当前 Harness：${harness}` : '提问选项'"
        class="flex h-8 min-w-0 max-w-[min(9rem,40cqi)] cursor-pointer items-center gap-1.5 rounded-full border border-transparent bg-[var(--bg-subtle)] px-3 text-sm text-[var(--text-muted)] transition-colors hover:bg-[var(--border-default)] hover:text-[var(--text-primary)] focus-visible:border-[var(--accent-primary)] disabled:cursor-default aria-expanded:bg-[var(--border-default)]"
      >
        <HarnessIcon
          v-if="initialized && harnessId"
          :harness="harnessIconKey(harnessId)"
          :size="16"
        />
        <Box v-else :size="16" aria-hidden="true" class="shrink-0 min-[960px]:hidden" />
        <span class="truncate max-[960px]:hidden">{{ harness }}</span>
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
        @open-auto-focus="focusOnOpen"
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
              <component
                :is="fields[page].icon"
                :size="17"
                :stroke-width="1.7"
                aria-hidden="true"
              />
              <span class="sr-only">返回提问选项，</span>{{ fields[page].label }}
            </button>
            <div class="mx-2 my-1 border-t border-[var(--border-default)]" />
            <ModelPages
              v-slot="{ visible }"
              :harness-id="page === 'model' && paged ? harnessId : undefined"
            >
              <button
                v-for="item in choices.filter((o) => visible(o.value))"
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
                <HarnessIcon
                  v-if="page === 'harness'"
                  :harness="harnessIconKey(item.value)"
                  :size="17"
                />
                <span class="min-w-0 flex-1 break-words">{{ item.label }}</span>
                <Check v-if="item.selected" :size="17" aria-hidden="true" />
              </button>
            </ModelPages>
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
                v-if="key === 'harness' && initialized && harnessId"
                :harness="harnessIconKey(harnessId)"
                :size="17"
              />
              <component
                :is="field.icon"
                v-else
                :size="17"
                :stroke-width="1.7"
                aria-hidden="true"
              />
              <span class="sr-only">{{ field.label }}</span>
              <span class="min-w-0 flex-1 truncate text-left" :title="field.value">{{
                field.value
              }}</span>
              <LockKeyhole
                v-if="key === 'harness' && !canChangeHarness"
                :size="14"
                aria-label="当前对话已锁定 Harness"
              />
              <ChevronRight v-else :size="15" class="text-[var(--text-muted)]" aria-hidden="true" />
            </button>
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
      </PopoverContent>
    </PopoverPortal>
  </PopoverRoot>
</template>

<style scoped>
.options {
  max-height: min(22rem, calc(var(--reka-popover-content-available-height, 80dvh) - 1rem));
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
