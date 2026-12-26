<script lang="ts">
import type { ModelCapability, ResponseVerbosity } from '@/types/api';

export interface OptionPanelProps {
  mobile?: boolean;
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
import { useModelChoices } from '@/composables/useModelChoices';
import ModelPages from './ModelPages.vue';
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { Box, Check, ChevronLeft, ChevronRight, Cpu, LockKeyhole, Text } from 'lucide-vue-next';
import ComposerEffort from './ComposerEffort.vue';
import HarnessIcon from '@/components/modals/HarnessIcon.vue';
import { sourceNames } from '@/lib/opencode';
import { RESPONSE_VERBOSITY_OPTIONS } from '@/lib/verbosity';
const props = defineProps<OptionPanelProps>();
const emit = defineEmits<OptionPanelEvents>();

const current = computed(() => props.models.find((m) => m.id === props.model));

// Some catalogs already include the connection in the label. Keep model qualifiers intact.
function modelName(model: ModelCapability) {
  const alias = model.connection_label;
  const source = model.source && sourceNames[model.source];
  const status = model.label.endsWith('（未确认）') ? '（未确认）' : '';
  const name = model.label.slice(0, model.label.length - status.length);
  const suffixes = [
    ...(alias ? [`（${alias}）`, `(${alias})`, ` · ${alias}`] : []),
    ...(alias && source ? [`（${alias} · ${source}）`] : []),
    ...(source ? [`（${source}）`] : []),
  ];
  const suffix = suffixes.find((s) => name.endsWith(s));
  if (!suffix) return model.label;
  return (name.slice(0, -suffix.length).trimEnd() || name) + status;
}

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
    value: current.value ? modelName(current.value) : props.model ? '请重选模型' : '请选择模型',
    disabled: props.saving || (!props.paged && !props.models.length),
  },
}));

type Field = keyof typeof fields.value;
type Picker = Field | 'effort';
const page = ref<Field | null>(null);
const pinned = ref(false);
const mainCard = ref<HTMLElement>();
const panel = ref<HTMLElement>();
const list = ref<HTMLElement>();
const SUBPANEL_GAP = 8;
const SUBPANEL_WIDTH = 256;
const EDGE_PADDING = 12;
const subpanelSide = ref<'right' | 'left'>('right');
const subpanelMaxWidth = ref<number | null>(null);
const subpanelOrigin = ref('left bottom');
let closeTimer: ReturnType<typeof setTimeout> | undefined;

function clearCloseTimer() {
  if (closeTimer === undefined) return;
  clearTimeout(closeTimer);
  closeTimer = undefined;
}

function isHoverDisabled() {
  return props.mobile || !!window.matchMedia?.('(hover: none)').matches;
}

function updateSubpanelPlacement(targetField: Field | null = page.value) {
  if (props.mobile) {
    subpanelSide.value = 'right';
    subpanelMaxWidth.value = null;
    return;
  }
  const host =
    mainCard.value?.closest<HTMLElement>('[data-testid="composer-options"]') ?? mainCard.value;
  const rect = host?.getBoundingClientRect();
  if (!rect || rect.width === 0) {
    subpanelSide.value = 'right';
    subpanelMaxWidth.value = null;
    subpanelOrigin.value = 'left bottom';
    return;
  }
  const spaceRight = window.innerWidth - rect.right - EDGE_PADDING - SUBPANEL_GAP;
  const spaceLeft = rect.left - EDGE_PADDING - SUBPANEL_GAP;
  if (spaceRight >= SUBPANEL_WIDTH) {
    subpanelSide.value = 'right';
    subpanelMaxWidth.value = null;
  } else if (spaceRight >= 180) {
    // 优先保持在右侧出现，略窄时收窄列表宽度避免溢出或跳到左侧。
    subpanelSide.value = 'right';
    subpanelMaxWidth.value = Math.floor(spaceRight);
  } else if (spaceLeft > spaceRight) {
    subpanelSide.value = 'left';
    subpanelMaxWidth.value = spaceLeft >= SUBPANEL_WIDTH ? null : Math.max(160, Math.floor(spaceLeft));
  } else {
    subpanelSide.value = 'right';
    subpanelMaxWidth.value = Math.max(160, Math.floor(spaceRight));
  }
  const edgeX = subpanelSide.value === 'left' ? 'right' : 'left';
  const trigger = targetField
    ? panel.value?.querySelector<HTMLElement>(`[data-field="${targetField}"]`)
    : null;
  const triggerRect = trigger?.getBoundingClientRect();
  if (rect.height > 0 && triggerRect && triggerRect.height > 0) {
    const centerY = triggerRect.top + triggerRect.height / 2;
    if (host?.getAttribute('data-side') === 'bottom') {
      subpanelOrigin.value = `${edgeX} ${Math.round(centerY - rect.top)}px`;
    } else {
      subpanelOrigin.value = `${edgeX} calc(100% - ${Math.round(rect.bottom - centerY)}px)`;
    }
  } else {
    subpanelOrigin.value = `${edgeX} bottom`;
  }
}

function handleResize() {
  if (page.value && !props.mobile) updateSubpanelPlacement(page.value);
}

onMounted(() => window.addEventListener('resize', handleResize));
onBeforeUnmount(() => {
  clearCloseTimer();
  window.removeEventListener('resize', handleResize);
});

watch(
  () => props.mobile,
  () => {
    clearCloseTimer();
    updateSubpanelPlacement();
  },
);

const subpanelStyle = computed(() => {
  if (props.mobile) return undefined;
  const style: Record<string, string> = { transformOrigin: subpanelOrigin.value };
  if (subpanelMaxWidth.value !== null) {
    style.width = `${subpanelMaxWidth.value}px`;
    style.maxWidth = `${subpanelMaxWidth.value}px`;
  }
  return style;
});

interface Choice {
  value: string;
  label: string;
  selected: boolean;
  disabled: boolean;
  expanded?: boolean;
  choose: () => void;
}

const modelRows = useModelChoices();
const choiceGroups = computed(() => {
  if (page.value === 'harness') {
    const items: Choice[] = props.harnessIds.map((id) => ({
      value: id,
      label: props.harnessLabel(id),
      selected: id === props.harnessId,
      disabled: false,
      choose: () => emit('update:harnessId', id),
    }));
    return [{ key: 'harness', label: '', items }];
  }
  if (page.value !== 'model') return [];

  const groups = new Map<string, { key: string; label: string; items: Choice[] }>();
  const labels = new Set<string>();
  for (const m of modelRows(props.models, props.model)) {
    const connection = m.sourceGroup ?? m;
    const key = connection.connection_id || connection.connection_label || '';
    let group = groups.get(key);
    if (!group) {
      const label = connection.connection_label || props.harnessLabel(props.harnessId);
      const title = labels.has(label) ? label + ' · ' + key.slice(-6) : label;
      labels.add(label);
      group = { key, label: title, items: [] };
      groups.set(key, group);
    }
    group.items.push({
      expanded: m.expanded,
      value: m.id,
      label: modelName(m),
      selected: m.id === props.model,
      disabled: !m.available,
      choose: m.toggle ?? (() => emit('update:model', m.id)),
    });
  }
  return [...groups.values()];
});

async function navigate(to: Field | null, previous: Picker | null = page.value, focus = true) {
  clearCloseTimer();
  if (to === null) pinned.value = false;
  else updateSubpanelPlacement(to);
  page.value = to;
  if (!focus) return;
  await nextTick();
  const target = to ? '[aria-pressed="true"]:enabled' : `[data-field="${previous}"]:enabled`;
  const root = to ? list.value : panel.value;
  const control =
    root?.querySelector<HTMLElement>(target) ??
    root?.querySelector<HTMLButtonElement>('input:enabled, button:enabled');
  control?.focus({ preventScroll: true });
  control?.scrollIntoView?.({ block: 'nearest' });
}

function hoverField(event: MouseEvent, key: Field) {
  if (isHoverDisabled() || event.buttons || props.disabled || fields.value[key].disabled) return;
  clearCloseTimer();
  pinned.value = false;
  if (page.value !== key) void navigate(key, key, false);
}

function scheduleSubpanelClose() {
  if (isHoverDisabled() || pinned.value || !page.value) return;
  clearCloseTimer();
  closeTimer = setTimeout(() => {
    if (!pinned.value) page.value = null;
  }, 150);
}

function clickField(event: MouseEvent, key: Field) {
  clearCloseTimer();
  if (props.mobile) {
    void navigate(page.value === key ? null : key);
    return;
  }
  if (page.value === key && pinned.value) {
    void navigate(null);
    return;
  }
  const wasOpen = page.value === key;
  pinned.value = true;
  void navigate(key, key, !wasOpen || event.detail === 0);
}

function openPinned(key: Field) {
  clearCloseTimer();
  pinned.value = true;
  void navigate(key, key, true);
}

function escape(event: Event) {
  if (!page.value) return;
  event.preventDefault();
  void navigate(null);
}
function openPicker(field: Picker) {
  clearCloseTimer();
  const to = field === 'effort' || fields.value[field].disabled ? null : field;
  pinned.value = to !== null;
  void navigate(to, field);
}
defineExpose({ openPicker, escape });
</script>

<template>
  <div
    v-if="!mobile || !page"
    ref="mainCard"
    data-testid="composer-options-main"
    class="w-full overflow-hidden rounded-2xl border border-[var(--border-default)] bg-[var(--bg-surface)] p-1.5 shadow-[var(--shadow-popover)]"
  >
    <div ref="panel" class="options overflow-y-auto overscroll-contain">
      <button
        v-for="(field, key) in fields"
        :key="key"
        type="button"
        :data-field="key"
        :data-testid="`${key}-picker-trigger`"
        :disabled="disabled || field.disabled"
        :aria-expanded="mobile ? undefined : page === key"
        @mouseenter="hoverField($event, key)"
        @mouseleave="scheduleSubpanelClose"
        @keydown.right="!mobile && openPinned(key)"
        @click="clickField($event, key)"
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
    </div>
  </div>
  <Transition :name="mobile ? '' : 'subpanel-pop'" :css="!mobile">
    <div
      v-if="page"
      data-testid="composer-options-subpanel"
      :data-side="mobile ? undefined : subpanelSide"
      :style="subpanelStyle"
      class="shrink-0 rounded-2xl border border-[var(--border-default)] bg-[var(--bg-surface)] p-1.5 shadow-[var(--shadow-popover)]"
      :class="
        mobile
          ? 'w-full overflow-hidden'
          : [
              'subpanel-floating absolute bottom-0 z-10 w-64 group-data-[side=bottom]/popover:bottom-auto group-data-[side=bottom]/popover:top-0',
              subpanelSide === 'left' ? 'right-[calc(100%+0.5rem)]' : 'left-[calc(100%+0.5rem)]',
            ]
      "
      @mouseenter="clearCloseTimer"
      @mouseleave="scheduleSubpanelClose"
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
          class="sticky top-0 z-10 flex min-h-[2.625rem] items-center gap-2.5 rounded-t-[0.625rem] bg-[var(--bg-surface)] px-2.5 py-2 font-medium text-[var(--text-primary)]"
        >
          <component :is="fields[page].icon" :size="17" :stroke-width="1.7" aria-hidden="true" />
          <span>{{ fields[page].label }}</span>
        </div>
        <div class="mx-2 my-1 border-t border-[var(--border-default)]" />
        <ModelPages
          :key="page"
          :harness-id="page === 'model' && paged ? harnessId : undefined"
          :searchable="false"
        >
          <div
            v-for="group in choiceGroups"
            :key="group.key"
            class="choice-group"
            :role="choiceGroups.length > 1 ? 'group' : undefined"
            :aria-label="choiceGroups.length > 1 ? group.label : undefined"
          >
            <div
              v-if="choiceGroups.length > 1"
              class="sticky top-[2.625rem] truncate bg-[var(--bg-surface)] px-2.5 py-1.5 text-xs font-medium text-[var(--text-muted)]"
              :title="group.label"
            >
              {{ group.label }}
            </div>
            <button
              v-for="item in group.items"
              :key="item.value"
              type="button"
              :data-testid="`${page}-option-${item.value}`"
              :aria-expanded="item.expanded"
              :aria-pressed="item.expanded === undefined ? item.selected : undefined"
              :disabled="disabled || fields[page].disabled || item.disabled"
              @keydown.left="!mobile && escape($event)"
              @click="
                item.choose();
                if (item.expanded === undefined) navigate(null);
              "
            >
              <HarnessIcon v-if="page === 'harness'" :harness="harnessIconKey(item.value)" :size="17" />
              <span class="min-w-0 flex-1 break-words">{{ item.label }}</span>
              <ChevronRight
                v-if="item.expanded !== undefined"
                class="transition-transform duration-150 ease-[var(--ease-standard)]"
                :class="{ 'rotate-90': item.expanded }"
                :size="16"
                :stroke-width="1.75"
              />
              <Check v-else-if="item.selected" :size="17" aria-hidden="true" />
            </button>
          </div>
        </ModelPages>
      </div>
    </div>
  </Transition>
</template>
<style scoped>
.options {
  max-height: min(22rem, calc(var(--reka-popover-content-available-height, 80dvh) - 1rem));
}
.subpanel-floating::before {
  content: '';
  position: absolute;
  top: 0;
  bottom: 0;
  width: 0.5rem;
}
.subpanel-floating[data-side='right']::before {
  left: -0.5rem;
}
.subpanel-floating[data-side='left']::before {
  right: -0.5rem;
}
@media (prefers-reduced-motion: no-preference) {
  .subpanel-pop-enter-active {
    transition:
      transform 180ms var(--ease-standard),
      opacity 180ms var(--ease-standard);
  }
  .subpanel-pop-leave-active {
    transition:
      transform 150ms var(--ease-standard),
      opacity 150ms var(--ease-standard);
    pointer-events: none;
  }
  .subpanel-pop-enter-from,
  .subpanel-pop-leave-to {
    opacity: 0;
    transform: scale(0.9);
  }
}
.choice-group + .choice-group {
  margin-top: 0.25rem;
  border-top: 1px solid var(--border-default);
  padding-top: 0.25rem;
}
.back-list {
  scroll-padding-top: 3rem;
}
.choice-group[role='group'] > button {
  padding-left: 1rem;
  scroll-margin-top: 1.75rem;
}
:is(.options, .choice-group) > button {
  display: flex;
  align-items: center;
  width: 100%;
  min-height: 2.625rem;
  gap: 0.625rem;
  padding: 0.5rem 0.625rem;
  border-radius: var(--radius-md);
  text-align: left;
  transition: background-color var(--duration-fast) var(--ease-standard);
}
.options button:enabled {
  cursor: pointer;
}
:is(.options, .choice-group) > button[aria-expanded='true'],
:is(.options, .choice-group) > button:enabled:hover,
:is(.options, .choice-group) > button:focus-visible {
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
