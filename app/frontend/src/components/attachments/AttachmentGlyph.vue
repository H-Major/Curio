<script setup lang="ts">
import {
  File,
  FileCode2,
  FileImage,
  FileJson,
  FileSpreadsheet,
  FileText,
  Presentation,
} from 'lucide-vue-next';
import type { AttachmentCategory } from '@/engine/attachmentRules';

defineProps<{ category: AttachmentCategory; size?: number; badge?: boolean }>();

const glyphs = {
  image: { icon: FileImage, tone: 'text-[var(--accent-primary)]', badge: 'violet' },
  pdf: { icon: FileText, tone: 'text-[var(--accent-primary)]', badge: 'blue' },
  sheet: { icon: FileSpreadsheet, tone: 'text-[var(--status-success)]', badge: 'green' },
  slide: { icon: Presentation, tone: 'text-[var(--status-warning)]', badge: 'amber' },
  code: { icon: FileCode2, tone: 'text-[var(--text-primary)]', badge: 'neutral' },
  data: { icon: FileJson, tone: 'text-[var(--text-primary)]', badge: 'neutral' },
  text: { icon: FileText, tone: 'text-[var(--text-secondary)]', badge: 'green' },
  doc: { icon: FileText, tone: 'text-[var(--text-secondary)]', badge: 'blue' },
  other: { icon: File, tone: 'text-[var(--text-secondary)]', badge: 'neutral' },
};
</script>

<template>
  <component
    :is="glyphs[category].icon"
    :size="size ?? (badge ? 17 : 15)"
    :stroke-width="1.75"
    class="shrink-0"
    :class="badge ? ['file-icon', glyphs[category].badge] : glyphs[category].tone"
    aria-hidden="true"
  />
</template>

<style scoped>
.file-icon {
  box-sizing: content-box;
  padding: 0.45rem;
  border-radius: var(--radius-md);
  background: color-mix(in srgb, currentColor 10%, transparent);
  color: var(--text-secondary);
}
.blue {
  color: light-dark(var(--color-blue-700), var(--color-blue-300));
}
.violet {
  color: light-dark(var(--color-violet-700), var(--color-violet-300));
}
.green {
  color: light-dark(var(--color-emerald-700), var(--color-emerald-300));
}
.amber {
  color: light-dark(var(--color-amber-700), var(--color-amber-300));
}
</style>
