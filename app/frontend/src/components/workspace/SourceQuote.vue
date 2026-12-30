<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';
import type { AnchorInput } from '@/types/api';

const tr = useDisplayText();

defineProps<{ anchor?: AnchorInput }>();
</script>

<template>
  <blockquote
    v-if="anchor && anchor.kind !== 'answer' && anchor.exact_text.trim()"
    :aria-label="tr('来源引文')"
    data-testid="source-quote-content"
    class="ml-auto w-fit max-w-[85%] border-l-2 border-[var(--text-muted)]/55 pl-3 text-sm leading-relaxed whitespace-pre-wrap text-[var(--text-secondary)] [overflow-wrap:anywhere]"
    v-text="anchor.exact_text"
  />
</template>
