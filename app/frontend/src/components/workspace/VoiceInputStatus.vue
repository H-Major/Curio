<script setup lang="ts">
import { computed } from 'vue';

const props = defineProps<{
  phase: 'idle' | 'starting' | 'recording' | 'finishing';
  seconds: number;
  levels: number[];
  slipping: boolean;
}>();
const label = computed(() => {
  if (props.slipping) return '松开取消';
  if (props.phase === 'starting') return '正在打开麦克风…';
  if (props.phase === 'finishing') return '正在识别…';
  return '录音中';
});
const pad = (n: number) => String(n).padStart(2, '0');
</script>

<template>
  <div
    class="flex h-9 min-w-0 items-center justify-center gap-3 text-xs"
    :class="slipping ? 'text-[var(--status-danger)]' : 'text-[var(--text-secondary)]'"
  >
    <span role="status" :class="phase === 'recording' && !slipping ? 'sr-only' : 'truncate'">
      {{ label }}
    </span>
    <template v-if="phase === 'recording'">
      <div
        aria-hidden="true"
        class="flex h-6 min-w-0 max-w-60 flex-1 items-center justify-center gap-0.5 overflow-hidden"
        :class="{ 'text-[var(--accent-primary)]': !slipping }"
      >
        <span
          v-for="i in 24"
          :key="i"
          class="max-w-1 flex-1 rounded-full bg-current"
          :style="{ height: 2 + (levels[i - 1] ?? 0) * 20 + 'px' }"
        />
      </div>
      <span class="shrink-0 tabular-nums"
        >{{ pad(Math.floor(seconds / 60)) }}:{{ pad(seconds % 60) }}</span
      >
    </template>
  </div>
</template>
