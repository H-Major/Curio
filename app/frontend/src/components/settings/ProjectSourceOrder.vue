<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';
import { ref } from 'vue';
import { GripVertical } from 'lucide-vue-next';
import HarnessIcon from '@/components/modals/HarnessIcon.vue';
import { harnessLabel } from '@/lib/harnessLabel';
import Button from '@/components/ui/Button.vue';

const tr = useDisplayText();

defineProps<{ disabled: boolean }>();
const order = defineModel<string[]>('order', { required: true });
const filter = defineModel<string>('filter', { required: true });
const strip = ref<HTMLElement>();
const dragging = ref('');
let pointer: { id: number; source: string; x: number; y: number; original: string[] } | undefined;

function move(id: string, index: number) {
  const ids = [...order.value];
  const from = ids.indexOf(id);
  if (from === index || index < 0 || index >= ids.length) return;
  ids.splice(from, 1);
  ids.splice(index, 0, id);
  order.value = ids;
}

function start(e: PointerEvent, source: string) {
  if (e.button !== 0 || pointer) return;

  pointer = { id: e.pointerId, source, x: e.clientX, y: e.clientY, original: order.value };
  // The container stays in the DOM when the dragged button moves.
  strip.value?.setPointerCapture(e.pointerId);
}

function drag(e: PointerEvent) {
  if (!pointer || pointer.id !== e.pointerId || !strip.value) return;
  if (!dragging.value && Math.hypot(e.clientX - pointer.x, e.clientY - pointer.y) < 6) return;
  dragging.value = pointer.source;

  const target = Array.from(strip.value.children).findIndex((el) => {
    const r = el.getBoundingClientRect();
    return (
      e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top && e.clientY <= r.bottom
    );
  });
  move(pointer.source, target);
}
function end(e: PointerEvent) {
  if (!pointer || pointer.id !== e.pointerId) return;
  if (e.type === 'pointercancel') order.value = pointer.original;
  if (e.type === 'pointerup' && !dragging.value) filter.value = pointer.source;
  pointer = undefined;
  dragging.value = '';
}
</script>

<template>
  <div class="flex items-start gap-1.5" role="group" aria-label="筛选项目并调整命名优先级">
    <Button
      size="sm"
      class="h-9"
      :disabled="disabled"
      :aria-pressed="filter === 'all'"
      :variant="filter === 'all' ? 'subtle' : 'ghost'"
      @click="filter = 'all'"
      >{{ tr('全部') }}</Button
    >
    <div
      ref="strip"
      data-no-sidebar-swipe
      class="grid min-w-0 flex-1 grid-cols-2 gap-1.5 @xl:grid-flow-col @xl:auto-cols-fr @xl:grid-cols-none"
      @pointermove="drag"
      @pointerup="end"
      @pointercancel="end"
      @lostpointercapture="end"
    >
      <Button
        v-for="(id, index) in order"
        :key="id"
        size="sm"
        class="h-9 min-w-0 touch-none cursor-grab gap-1 px-1 [&_img]:pointer-events-none"
        :class="dragging === id ? 'ring-1 ring-inset ring-[var(--text-secondary)]' : ''"
        :disabled="disabled"
        :variant="filter === id ? 'subtle' : 'outline'"
        :aria-pressed="filter === id"
        :aria-label="harnessLabel(id) + '，命名优先级 ' + (index + 1)"
        title="点击筛选，拖动或按 Alt + 左右方向键调整命名顺序"
        @pointerdown="start($event, id)"
        @click="!$event.detail && (filter = id)"
        @keydown.alt.left.prevent="move(id, index - 1)"
        @keydown.alt.right.prevent="move(id, index + 1)"
      >
        <GripVertical :size="13" class="text-[var(--text-muted)]" />
        <HarnessIcon :harness="id" :size="15" />
        <span class="truncate">{{ id === 'dsh' ? 'DeepSeek' : harnessLabel(id) }}</span>
      </Button>
    </div>
  </div>
</template>
