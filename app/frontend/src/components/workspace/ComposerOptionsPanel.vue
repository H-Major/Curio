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
  needsEffort?: boolean;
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
import { prefersReducedMotion } from '@/lib/layerTransition';
import ModelIcon from '@/components/ui/ModelIcon.vue';
import { modelName, useModelChoiceGroups } from '@/composables/useModelChoices';
import ModelPages from './ModelPages.vue';
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import {
  Box,
  Check,
  ChevronLeft,
  ChevronRight,
  ChevronsUpDown,
  Cpu,
  LockKeyhole,
} from 'lucide-vue-next';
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
// Only the desktop Harness list floats beside its trigger.
const roomBeside = ref(true);
const floating = computed(() => !props.mobile && roomBeside.value && page.value === 'harness');
const pinned = ref(false);
const mainCard = ref<HTMLElement>();
const panel = ref<HTMLElement>();
const list = ref<HTMLElement>();
const inlinePage = computed(() => (floating.value ? null : page.value));
let resize: Animation | undefined;
watch(inlinePage, async (next, _, cleanup) => {
  const card = mainCard.value;
  if (!card) return;
  const from = card.offsetHeight;
  resize?.cancel();
  let stale = false;
  cleanup(() => {
    stale = true;
  });
  await nextTick();
  if (stale || mainCard.value !== card) return;
  const to = card.offsetHeight;
  if (!from || !to || !card.animate || prefersReducedMotion()) return;
  const duration = next ? 240 : 190;
  const easing = 'cubic-bezier(0.2, 0, 0, 1)';
  resize = card.animate([{ height: from + 'px' }, { height: to + 'px' }], { duration, easing });
  const content = next ? list.value : panel.value;
  content?.animate([{ opacity: 0.15 }, { opacity: 1 }], { duration, easing });
});

const SUBPANEL_GAP = 8;
const SUBPANEL_WIDTH = 256;
const EDGE_PADDING = 12;
const subpanelSide = ref<'right' | 'left'>('right');
const subpanelMaxWidth = ref<number | null>(null);
const subpanelOrigin = ref('left bottom');
const subpanelOffset = ref('100%');
let hoverTimer: ReturnType<typeof setTimeout> | undefined;

function clearHoverTimer() {
  if (hoverTimer === undefined) return;
  clearTimeout(hoverTimer);
  hoverTimer = undefined;
}

function isHoverDisabled() {
  return props.mobile || !!window.matchMedia?.('(hover: none)').matches;
}

function updateSubpanelPlacement() {
  if (props.mobile) return;
  subpanelOffset.value = '100%';
  const host =
    mainCard.value?.closest<HTMLElement>('[data-testid="composer-options"]') ?? mainCard.value;
  const rect = host?.getBoundingClientRect();
  if (!rect || rect.width === 0) {
    subpanelSide.value = 'right';
    subpanelMaxWidth.value = null;
    subpanelOrigin.value = 'left bottom';
    return;
  }
  const trigger = panel.value?.querySelector<HTMLElement>('[data-field="harness"]');
  const triggerRect = trigger?.getBoundingClientRect();
  const anchor = triggerRect?.width ? triggerRect : rect;
  const spaceRight = window.innerWidth - anchor.right - EDGE_PADDING - SUBPANEL_GAP;
  const spaceLeft = anchor.left - EDGE_PADDING - SUBPANEL_GAP;
  // 两侧都放不下时，在原菜单内选择，保留桌面按钮和键盘操作。
  roomBeside.value = Math.max(spaceRight, spaceLeft) >= 160;
  if (!floating.value) return;
  if (spaceRight >= SUBPANEL_WIDTH) {
    subpanelSide.value = 'right';
    subpanelMaxWidth.value = null;
  } else if (spaceRight >= 180) {
    // 优先保持在右侧出现，略窄时收窄列表宽度避免溢出或跳到左侧。
    subpanelSide.value = 'right';
    subpanelMaxWidth.value = Math.floor(spaceRight);
  } else if (spaceLeft > spaceRight) {
    subpanelSide.value = 'left';
    subpanelMaxWidth.value =
      spaceLeft >= SUBPANEL_WIDTH ? null : Math.max(160, Math.floor(spaceLeft));
  } else {
    subpanelSide.value = 'right';
    subpanelMaxWidth.value = Math.max(160, Math.floor(spaceRight));
  }
  if (anchor !== rect) {
    // 开合时主卡片带缩放，按卡片比例换算成定位容器内的距离。
    const offset =
      subpanelSide.value === 'right' ? anchor.right - rect.left : rect.right - anchor.left;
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

onMounted(() => window.addEventListener('resize', updateSubpanelPlacement));
onBeforeUnmount(() => {
  resize?.cancel();
  clearHoverTimer();
  window.removeEventListener('resize', updateSubpanelPlacement);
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
  if (!floating.value) return undefined;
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
  model?: ModelCapability;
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

  return modelGroups(props.models, props.model, props.harnessLabel(props.harnessId)).map(
    (group) => ({
      ...group,
      items: group.items.map((m): Choice => ({
        expanded: m.expanded,
        value: m.id,
        model: m.sourceGroup ?? m,
        label: m.label,
        selected: m.id === props.model,
        disabled: !m.available,
        choose: m.toggle ?? (() => emit('update:model', m.id)),
      })),
    }),
  );
});

async function navigate(to: Field | null, previous: Picker | null = page.value, focus = true) {
  clearHoverTimer();
  if (to === null) pinned.value = false;
  page.value = to;
  updateSubpanelPlacement();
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

function hoverHarness(event: MouseEvent) {
  if (resize?.playState === 'running') return;
  if (isHoverDisabled() || event.buttons || props.disabled || fields.value.harness.disabled) return;
  clearHoverTimer();
  updateSubpanelPlacement();
  if (!roomBeside.value) return;
  if (page.value !== 'harness') {
    pinned.value = false;
    void navigate('harness', 'harness', false);
  }
}

function keepListReachable(event: MouseEvent) {
  if (!hoverTimer) return;
  const towardList = subpanelSide.value === 'right' ? event.movementX > 0 : event.movementX < 0;
  if (towardList) scheduleSubpanelClose();
}

function scheduleSubpanelClose() {
  clearHoverTimer();
  if (!floating.value || isHoverDisabled() || pinned.value) return;
  hoverTimer = setTimeout(() => void navigate(null, page.value, false), 150);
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
// The inert introduction can play the same transition without moving focus.
function previewPage(field: Field | null) {
  void navigate(field, page.value, false);
}
defineExpose({ openPicker, escape, previewPage });
</script>

<template>
  <div class="option-anchor flex w-full items-end group-data-[side=bottom]/popover:items-start">
    <div
      ref="mainCard"
      class="option-card w-full"
      :class="{ 'overflow-clip': !floating, expanded: inlinePage }"
    >
      <div
        v-if="!inlinePage"
        ref="panel"
        data-testid="composer-options-main"
        class="options overview overflow-y-auto overscroll-contain"
        @mousemove="keepListReachable"
      >
        <ComposerEffort
          :model="current"
          :effort="effort"
          :needs-effort="needsEffort"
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
                  class="composer-menu-overview-icon"
                  :size="32"
                />
                <Box
                  v-else
                  class="composer-menu-overview-icon"
                  :size="30"
                  :stroke-width="1.7"
                  aria-hidden="true"
                />
                <span class="sr-only">{{ field.value }}</span>
                <LockKeyhole
                  v-if="!canChangeHarness"
                  class="overview-indicator absolute right-0 bottom-0"
                  :size="14"
                  :aria-label="tr('当前对话已锁定 Harness')"
                />
              </template>
              <template v-else>
                <span class="truncate">{{ field.value }}</span>
                <ChevronsUpDown
                  v-if="!field.disabled"
                  class="overview-indicator absolute right-[0.25em] text-[var(--text-muted)]"
                  :size="15"
                  aria-hidden="true"
                />
              </template>
            </button>
          </template>
        </ComposerEffort>
      </div>
      <Transition name="subpanel-pop" :css="floating">
        <div
          v-if="page"
          :key="page"
          data-testid="composer-options-subpanel"
          :data-side="floating ? subpanelSide : undefined"
          :style="subpanelStyle"
          class="shrink-0"
          :class="
            !floating
              ? 'h-full w-full'
              : 'option-card subpanel-floating absolute bottom-0 z-10 w-64 group-data-[side=bottom]/popover:bottom-auto group-data-[side=bottom]/popover:top-0'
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
              v-if="!floating"
              type="button"
              class="back sticky top-0 z-10 bg-[var(--bg-surface)] font-medium"
              @click="navigate(null)"
            >
              <ChevronLeft
                class="composer-menu-icon mobile:size-[19px]"
                :size="17"
                aria-hidden="true"
              />
              <component
                :is="fields[page].icon"
                class="composer-menu-icon mobile:size-[19px]"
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
                class="composer-menu-icon mobile:size-[19px]"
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
                    class="composer-menu-icon mobile:size-[19px]"
                    :size="17"
                  />
                  <ModelIcon
                    v-else
                    class="composer-menu-icon"
                    :model="item.model"
                    :size="mobile ? 19 : 17"
                  />
                  <span class="min-w-0 flex-1 break-words">{{ item.label }}</span>
                  <ChevronRight
                    v-if="item.expanded !== undefined"
                    class="composer-menu-indicator mobile:size-[18px] transition-transform duration-150 ease-[var(--ease-standard)]"
                    :class="{ 'rotate-90': item.expanded }"
                    :size="16"
                    :stroke-width="1.75"
                  />
                  <Check
                    v-else-if="item.selected"
                    class="composer-menu-icon mobile:size-[19px]"
                    :size="17"
                    aria-hidden="true"
                  />
                </button>
              </div>
            </ModelPages>
          </div>
        </div>
      </Transition>
    </div>
  </div>
</template>
<style scoped>
.option-anchor {
  container-type: inline-size;
}
/* Keep Reka's anchor at the overview size while the card expands toward free space. */
.option-anchor,
.option-anchor > .option-card {
  aspect-ratio: 9 / 4;
  max-height: var(--reka-popover-content-available-height, 80dvh);
  min-height: 0;
}
.option-card {
  padding: 0.375em;
  border-radius: 1rem;
  border: 1px solid var(--border-default);
  background: var(--bg-surface);
  box-shadow: var(--shadow-popover);
}
.option-anchor > .option-card {
  padding: 2.34375cqw;
  border-radius: 6.25cqw;
}
.option-card.expanded {
  aspect-ratio: 4 / 5;
}
.subpanel-floating .options {
  max-height: min(22rem, calc(var(--reka-popover-content-available-height, 80dvh) - 1rem));
}
.overview,
.expanded .back-list {
  height: 100%;
}
.overview {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  align-content: safe center;
  row-gap: 0.25em;
  /* One em is 16 px at the desktop reference width of 256 px. */
  font-size: 6.25cqw;
  line-height: 1.5;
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
  gap: 0.625em;
  padding: 0.5em 0.625em;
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
  padding-inline: 1.375em;
  min-height: 1.625em;
  color: var(--text-secondary);
}
.composer-menu-overview-icon {
  width: 2em !important;
  height: 2em !important;
}
.overview-indicator {
  width: 1em;
  height: 1em;
}
.options button:enabled {
  cursor: pointer;
}
:is(.picker, .back, .choice-group > button):is(
  [aria-expanded='true'],
  :enabled:hover,
  :focus-visible
) {
  background: var(--bg-subtle);
}
.options button:disabled {
  color: var(--text-muted);
}
.options svg {
  flex-shrink: 0;
}
</style>
