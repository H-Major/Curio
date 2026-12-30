<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';

import { computed } from 'vue';

const tr = useDisplayText();

const props = defineProps<{
  phase: 'idle' | 'starting' | 'recording' | 'finishing';
  seconds: number;
  levels: number[];
  slipping: boolean;
}>();
const label = computed(() => {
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
    <span role="status" :class="phase === 'recording' ? 'sr-only' : 'truncate'">
      {{ tr(label) }}
    </span>
    <template v-if="phase === 'recording'">
      <div
        aria-hidden="true"
        class="voice-waveform flex h-6 min-w-0 max-w-60 flex-1 items-center justify-center gap-0.5 overflow-hidden"
        :class="{ 'text-[var(--accent-primary)]': !slipping }"
      >
        <span
          v-for="i in 24"
          :key="i"
          class="h-[22px] max-w-1 flex-1 origin-center rounded-full bg-current transition-transform duration-75 ease-linear motion-reduce:transition-none"
          :style="{ transform: `scaleY(${(2 + (levels[i - 1] ?? 0) * 20) / 22})` }"
        />
      </div>
      <slot name="timer">
        <span class="shrink-0 tabular-nums"
          >{{ pad(Math.floor(seconds / 60)) }}:{{ pad(seconds % 60) }}</span
        >
      </slot>
    </template>
  </div>
</template>
