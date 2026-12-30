<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';

import { classifyAttachmentCategory, extractFileExtension } from '@/engine/attachmentRules';
import AttachmentGlyph from '@/components/attachments/AttachmentGlyph.vue';
import type { DemoFile } from './conversation';

const tr = useDisplayText();

defineProps<{ file: DemoFile }>();
</script>

<template>
  <AttachmentGlyph :category="classifyAttachmentCategory(extractFileExtension(file.name))" badge />
  <span class="min-w-0 flex-1 text-left">
    <span class="block truncate text-xs font-medium">{{ tr(file.name) }}</span>
    <span class="mt-0.5 block text-[11px] leading-tight text-[var(--text-muted)]">
      <template v-if="file.version">{{ file.version }} · </template>{{ file.size }}<slot />
    </span>
  </span>
</template>
