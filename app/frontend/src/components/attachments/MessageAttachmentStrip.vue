<script setup lang="ts">
import type { Attachment } from '@/types/api';
import AttachmentChip from './AttachmentChip.vue';

defineProps<{
  attachments: readonly Attachment[];
  compact?: boolean;
}>();

const emit = defineEmits<{
  preview: [
    payload: {
      attachment: Attachment;
      rect: { top: number; left: number; width: number; height: number };
    },
  ];
}>();
</script>

<template>
  <div
    v-if="attachments.length > 0"
    data-testid="message-attachment-strip"
    class="mt-1.5 flex max-w-[85%] flex-wrap justify-end gap-1.5"
  >
    <AttachmentChip
      v-for="att in attachments"
      :key="att.attachment_id"
      mode="submitted"
      :name="att.name"
      :size-bytes="att.size_bytes"
      :extension="att.extension"
      :attachment="att"
      :compact="compact"
      @preview="emit('preview', { attachment: att, rect: $event })"
    />
  </div>
</template>
