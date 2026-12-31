<script setup lang="ts">
import { MessagesSquare } from 'lucide-vue-next';
import HarnessIcon from '@/components/modals/HarnessIcon.vue';
import antigravity from './harness-icons/antigravity.svg';
import deepseek from './harness-icons/deepseek-harness.svg';
import openCodeLight from './harness-icons/opencode-light.svg';
import openCodeDark from './harness-icons/opencode-dark.svg';

defineProps<{ harness?: string | null }>();
</script>

<template>
  <span
    class="inline-grid size-[18px] shrink-0 place-items-center text-[var(--text-primary)]"
    :data-harness-icon="harness || 'unbound'"
    aria-hidden="true"
  >
    <HarnessIcon v-if="harness === 'codex'" harness="codex" :size="17" />
    <template v-else-if="harness === 'opencode'">
      <img :src="openCodeLight" alt="" width="12" height="15" class="opencode-light" />
      <img :src="openCodeDark" alt="" width="12" height="15" class="opencode-dark" />
    </template>
    <img
      v-else-if="harness === 'antigravity' || harness === 'dsh'"
      :src="harness === 'antigravity' ? antigravity : deepseek"
      alt=""
      width="17"
      height="17"
    />
    <MessagesSquare v-else :size="15" class="text-[var(--text-muted)]" />
  </span>
</template>

<style scoped>
.opencode-dark,
:root.dark .opencode-light {
  display: none;
}

:root.dark .opencode-dark {
  display: block;
}
</style>
