<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue';
import { GitBranchPlus } from 'lucide-vue-next';
import { isPointInSelection } from '@/engine/selection';
import Button from '@/components/ui/Button.vue';
import type { SelectionDraft } from '@/stores/branch';

const props = defineProps<{
  selection: SelectionDraft;
}>();

const emit = defineEmits<{
  'create-child': [];
  dismiss: [];
}>();

const popoverRef = ref<HTMLElement | null>(null);

// 选区正上方弹出；靠近视口顶部 (< 96px) 时自动翻转至下方
const positionStyle = computed(() => {
  const { top, left, width, height } = props.selection.rect;
  const centerX = left + width / 2;
  const clampedX = Math.max(96, Math.min(window.innerWidth - 96, centerX));
  const flipBelow = top < 96;
  const targetTop = flipBelow ? top + height + 8 : top - 42;
  return {
    left: `${clampedX}px`,
    top: `${Math.max(8, targetTop)}px`,
  };
});

function onKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape') {
    emit('dismiss');
  }
}

function onPointerDown(event: MouseEvent) {
  if (event.button === 2 && isPointInSelection(event)) return;
  const target = event.target as Node | null;
  if (target && popoverRef.value?.contains(target)) {
    return;
  }
  emit('dismiss');
}

function onSelectionChange() {
  const sel = window.getSelection();
  if (!sel || sel.rangeCount === 0 || sel.isCollapsed || !sel.toString().trim()) {
    emit('dismiss');
  }
}

function onResize() {
  emit('dismiss');
}

onMounted(() => {
  window.addEventListener('keydown', onKeydown);
  window.addEventListener('resize', onResize);
  document.addEventListener('mousedown', onPointerDown, true);
  document.addEventListener('selectionchange', onSelectionChange);
});

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKeydown);
  window.removeEventListener('resize', onResize);
  document.removeEventListener('mousedown', onPointerDown, true);
  document.removeEventListener('selectionchange', onSelectionChange);
});
</script>

<template>
  <Teleport to="body">
    <Transition name="curio-popover" appear>
      <div
        ref="popoverRef"
        role="toolbar"
        aria-label="划词操作"
        data-testid="selection-popover"
        class="fixed z-50 -translate-x-1/2 rounded-[var(--radius-md)] border border-[var(--border-default)] bg-[var(--bg-surface)] p-1 shadow-[var(--shadow-popover)]"
        :style="positionStyle"
        @mousedown.prevent
      >
        <Button size="xs" @click="emit('create-child')">
          <GitBranchPlus :size="14" :stroke-width="1.75" />
          新建分支
        </Button>
      </div>
    </Transition>
  </Teleport>
</template>
