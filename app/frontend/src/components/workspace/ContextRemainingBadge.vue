<script setup lang="ts">
import { computed } from 'vue';
import { useBranchStore, useUsageStore } from '@/stores';

const props = defineProps<{
  branchId: string | null;
}>();

const usageStore = useUsageStore();
const branchStore = useBranchStore();

const RING_RADIUS = 6;
const RING_CIRCUMFERENCE = 2 * Math.PI * RING_RADIUS;

const reading = computed(() => {
  // 首页和子首问都没有自己的分支，不能借用父分支的读数。
  if (!props.branchId) return { percent: 100, source: 'initial' };
  const generation = branchStore.branchesById[props.branchId]?.session_generation;
  const context = usageStore.contextByBranch[props.branchId];
  if (context && generation !== undefined && generation > context.generation) {
    // 分支详情可能先于重建后的用量快照到达。
    return context.generation > 0 ? { percent: 100, source: 'initial' } : null;
  }
  if (context?.remaining_percent != null)
    return { percent: context.remaining_percent, source: 'live' };
  if (context?.last_remaining_percent != null)
    return { percent: context.last_remaining_percent, source: 'history' };
  if (context?.initial || (context?.generation ?? generation) === 0)
    return { percent: 100, source: 'initial' };
  return null;
});
const percent = computed(() => reading.value?.percent ?? null);
const historical = computed(() => reading.value?.source === 'history');

type ContextLevel = 'danger' | 'warning' | 'caution' | 'normal';

const level = computed<ContextLevel | null>(() => {
  const val = percent.value;
  if (val === null || !Number.isFinite(val)) return null;
  // 与 5h / Week 剩余额度保持一致的四档阈值：<10% 红，<25% 橙，<50% 黄，>=50% 绿
  if (val < 10) return 'danger';
  if (val < 25) return 'warning';
  if (val < 50) return 'caution';
  return 'normal';
});

const roundedPercent = computed<number>(() =>
  percent.value === null ? 0 : Math.min(100, Math.max(0, Math.round(percent.value))),
);

const hint = computed(() => {
  if (reading.value?.source === 'initial') return '新会话初始容量，等待首次用量上报';
  if (historical.value) return '本会话上次的剩余容量，正在等待最新数据';
  return `当前对话剩余容量 ${roundedPercent.value}%`;
});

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
    v-if="level"
    class="inline-flex shrink-0 items-center gap-1.5 rounded-full border px-2 py-0.5 text-[12px] leading-none"
    :class="pillClass"
    data-testid="context-remaining-badge"
    :data-branch-id="branchId ?? ''"
    :data-level="level"
    :data-historical="String(historical)"
    :title="hint"
  >
    <svg
      width="15"
      height="15"
      viewBox="0 0 16 16"
      fill="none"
      role="progressbar"
      aria-label="剩余容量"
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

    <span>剩余容量</span>
    <span class="tabular-nums" data-testid="context-remaining-value">
      {{ roundedPercent }}%
    </span>
  </div>
  <slot v-else />
</template>
