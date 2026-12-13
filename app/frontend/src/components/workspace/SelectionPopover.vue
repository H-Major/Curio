<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted } from 'vue';
import { GitBranchPlus } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import type { SelectionDraft } from '@/stores/branch';

const props = defineProps<{
  selection: SelectionDraft;
}>();

const emit = defineEmits<{
  'create-child': [];
  dismiss: [];
}>();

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

onMounted(() => {
  window.addEventListener('keydown', onKeydown);
});

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKeydown);
});
</script>

<template>
  <Teleport to="body">
    <div
      role="toolbar"
      aria-label="划词操作浮条"
      class="fixed z-50 -translate-x-1/2 rounded-[var(--radius-md)] border border-[var(--border-default)] bg-[var(--bg-surface)] p-1 shadow-[var(--shadow-popover)]"
      :style="positionStyle"
      @mousedown.prevent
    >
      <Button size="xs" @click="emit('create-child')">
        <GitBranchPlus :size="14" :stroke-width="1.75" />
        深入学习 / 新建子分支
      </Button>
    </div>
  </Teleport>
</template>
