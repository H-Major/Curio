<script setup lang="ts">
import { ref } from 'vue';
import { Upload } from 'lucide-vue-next';

const props = withDefaults(
  defineProps<{
    disabled?: boolean;
    label?: string;
    testId?: string;
  }>(),
  {
    disabled: false,
    label: '松开添加附件',
    testId: 'attachment-drop-zone',
  },
);

const emit = defineEmits<{
  'files-dropped': [files: File[]];
  'drag-active': [active: boolean];
}>();

const dragDepth = ref(0);
const isDragOver = ref(false);

function hasFilesPayload(event: DragEvent): boolean {
  const dt = event.dataTransfer;
  if (!dt) return false;
  if (dt.files && dt.files.length > 0) return true;
  if (dt.types && Array.from(dt.types).includes('Files')) return true;
  return false;
}

function handleDragEnter(event: DragEvent) {
  if (props.disabled || !hasFilesPayload(event)) return;
  event.preventDefault();
  event.stopPropagation();
  dragDepth.value += 1;
  if (!isDragOver.value) {
    isDragOver.value = true;
    emit('drag-active', true);
  }
}

function handleDragOver(event: DragEvent) {
  if (props.disabled || !hasFilesPayload(event)) return;
  event.preventDefault();
  event.stopPropagation();
  if (event.dataTransfer) {
    event.dataTransfer.dropEffect = 'copy';
  }
}

function handleDragLeave(event: DragEvent) {
  if (props.disabled) return;
  event.stopPropagation();
  dragDepth.value = Math.max(0, dragDepth.value - 1);
  if (dragDepth.value === 0 && isDragOver.value) {
    isDragOver.value = false;
    emit('drag-active', false);
  }
}

function handleDrop(event: DragEvent) {
  if (props.disabled) return;
  const hadFiles = hasFilesPayload(event);
  if (hadFiles) {
    event.preventDefault();
    event.stopPropagation();
  }
  dragDepth.value = 0;
  if (isDragOver.value) {
    isDragOver.value = false;
    emit('drag-active', false);
  }
  if (!hadFiles) return;
  const files = Array.from(event.dataTransfer?.files ?? []);
  if (files.length > 0) {
    emit('files-dropped', files);
  }
}
</script>

<template>
  <div
    :data-testid="testId"
    :data-drag-over="String(isDragOver)"
    class="relative"
    @dragenter="handleDragEnter"
    @dragover="handleDragOver"
    @dragleave="handleDragLeave"
    @drop="handleDrop"
  >
    <slot :is-drag-over="isDragOver" />

    <!-- 仅目标输入框高亮提示「松开添加资料」 -->
    <div
      v-if="isDragOver && !disabled"
      data-testid="drop-zone-overlay"
      class="pointer-events-none absolute inset-0 z-30 flex items-center justify-center rounded-[inherit] border-2 border-dashed border-[var(--accent-primary)] bg-[var(--accent-primary-soft)]/90 backdrop-blur-[2px] transition-opacity duration-150 motion-reduce:transition-none"
    >
      <div
        class="inline-flex items-center gap-1.5 rounded-full border border-[var(--accent-primary)]/40 bg-[var(--bg-surface)] px-3 py-1 text-xs font-medium text-[var(--accent-primary)] shadow-[var(--shadow-popover)]"
      >
        <Upload :size="13" :stroke-width="2" />
        {{ label }}
      </div>
    </div>
  </div>
</template>
