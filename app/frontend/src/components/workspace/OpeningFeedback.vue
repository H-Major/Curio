<script setup lang="ts">
import ContentSkeleton from '@/components/ui/ContentSkeleton.vue';
import { useWaitPhase } from '@/composables/useWaitPhase';

const props = defineProps<{
  started: number;
  error?: string;
  canCancel?: boolean;
}>();
defineEmits<{ retry: []; cancel: [] }>();
const phase = useWaitPhase(() => (props.error ? undefined : props.started));
</script>

<template>
  <div
    data-testid="opening-feedback"
    class="absolute inset-0 z-20 flex flex-col items-center gap-5 overflow-hidden px-4 py-4 text-xs text-[var(--text-secondary)] sm:px-6"
    :class="phase !== 'immediate' ? 'bg-[var(--bg-canvas)]' : 'pointer-events-none'"
  >
    <div v-if="error" class="flex max-w-full shrink-0 items-center gap-3">
      <span role="alert" class="break-words text-[var(--status-danger)]">{{ error }}</span>
      <button class="shrink-0 underline" @click="$emit('retry')">重试</button>
      <button v-if="canCancel" class="shrink-0 underline" @click="$emit('cancel')">返回</button>
    </div>
    <div
      v-if="canCancel && !error"
      aria-busy="true"
      class="min-h-0 w-full max-w-[var(--reading-max-width)] flex-1"
    >
      <ContentSkeleton v-if="phase !== 'immediate'" shape="conversation" class="h-full" />
    </div>
  </div>
</template>
