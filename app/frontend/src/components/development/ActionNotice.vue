<script setup lang="ts">
import type { Notice } from '@/api/development';

defineProps<{ notice?: Notice }>();
</script>

<template>
  <p
    v-if="notice"
    :role="notice.uncertain ? 'status' : 'alert'"
    class="whitespace-pre-wrap break-words text-xs"
    :class="notice.uncertain ? 'text-[var(--text-secondary)]' : 'text-[var(--status-danger)]'"
  >
    {{ notice.message }}
  </p>
</template>
