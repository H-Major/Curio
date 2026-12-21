<script setup lang="ts">
import { useWaitPhase } from '@/composables/useWaitPhase';

const props = defineProps<{
  started: number;
  title?: string;
  error?: string;
  canCancel?: boolean;
}>();
defineEmits<{ retry: []; cancel: [] }>();
const phase = useWaitPhase(() => (props.error ? undefined : props.started));
</script>

<template>
  <div
    data-testid="opening-feedback"
    class="absolute inset-0 z-20 flex flex-col items-center gap-5 overflow-hidden px-5 pt-4 text-xs text-[var(--text-secondary)]"
    :class="phase !== 'immediate' ? 'bg-[var(--bg-canvas)]' : 'pointer-events-none'"
  >
    <div v-if="error" class="flex max-w-full shrink-0 items-center gap-3">
      <span role="alert" class="break-words text-[var(--status-danger)]">{{ error }}</span>
      <button class="shrink-0 underline" @click="$emit('retry')">重试</button>
      <button v-if="canCancel" class="shrink-0 underline" @click="$emit('cancel')">返回</button>
    </div>
    <div
      v-if="canCancel && !error && phase !== 'immediate'"
      aria-hidden="true"
      class="outline-lines w-full max-w-3xl space-y-3 pt-3 motion-safe:animate-pulse"
    >
      <div class="mb-7 ml-auto h-8 w-2/5" />
      <div class="h-3 w-5/6" />
      <div class="h-3 w-full" />
      <div class="h-3 w-3/5" />
    </div>
  </div>
</template>

<style scoped>
.outline-lines > div {
  border-radius: var(--radius-lg);
  background: color-mix(in srgb, var(--text-muted) 12%, var(--bg-subtle));
}
</style>
