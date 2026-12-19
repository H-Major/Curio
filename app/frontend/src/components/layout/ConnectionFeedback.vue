<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { useWaitPhase } from '@/composables/useWaitPhase';
import { useRunStore } from '@/stores';

const props = defineProps<{ syncing: boolean; error: string }>();
const emit = defineEmits<{ retry: [] }>();
const runs = useRunStore();
const since = ref<number>();
const disconnected = computed(
  () => runs.wsState === 'reconnecting' || runs.wsState === 'disconnected',
);
const failure = computed(() => Object.keys(runs.syncFailures)[0]);
watch(
  () => props.syncing || disconnected.value,
  (busy) => {
    since.value = busy ? performance.now() : undefined;
  },
  { immediate: true },
);
const phase = useWaitPhase(() => since.value);
const label = computed(() => {
  if (props.error) return props.error;
  if (failure.value) return '对话同步失败';
  if (phase.value !== 'slow' && phase.value !== 'long') return '';
  return disconnected.value ? '实时连接中断，正在重连' : '正在同步…';
});
</script>

<template>
  <div
    v-if="label"
    role="status"
    class="pointer-events-none fixed inset-x-0 top-14 z-[95] mx-auto flex w-fit max-w-[90%] items-center gap-2 rounded-full bg-[var(--bg-surface)] px-4 py-1.5 text-xs text-[var(--text-secondary)] shadow-[var(--shadow-popover)]"
  >
    <span class="truncate">{{ label }}</span>
    <button
      v-if="failure || error || (phase === 'long' && !disconnected)"
      type="button"
      class="pointer-events-auto shrink-0 underline"
      @click="failure ? runs.retrySync(failure) : emit('retry')"
    >
      重新同步
    </button>
  </div>
</template>
