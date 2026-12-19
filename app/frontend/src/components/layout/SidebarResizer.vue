<script setup lang="ts">
import { onBeforeUnmount, ref } from 'vue';
import { sidebarMax, sidebarMin, useSidebarLayout } from '@/composables/useSidebarLayout';

const { sidebarWidth, resize } = useSidebarLayout();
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
  resize(sidebarWidth.value, true);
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
      if (e.pointerId === event.pointerId) resize(e.clientX);
    },
    options,
  );
  window.addEventListener('pointerup', end, options);
  window.addEventListener('pointercancel', end, options);
  window.addEventListener('blur', stop, options);
}
onBeforeUnmount(stop);

function onKey(event: KeyboardEvent) {
  const widths: Record<string, number> = {
    ArrowLeft: sidebarWidth.value - 10,
    ArrowRight: sidebarWidth.value + 10,
    Home: sidebarMin,
    End: sidebarMax,
  };
  const width = widths[event.key];
  if (typeof width !== 'number') return;
  event.preventDefault();
  resize(width, true);
}
</script>

<template>
  <div
    role="separator"
    tabindex="0"
    aria-orientation="vertical"
    aria-label="调整侧栏宽度"
    :aria-valuemin="sidebarMin"
    :aria-valuemax="sidebarMax"
    :aria-valuenow="sidebarWidth"
    data-testid="sidebar-resizer"
    class="absolute inset-y-0 right-0 z-10 w-1.5 cursor-col-resize touch-none transition-colors hover:bg-[var(--accent-primary)]/25 focus-visible:bg-[var(--accent-primary)]/40"
    :class="{ 'bg-[var(--accent-primary)]/40': dragging }"
    @pointerdown="start"
    @keydown="onKey"
  />
</template>
