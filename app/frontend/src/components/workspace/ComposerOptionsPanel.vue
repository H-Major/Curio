<script lang="ts">
import { useDisplayText } from '@/lib/displayText';

import type { ModelCapability } from '@/types/api';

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
  disabled: boolean;
  saving: boolean;
}
export interface OptionPanelEvents {
  'update:harnessId': [id: string];
  'update:model': [id: string];
  'update:effort': [value: string | null];
}
</script>

<script setup lang="ts">
import { modelName, useModelChoiceGroups } from '@/composables/useModelChoices';
import ModelPages from './ModelPages.vue';
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { Box, Check, ChevronLeft, ChevronRight, Cpu, LockKeyhole } from 'lucide-vue-next';
import ComposerEffort from './ComposerEffort.vue';
import HarnessIcon from '@/components/modals/HarnessIcon.vue';

const tr = useDisplayText();
const props = defineProps<OptionPanelProps>();
const emit = defineEmits<OptionPanelEvents>();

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
const subpanelOffset = ref('100%');
let pendingField: Field | null = null;
let hoverTimer: ReturnType<typeof setTimeout> | undefined;

function clearHoverTimer() {
  if (hoverTimer === undefined) return;
  clearTimeout(hoverTimer);
  hoverTimer = undefined;
}

function isHoverDisabled() {
  return props.mobile || !!window.matchMedia?.('(hover: none)').matches;
}

function updateSubpanelPlacement(targetField: Field | null = page.value) {
  subpanelOffset.value = '100%';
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
  const trigger = targetField
    ? panel.value?.querySelector<HTMLElement>(`[data-field="${targetField}"]`)
    : null;
  const triggerRect = trigger?.getBoundingClientRect();
  const anchor = targetField === 'harness' && triggerRect?.width ? triggerRect : rect;
  const spaceRight = window.innerWidth - anchor.right - EDGE_PADDING - SUBPANEL_GAP;
  const spaceLeft = anchor.left - EDGE_PADDING - SUBPANEL_GAP;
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
  if (anchor !== rect) {
    // 开合时主卡片带缩放，按卡片比例换算成定位容器内的距离。
    const offset = subpanelSide.value === 'right' ? anchor.right - rect.left : rect.right - anchor.left;
    subpanelOffset.value = `${(offset / rect.width) * 100}%`;
  }
  const edgeX = subpanelSide.value === 'left' ? 'right' : 'left';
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
  clearHoverTimer();
  window.removeEventListener('resize', handleResize);
});

watch(
  () => props.mobile,
  () => {
    clearHoverTimer();
    updateSubpanelPlacement();
  },
  { flush: 'post' },
);

const subpanelStyle = computed(() => {
  if (props.mobile) return undefined;
  const edge = subpanelSide.value === 'right' ? 'left' : 'right';
  const style: Record<string, string> = {
    transformOrigin: subpanelOrigin.value,
    [edge]: `calc(${subpanelOffset.value} + ${SUBPANEL_GAP}px)`,
  };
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

const modelGroups = useModelChoiceGroups();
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

  return modelGroups(props.models, props.model, props.harnessLabel(props.harnessId)).map((group) => ({
    ...group,
    items: group.items.map((m): Choice => ({
      expanded: m.expanded,
      value: m.id,
      label: m.label,
      selected: m.id === props.model,
      disabled: !m.available,
      choose: m.toggle ?? (() => emit('update:model', m.id)),
    })),
  }));
});

async function navigate(to: Field | null, previous: Picker | null = page.value, focus = true) {
  clearHoverTimer();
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

function scheduleHover(field: Field | null) {
  clearHoverTimer();
  pendingField = field;
  hoverTimer = setTimeout(() => {
    pinned.value = false;
    void navigate(field, page.value, false);
  }, 150);
}

function hoverHarness(event: MouseEvent) {
  if (isHoverDisabled() || event.buttons || props.disabled || fields.value.harness.disabled) return;
  // 模型列表避让至左侧时，允许鼠标经过图标移入列表。
  if (page.value === 'model' && subpanelSide.value === 'left') {
    scheduleHover('harness');
    return;
  }
  clearHoverTimer();
  if (page.value !== 'harness') {
    pinned.value = false;
    void navigate('harness', 'harness', false);
  }
}

function keepListReachable(event: MouseEvent) {
  if (!hoverTimer) return;
  const towardList = subpanelSide.value === 'right' ? event.movementX > 0 : event.movementX < 0;
  if (towardList) scheduleHover(pendingField);
}

function scheduleSubpanelClose() {
  clearHoverTimer();
  if (isHoverDisabled() || pinned.value || !page.value) return;
  scheduleHover(null);
}

function clickField(event: MouseEvent, key: Field) {
  clearHoverTimer();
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
  clearHoverTimer();
  pinned.value = true;
  void navigate(key, key, true);
}

function escape(event: Event) {
  if (!page.value) return;
  event.preventDefault();
  void navigate(null);
}
function openPicker(field: Picker) {
  clearHoverTimer();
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
    <div
      ref="panel"
      class="options overflow-y-auto overscroll-contain"
      @mousemove="keepListReachable"
    >
      <ComposerEffort
        :model="current"
        :effort="effort"
        :disabled="disabled"
        :saving="saving"
        @select="emit('update:effort', $event)"
      >
        <template v-for="(field, key) in fields" :key="key" #[key]>
          <button
            type="button"
            class="picker"
            :data-field="key"
            :data-testid="`${key}-picker-trigger`"
            :disabled="disabled || field.disabled"
            :aria-expanded="mobile ? undefined : page === key"
            :title="field.value"
            @mouseenter="key === 'harness' && hoverHarness($event)"
            @mouseleave="key === 'harness' && scheduleSubpanelClose()"
            @keydown.right="!mobile && openPinned(key)"
            @click="clickField($event, key)"
          >
            <span class="sr-only">{{ tr(field.label) }}</span>
            <template v-if="key === 'harness'">
              <HarnessIcon
                v-if="initialized && harnessId"
                :harness="harnessIconKey(harnessId)"
                :size="32"
              />
              <Box v-else :size="30" :stroke-width="1.7" aria-hidden="true" />
              <span class="sr-only">{{ field.value }}</span>
              <LockKeyhole
                v-if="!canChangeHarness"
                class="absolute right-0 bottom-0"
                :size="14"
                :aria-label="tr('当前对话已锁定 Harness')"
              />
            </template>
            <template v-else>
              <span class="truncate">{{ field.value }}</span>
              <ChevronRight
                v-if="!field.disabled"
                class="absolute right-1 text-[var(--text-muted)] max-[960px]:size-[17px]"
                :size="15"
                aria-hidden="true"
              />
            </template>
          </button>
        </template>
      </ComposerEffort>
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
          : 'subpanel-floating absolute bottom-0 z-10 w-64 group-data-[side=bottom]/popover:bottom-auto group-data-[side=bottom]/popover:top-0'
      "
      @mouseenter="clearHoverTimer"
      @mouseleave="scheduleSubpanelClose"
    >
      <div
        ref="list"
        role="group"
        :aria-label="tr(fields[page].label)"
        class="options back-list overflow-y-auto overscroll-contain"
      >
        <button
          v-if="mobile"
          type="button"
          class="back sticky top-0 z-10 bg-[var(--bg-surface)] font-medium"
          @click="navigate(null)"
        >
          <ChevronLeft class="max-[960px]:size-[19px]" :size="17" aria-hidden="true" />
          <component
            :is="fields[page].icon"
            class="max-[960px]:size-[19px]"
            :size="17"
            :stroke-width="1.7"
            aria-hidden="true"
          />
          <span class="sr-only">{{ tr('返回提问选项，') }}</span>{{ tr(fields[page].label) }}
        </button>
        <div
          v-else
          data-testid="options-subpanel-header"
          class="sticky top-0 z-10 flex min-h-[2.625rem] items-center gap-2.5 rounded-t-[0.625rem] bg-[var(--bg-surface)] px-2.5 py-2 font-medium text-[var(--text-primary)]"
        >
          <component
            :is="fields[page].icon"
            class="max-[960px]:size-[19px]"
            :size="17"
            :stroke-width="1.7"
            aria-hidden="true"
          />
          <span>{{ tr(fields[page].label) }}</span>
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
              <HarnessIcon
                v-if="page === 'harness'"
                :harness="harnessIconKey(item.value)"
                class="max-[960px]:size-[19px]"
                :size="17"
              />
              <span class="min-w-0 flex-1 break-words">{{ item.label }}</span>
              <ChevronRight
                v-if="item.expanded !== undefined"
                class="max-[960px]:size-[18px] transition-transform duration-150 ease-[var(--ease-standard)]"
                :class="{ 'rotate-90': item.expanded }"
                :size="16"
                :stroke-width="1.75"
              />
              <Check
                v-else-if="item.selected"
                class="max-[960px]:size-[19px]"
                :size="17"
                aria-hidden="true"
              />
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
.picker {
  display: flex;
  align-items: center;
  justify-content: center;
  min-width: 0;
  border-radius: var(--radius-md);
  transition: background-color var(--duration-fast) var(--ease-standard);
}
.picker[data-field='harness'] {
  position: relative;
  grid-row: span 2;
}
.picker[data-field='model'] {
  position: relative;
  padding-inline: 1.375rem;
  min-height: 1.75rem;
  color: var(--text-secondary);
}
@media (width < 960px) {
  .picker[data-field='model'] {
    min-height: 2.25rem;
  }
}
.options button:enabled {
  cursor: pointer;
}
:is(.picker, .back, .choice-group > button):is([aria-expanded='true'], :enabled:hover, :focus-visible) {
  background: var(--bg-subtle);
}
.options button:disabled {
  color: var(--text-muted);
}
.options svg {
  flex-shrink: 0;
}
</style>
