<script setup lang="ts">
import { useLayer } from '@/remote/controller';
const machineLayer=useLayer();
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { GitBranchPlus } from 'lucide-vue-next';
import { isPointInSelection } from '@/engine/selection';
import type { SelectionDraft } from '@/stores/branch';

const props = defineProps<{
  selection: SelectionDraft;
}>();

const emit = defineEmits<{
  'create-child': [];
  dismiss: [];
}>();

const popoverRef = ref<HTMLElement | null>(null);
let checkedRange: Range | undefined;

watch(() => props.selection, () => {
  const selection = window.getSelection();
  checkedRange = selection?.rangeCount === 1 ? selection.getRangeAt(0).cloneRange() : undefined;
}, { immediate: true });

// 选区正上方弹出；靠近视口顶部 (< 96px) 时自动翻转至下方
const positionStyle = computed(() => {
  const { top, left, width, height } = props.selection.rect;
  const centerX = left + width / 2;
  const clampedX = Math.max(96, Math.min(window.innerWidth - 96, centerX));
  const flipBelow = top < 96;
  return {
    left: `${clampedX}px`,
    top: `${Math.max(8, flipBelow ? top + height + 8 : top - 8)}px`,
    translate: flipBelow ? '-50%' : '-50% -100%',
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
  const selection = window.getSelection();
  const range = selection?.rangeCount === 1 ? selection.getRangeAt(0) : undefined;
  if (
    !range || range.collapsed || !checkedRange ||
    range.startContainer !== checkedRange.startContainer ||
    range.endContainer !== checkedRange.endContainer ||
    range.startOffset !== checkedRange.startOffset ||
    range.endOffset !== checkedRange.endOffset
  ) {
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
  <Teleport :to="machineLayer">
    <Transition name="curio-popover" appear>
      <div
        ref="popoverRef"
        role="toolbar"
        aria-label="划词操作"
        data-testid="selection-popover"
        class="fixed z-50"
        :style="positionStyle"
        @mousedown.prevent
      >
        <button type="button" class="curio-selection-action" @click="emit('create-child')">
          <GitBranchPlus :size="15" :stroke-width="1.75" aria-hidden="true" />
          新建分支
        </button>
      </div>
    </Transition>
  </Teleport>
</template>
