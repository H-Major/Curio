<script setup lang="ts">
import { ref, watch } from 'vue';
import { useAttachmentDrop } from '@/composables/useAttachmentDrop';
import AttachmentDropHint from './AttachmentDropHint.vue';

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

const zone = ref<HTMLElement>();
const isDragOver = useAttachmentDrop(
  zone,
  () => props.disabled,
  (files) => emit('files-dropped', files),
);
watch(isDragOver, (active) => emit('drag-active', active));
</script>

<template>
  <div ref="zone" :data-testid="testId" :data-drag-over="String(isDragOver)" class="relative">
    <slot :is-drag-over="isDragOver" />

    <AttachmentDropHint
      v-if="isDragOver && !disabled"
      data-testid="drop-zone-overlay"
      class="z-30"
      :label="label"
    />
  </div>
</template>
