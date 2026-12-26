<script setup lang="ts">
import { X } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import MarkdownViewToggle from '@/components/ui/MarkdownViewToggle.vue';
import { formatFileSize } from '@/engine/attachmentRules';
import type { Attachment } from '@/types/api';
import AttachmentTypeIcon from './AttachmentTypeIcon.vue';

defineProps<{
  attachment: Attachment;
  markdown: boolean;
  sourceLabel?: string;
  viewer?: boolean;
  citation?: string | null;
}>();
const source = defineModel<boolean>('source', { required: true });
defineEmits<{ close: [] }>();
</script>

<template>
  <header
    class="flex shrink-0 items-center gap-2.5 border-b border-[var(--border-default)] py-3 pr-2 pl-4"
  >
    <AttachmentTypeIcon :extension="attachment.extension" :size="20" badge />
    <div class="max-h-24 min-w-0 flex-1 overflow-y-auto [overflow-wrap:anywhere]">
      <h2 class="text-sm font-semibold">{{ attachment.name }}</h2>
      <p class="mt-0.5 text-xs text-[var(--text-muted)]">
        <span v-if="attachment.extension" class="uppercase">{{ attachment.extension }} · </span>
        {{ formatFileSize(attachment.size_bytes) }}
        <span v-if="sourceLabel"> · {{ sourceLabel }}</span>
        <span v-if="citation" class="text-[var(--accent-primary)]"> · 引用：{{ citation }}</span>
      </p>
    </div>
    <div class="flex shrink-0 items-center gap-0.5">
      <MarkdownViewToggle
        v-if="markdown"
        class="size-10"
        :preview="!source"
        @click="source = !source"
      />
      <slot />
      <Button
        variant="ghost"
        size="icon"
        class="size-10 rounded-full"
        :data-testid="viewer ? 'viewer-close-button' : 'preview-popover-close'"
        aria-label="关闭附件预览"
        title="关闭附件预览"
        @click="$emit('close')"
      >
        <X :size="20" :stroke-width="1.75" aria-hidden="true" />
      </Button>
    </div>
  </header>
</template>
