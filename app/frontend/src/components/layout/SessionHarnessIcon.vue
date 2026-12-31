<script setup lang="ts">
import { MessagesSquare } from 'lucide-vue-next';
import HarnessIcon from '@/components/modals/HarnessIcon.vue';

defineProps<{ harness?: string | null }>();
</script>

<template>
  <span
    class="inline-grid size-[18px] shrink-0 place-items-center text-[var(--text-primary)]"
    :data-harness-icon="harness || 'unbound'"
    aria-hidden="true"
  >
    <HarnessIcon
      v-if="['codex', 'opencode', 'antigravity', 'dsh'].includes(harness ?? '')"
      :harness="harness!"
      :size="17"
    />
    <MessagesSquare v-else :size="15" class="text-[var(--text-muted)]" />
  </span>
</template>
