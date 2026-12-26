<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref } from 'vue';
import { clamp, cn } from '@/lib/utils';

interface Props {
  text: string;
  position?: 'top' | 'bottom' | 'right' | 'left';
  delay?: number;
  disabled?: boolean;
  class?: string;
  contentClass?: string;
}

const props = withDefaults(defineProps<Props>(), {
  position: 'top',
  delay: 260,
  disabled: false,
  class: '',
  contentClass: '',
});

const VIEWPORT_PADDING = 8;
const OFFSET_X = 8;
const OFFSET_Y = 6;

const visible = ref(false);
const triggerRef = ref<HTMLElement | null>(null);
const tooltipRef = ref<HTMLElement | null>(null);
const coords = ref<{ left: number; top: number }>({ left: 0, top: 0 });
const positioned = ref(false);
let hoverTimer: ReturnType<typeof setTimeout> | null = null;

function updatePosition() {
  const trigger = triggerRef.value;
  if (!trigger || typeof window === 'undefined') return;

  const rect = trigger.getBoundingClientRect();
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const tipEl = tooltipRef.value;
  const tipWidth = tipEl?.offsetWidth ?? 0;
  const tipHeight = tipEl?.offsetHeight ?? 0;

  let left = rect.left;
  let top = rect.top;

  if (props.position === 'right' || props.position === 'left') {
    left =
      props.position === 'left'
        ? Math.max(VIEWPORT_PADDING, rect.left - tipWidth - OFFSET_X)
        : rect.right + OFFSET_X;
    if (tipWidth > 0 && left + tipWidth > vw - VIEWPORT_PADDING) {
      left = Math.max(VIEWPORT_PADDING, vw - tipWidth - VIEWPORT_PADDING);
    }
    top = rect.top + rect.height / 2 - tipHeight / 2;
    if (tipHeight > 0) {
      top = clamp(top, VIEWPORT_PADDING, Math.max(VIEWPORT_PADDING, vh - tipHeight - VIEWPORT_PADDING));
    }
  } else if (props.position === 'bottom') {
    left = rect.left + rect.width / 2 - tipWidth / 2;
    if (tipWidth > 0) {
      left = clamp(left, VIEWPORT_PADDING, Math.max(VIEWPORT_PADDING, vw - tipWidth - VIEWPORT_PADDING));
    }
    top = rect.bottom + OFFSET_Y;
    if (tipHeight > 0 && top + tipHeight > vh - VIEWPORT_PADDING) {
      top = Math.max(VIEWPORT_PADDING, rect.top - tipHeight - OFFSET_Y);
    }
  } else {
    // top
    left = rect.left + rect.width / 2 - tipWidth / 2;
    if (tipWidth > 0) {
      left = clamp(left, VIEWPORT_PADDING, Math.max(VIEWPORT_PADDING, vw - tipWidth - VIEWPORT_PADDING));
    }
    top = rect.top - tipHeight - OFFSET_Y;
    if (top < VIEWPORT_PADDING) {
      top = rect.bottom + OFFSET_Y;
    }
  }

  coords.value = { left: Math.round(left), top: Math.round(top) };
  positioned.value = true;
}

function onViewportChange() {
  if (!visible.value || !triggerRef.value) return;
  const rect = triggerRef.value.getBoundingClientRect();
  if (
    rect.bottom < 0 ||
    rect.top > window.innerHeight ||
    rect.right < 0 ||
    rect.left > window.innerWidth
  ) {
    hide();
    return;
  }
  updatePosition();
}

function attachListeners() {
  if (typeof window === 'undefined') return;
  window.addEventListener('scroll', onViewportChange, true);
  window.addEventListener('resize', onViewportChange);
}

function detachListeners() {
  if (typeof window === 'undefined') return;
  window.removeEventListener('scroll', onViewportChange, true);
  window.removeEventListener('resize', onViewportChange);
}

function clearHoverTimer() {
  if (hoverTimer !== null) {
    clearTimeout(hoverTimer);
    hoverTimer = null;
  }
}

async function show() {
  clearHoverTimer();
  if (props.disabled || !props.text) return;
  visible.value = true;
  positioned.value = false;
  attachListeners();
  await nextTick();
  if (!visible.value) return;
  updatePosition();
}

function scheduleShow() {
  if (props.disabled || !props.text) return;
  if (props.delay <= 0) {
    void show();
    return;
  }
  clearHoverTimer();
  hoverTimer = setTimeout(() => {
    hoverTimer = null;
    void show();
  }, props.delay);
}

function hide() {
  clearHoverTimer();
  visible.value = false;
  positioned.value = false;
  detachListeners();
}

onBeforeUnmount(() => {
  clearHoverTimer();
  detachListeners();
});
</script>

<template>
  <span
    ref="triggerRef"
    :class="cn('relative inline-flex max-w-full', props.class)"
    @mouseenter="scheduleShow"
    @mouseleave="hide"
    @focusin="show"
    @focusout="hide"
  >
    <slot />
    <Teleport to="body">
      <Transition name="curio-tooltip">
        <span
          v-if="visible && !disabled && text"
          ref="tooltipRef"
          :class="cn('text-xs', props.contentClass)"
          role="tooltip"
          data-testid="floating-tooltip"
          :style="{
            left: `${coords.left}px`,
            top: `${coords.top}px`,
            visibility: positioned ? 'visible' : 'hidden',
          }"
          class="pointer-events-none fixed z-[60] max-w-[320px] rounded-[var(--radius-sm)] border border-[var(--border-default)] bg-[var(--bg-surface)] px-2.5 py-1.5 leading-snug text-[var(--text-primary)] shadow-[var(--shadow-popover)] whitespace-normal break-words"
        >
          {{ text }}
        </span>
      </Transition>
    </Teleport>
  </span>
</template>
