<script setup lang="ts">
import { computed } from 'vue';

const props = withDefaults(
  defineProps<{
    percent: number;
    historical?: boolean;
    label: string;
  }>(),
  { historical: false },
);

const RING_RADIUS = 6;
const RING_CIRCUMFERENCE = 2 * Math.PI * RING_RADIUS;

const roundedPercent = computed<number>(() =>
  Math.min(100, Math.max(0, Math.round(props.percent))),
);

const strokeDashoffset = computed<number>(
  () => RING_CIRCUMFERENCE * (1 - roundedPercent.value / 100),
);

const ringStrokeVar = computed<string>(() => {
  const suffix = props.historical ? '-muted' : '';
  // 与上下文、5h / Week 剩余额度保持一致的四档阈值：<10% 红，<25% 橙，<50% 黄，>=50% 绿
  if (props.percent < 10) return `var(--status-danger${suffix})`;
  if (props.percent < 25) return `var(--status-orange${suffix})`;
  if (props.percent < 50) return `var(--status-caution${suffix})`;
  return `var(--status-success${suffix})`;
});
</script>

<template>
  <svg
    width="15"
    height="15"
    viewBox="0 0 16 16"
    fill="none"
    role="progressbar"
    :aria-label="label"
    :aria-valuenow="roundedPercent"
    aria-valuemin="0"
    aria-valuemax="100"
    class="shrink-0"
  >
    <circle
      cx="8"
      cy="8"
      :r="RING_RADIUS"
      :stroke="
        roundedPercent === 0
          ? historical
            ? 'var(--status-danger-muted)'
            : 'var(--status-danger)'
          : 'var(--border-default)'
      "
      stroke-width="2"
    />
    <circle
      v-if="roundedPercent > 0"
      cx="8"
      cy="8"
      :r="RING_RADIUS"
      :stroke="ringStrokeVar"
      stroke-width="2"
      stroke-linecap="round"
      :stroke-dasharray="RING_CIRCUMFERENCE.toFixed(2)"
      :stroke-dashoffset="strokeDashoffset.toFixed(2)"
      transform="rotate(-90 8 8)"
    />
  </svg>
</template>
