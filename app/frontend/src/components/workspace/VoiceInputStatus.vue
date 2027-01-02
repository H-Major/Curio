<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';

import { computed, ref, watch } from 'vue';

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

const waveform = ref<HTMLElement>();
const barCount = ref(Math.max(2, props.levels.length));
watch(waveform, (el, _, cleanup) => {
  if (!el || typeof ResizeObserver === 'undefined') return;
  const observer = new ResizeObserver(([entry]) => {
    // 每根柱约 4 px，柱间距 2 px。只测量扣除计时和留白后的空间。
    barCount.value = Math.max(2, Math.round((entry.contentRect.width + 2) / 6));
  });
  observer.observe(el);
  cleanup(() => observer.disconnect());
});

// 在相邻音量样本间插值，让不同宽度显示同一段录音。
const bars = computed(() => {
  const { levels } = props;
  return Array.from({ length: barCount.value }, (_, i) => {
    const position = (i * (levels.length - 1)) / (barCount.value - 1);
    const left = Math.floor(position);
    const start = levels[left] ?? 0;
    return start + ((levels[left + 1] ?? start) - start) * (position - left);
  });
});
</script>

<template>
  <div
    class="flex h-9 min-w-0 items-center justify-center gap-3 text-xs"
    :class="[
      slipping ? 'text-[var(--status-danger)]' : 'text-[var(--text-secondary)]',
      { 'px-[4%]': phase === 'recording' },
    ]"
  >
    <span role="status" :class="phase === 'recording' ? 'sr-only' : 'truncate'">
      {{ tr(label) }}
    </span>
    <template v-if="phase === 'recording'">
      <div
        ref="waveform"
        aria-hidden="true"
        class="voice-waveform flex h-6 min-w-0 flex-1 items-center gap-[2px] overflow-hidden"
        :class="{ 'text-[var(--accent-primary)]': !slipping }"
      >
        <span
          v-for="(level, i) in bars"
          :key="i"
          class="h-[22px] flex-1 origin-center rounded-full bg-current transition-transform duration-75 ease-linear motion-reduce:transition-none"
          :style="{ transform: `scaleY(${(2 + level * 20) / 22})` }"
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
