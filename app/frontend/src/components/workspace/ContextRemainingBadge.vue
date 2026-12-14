<script setup lang="ts">
import { computed } from 'vue';
import { useUsageStore } from '@/stores';

const props = defineProps<{
  branchId: string | null;
}>();

const usageStore = useUsageStore();

const RING_RADIUS = 6;
const RING_CIRCUMFERENCE = 2 * Math.PI * RING_RADIUS;

const reading = computed(() =>
  props.branchId ? usageStore.contextByBranch[props.branchId] : undefined,
);
const percent = computed(
  () => reading.value?.remaining_percent ?? reading.value?.last_remaining_percent ?? null,
);
const historical = computed(
  () => reading.value?.remaining_percent == null && percent.value !== null,
);

type ContextLevel = 'unavailable' | 'danger' | 'warning' | 'caution' | 'normal';

const level = computed<ContextLevel>(() => {
  const val = percent.value;
  if (val === null || val === undefined || Number.isNaN(val)) return 'unavailable';
  // 与 5h / Week 剩余额度保持一致的四档阈值：<10% 红，<25% 橙，<50% 黄，>=50% 绿
  if (val < 10) return 'danger';
  if (val < 25) return 'warning';
  if (val < 50) return 'caution';
  return 'normal';
});

const roundedPercent = computed<number>(() =>
  percent.value === null ? 0 : Math.min(100, Math.max(0, Math.round(percent.value))),
);

const strokeDashoffset = computed<number>(
  () => RING_CIRCUMFERENCE * (1 - roundedPercent.value / 100),
);

const ringStrokeVar = computed<string>(() => {
  const suffix = historical.value ? '-muted' : '';
  if (level.value === 'danger') return `var(--status-danger${suffix})`;
  if (level.value === 'warning') return `var(--status-orange${suffix})`;
  if (level.value === 'caution') return `var(--status-caution${suffix})`;
  return `var(--status-success${suffix})`;
});

const pillClass = computed<string>(() => {
  if (level.value === 'unavailable') {
    return 'border-dashed border-[var(--border-default)] bg-transparent text-[var(--text-muted)]';
  }
  if (historical.value) {
    return 'border-[var(--border-default)]/80 bg-[var(--bg-subtle)]/45 text-[var(--text-muted)]';
  }
  if (level.value === 'danger') {
    return 'border-[var(--status-danger)]/40 bg-[var(--status-danger-soft)] text-[var(--status-danger)] font-medium';
  }
  if (level.value === 'warning') {
    return 'border-[var(--status-orange)]/40 bg-[var(--status-orange-soft)] text-[var(--status-orange)] font-medium';
  }
  if (level.value === 'caution') {
    return 'border-[var(--status-caution)]/40 bg-[var(--status-caution-soft)] text-[var(--status-caution)] font-medium';
  }
  return 'border-[var(--border-default)] bg-[var(--bg-subtle)]/75 text-[var(--text-secondary)]';
});
</script>

<template>
  <div
    class="inline-flex shrink-0 items-center gap-1.5 rounded-full border px-2 py-0.5 text-[11px] leading-none"
    :class="pillClass"
    data-testid="context-remaining-badge"
    :data-branch-id="branchId ?? ''"
    :data-level="level"
    :data-historical="String(historical)"
    :title="
      percent === null
        ? '当前分支上下文剩余：暂不可用'
        : historical
          ? '上次会话的实测剩余量，等待当前会话上报'
          : `当前分支上下文剩余 ${roundedPercent}%`
    "
  >
    <!-- 环形微缩进度圈（与底部 5h/Week 水平胶囊进度条视觉区分） -->
    <svg
      v-if="percent === null"
      width="14"
      height="14"
      viewBox="0 0 16 16"
      fill="none"
      aria-hidden="true"
      class="shrink-0"
    >
      <circle
        cx="8"
        cy="8"
        :r="RING_RADIUS"
        stroke="var(--text-muted)"
        stroke-width="1.6"
        stroke-dasharray="3 2.5"
      />
    </svg>
    <svg
      v-else
      width="14"
      height="14"
      viewBox="0 0 16 16"
      fill="none"
      role="progressbar"
      aria-label="上下文剩余"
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

    <span>上下文</span>
    <span class="tabular-nums" data-testid="context-remaining-value">
      {{ percent === null ? '暂不可用' : `${roundedPercent}%` }}
    </span>
  </div>
</template>
