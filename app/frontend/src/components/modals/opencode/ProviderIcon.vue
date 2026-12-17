<script setup lang="ts">
import { Box, Plug, Sparkles } from 'lucide-vue-next';

defineProps<{ provider: string; name: string }>();
</script>

<template>
  <span
    aria-hidden="true"
    class="inline-flex size-7 shrink-0 items-center justify-center rounded-md border border-[var(--border-default)] bg-[var(--bg-subtle)] text-xs font-semibold text-[var(--text-secondary)]"
  >
    <Sparkles v-if="provider === 'free'" :size="15" class="text-[var(--accent-primary)]" />
    <Box v-else-if="provider === 'console'" :size="16" />
    <Plug v-else-if="provider === 'custom'" :size="15" />
    <template v-else>{{ name.slice(0, 1).toUpperCase() }}</template>
  </span>
</template>
