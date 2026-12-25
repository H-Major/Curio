<script setup lang="ts">
import { onBeforeUnmount, ref } from 'vue';
import { sidebarMax, sidebarMin } from '@/composables/useSidebarLayout';

const props = withDefaults(
  defineProps<{
    width: number;
    min?: number;
    max?: number;
    right?: boolean;
    relative?: boolean;
    label?: string;
    testId?: string;
  }>(),
  {
    min: sidebarMin,
    max: sidebarMax,
  },
);
const emit = defineEmits<{ resize: [width: number, persist: boolean] }>();
let lastWidth: number | undefined;
let originLeft = 0;
const dragging = ref(false);
let drag: AbortController | undefined;
let previousCursor = '';
let previousSelection = '';

function stop() {
  if (!drag) return;
  drag.abort();
  drag = undefined;
  dragging.value = false;
  document.body.style.cursor = previousCursor;
  document.body.style.userSelect = previousSelection;
  if (lastWidth !== undefined) emit('resize', lastWidth, true);
  lastWidth = undefined;
}

function start(event: PointerEvent) {
  if (event.button !== 0 || drag) return;
  event.preventDefault();
  originLeft = props.relative
    ? ((event.currentTarget as HTMLElement).parentElement?.getBoundingClientRect().left ?? 0)
    : 0;
  dragging.value = true;
  previousCursor = document.body.style.cursor;
  previousSelection = document.body.style.userSelect;
  document.body.style.cursor = 'col-resize';
  document.body.style.userSelect = 'none';
  drag = new AbortController();
  const options = { signal: drag.signal };
  function end(e: PointerEvent) {
    if (e.pointerId === event.pointerId) stop();
  }
  window.addEventListener(
    'pointermove',
    (e) => {
      if (e.pointerId !== event.pointerId) return;
      lastWidth = props.right
        ? window.innerWidth - e.clientX
        : props.relative
          ? e.clientX - originLeft
          : e.clientX;
      emit('resize', lastWidth, false);
    },
    options,
  );
  window.addEventListener('pointerup', end, options);
  window.addEventListener('pointercancel', end, options);
  window.addEventListener('blur', stop, options);
}
onBeforeUnmount(stop);

function onKey(event: KeyboardEvent) {
  const step = props.right ? -10 : 10;
  const widths: Record<string, number> = {
    ArrowLeft: props.width - step,
    ArrowRight: props.width + step,
    Home: props.min,
    End: props.max,
  };
  const width = widths[event.key];
  if (typeof width !== 'number') return;
  event.preventDefault();
  emit('resize', width, true);
}
</script>

<template>
  <div
    role="separator"
    tabindex="0"
    aria-orientation="vertical"
    :aria-label="label ?? (right ? '调整右侧栏宽度' : '调整侧栏宽度')"
    :aria-valuemin="min"
    :aria-valuemax="max"
    :aria-valuenow="width"
    :data-testid="testId ?? (right ? 'right-sidebar-resizer' : 'sidebar-resizer')"
    class="absolute inset-y-0 z-10 w-1.5 cursor-col-resize touch-none after:pointer-events-none after:absolute after:inset-y-0 after:w-px after:bg-transparent after:transition-colors"
    :class="[
      right
        ? 'left-0 -translate-x-1/2 after:left-1/2 after:-translate-x-1/2 hover:after:bg-[var(--border-default)] focus-visible:after:bg-[var(--border-default)]'
        : relative
          ? 'right-0 translate-x-full after:left-0 hover:after:bg-[var(--text-muted)] focus-visible:after:bg-[var(--text-muted)]'
          : 'right-0 after:left-0 hover:after:bg-[var(--border-default)] focus-visible:after:bg-[var(--border-default)]',
      dragging &&
        (relative ? 'after:bg-[var(--text-muted)]' : 'after:bg-[var(--border-default)]'),
    ]"
    @pointerdown="start"
    @keydown="onKey"
  />
</template>
