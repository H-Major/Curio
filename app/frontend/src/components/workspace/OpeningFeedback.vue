<script setup lang="ts">
import { LoaderCircle } from 'lucide-vue-next';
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
    <div
      class="flex max-w-full items-center gap-2 rounded-full bg-[var(--bg-surface)] px-3 py-1.5 shadow-[var(--shadow-popover)]"
      :class="{ 'text-[var(--status-danger)]': error }"
    >
      <LoaderCircle
        v-if="!error"
        :size="15"
        aria-hidden="true"
        class="shrink-0 motion-safe:animate-spin"
      />
      <span class="truncate" role="status">{{
        error || '正在打开' + (title || '会话') + '…'
      }}</span>
      <button v-if="error || phase === 'long'" class="shrink-0 underline" @click="$emit('retry')">
        重新加载
      </button>
      <button
        v-if="canCancel && (error || phase === 'long')"
        class="shrink-0 underline"
        @click="$emit('cancel')"
      >
        返回
      </button>
    </div>
    <div
      v-if="!error && phase !== 'immediate'"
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
