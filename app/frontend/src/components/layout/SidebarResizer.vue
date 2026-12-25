<script setup lang="ts">
import { onBeforeUnmount, ref } from 'vue';
import { sidebarMax, sidebarMin } from '@/composables/useSidebarLayout';

const props = withDefaults(defineProps<{ width: number; max?: number; right?: boolean }>(), {
  max: sidebarMax,
});
const emit = defineEmits<{ resize: [width: number, persist: boolean] }>();
let lastWidth: number | undefined;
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
      lastWidth = props.right ? window.innerWidth - e.clientX : e.clientX;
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
    Home: sidebarMin,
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
    :aria-label="right ? '调整右侧栏宽度' : '调整侧栏宽度'"
    :aria-valuemin="sidebarMin"
    :aria-valuemax="max"
    :aria-valuenow="width"
    :data-testid="right ? 'right-sidebar-resizer' : 'sidebar-resizer'"
    class="absolute inset-y-0 z-10 w-1.5 cursor-col-resize touch-none after:pointer-events-none after:absolute after:inset-y-0 after:w-px after:bg-transparent after:transition-colors hover:after:bg-[var(--border-default)] focus-visible:after:bg-[var(--border-default)]"
    :class="[
      right
        ? 'left-0 -translate-x-1/2 after:left-1/2 after:-translate-x-1/2'
        : 'right-0 after:left-0',
      { 'after:bg-[var(--border-default)]': dragging },
    ]"
    @pointerdown="start"
    @keydown="onKey"
  />
</template>
