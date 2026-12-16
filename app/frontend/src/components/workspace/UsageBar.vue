<script setup lang="ts">
import { computed } from 'vue';
import { useSettingsStore, useUsageStore } from '@/stores';

const props = withDefaults(
  defineProps<{
    branchId?: string | null;
    showContext?: boolean;
    stacked?: boolean;
  }>(),
  {
    branchId: null,
    showContext: true,
    stacked: false,
  },
);

const usageStore = useUsageStore();
const settingsStore = useSettingsStore();

interface UsageMetric {
  key: 'context' | 'five_hour' | 'week';
  label: string;
  percent: number | null;
}

const metrics = computed<UsageMetric[]>(() => {
  const list: UsageMetric[] = [];
  if (props.showContext) {
    list.push({
      key: 'context',
      label: '上下文剩余',
      percent: usageStore.getContextRemaining(props.branchId),
    });
  }
  list.push(
    {
      key: 'five_hour',
      label: '5h 剩余',
      percent: usageStore.quota.five_hour_percent,
    },
    {
      key: 'week',
      label: 'Week 剩余',
      percent: usageStore.quota.week_percent,
    },
  );
  const fields = usageStore.quota.supported_usage_fields ?? settingsStore.capabilities?.supported_usage_fields;
  return list.filter(({ key }) => fields?.[key] !== false);
});

type UsageLevel = 'unavailable' | 'danger' | 'warning' | 'caution' | 'normal';

function getLevel(percent: number | null): UsageLevel {
  if (percent === null || percent === undefined || Number.isNaN(percent)) return 'unavailable';
  // 上下文、5h 与 Week 剩余额度统一四档：低于 10% 红，低于 25% 橙，低于 50% 黄，否则绿
  if (percent < 10) return 'danger';
  if (percent < 25) return 'warning';
  if (percent < 50) return 'caution';
  return 'normal';
}

function barColorClass(level: UsageLevel): string {
  if (level === 'danger') return 'bg-[var(--status-danger)]';
  if (level === 'warning') return 'bg-[var(--status-orange)]';
  if (level === 'caution') return 'bg-[var(--status-caution)]';
  return 'bg-[var(--status-success)]';
}

function textColorClass(level: UsageLevel): string {
  if (level === 'unavailable') return 'text-[var(--text-muted)]';
  if (level === 'danger') return 'text-[var(--status-danger)] font-medium';
  if (level === 'warning') return 'text-[var(--status-orange)] font-medium';
  if (level === 'caution') return 'text-[var(--status-caution)] font-medium';
  return 'text-[var(--status-success)] font-medium';
}
</script>

<template>
  <div
    v-if="metrics.length"
    :class="
      stacked
        ? 'flex flex-col gap-2 text-[11px] leading-none'
        : 'flex flex-wrap items-center gap-x-2.5 gap-y-1 text-[11px] leading-none'
    "
    aria-label="实时上下文与额度余量"
  >
    <template v-for="(item, idx) in metrics" :key="item.key">
      <span v-if="idx > 0 && !stacked" class="text-[var(--border-default)]" aria-hidden="true">|</span>
      <div
        :class="
          stacked
            ? 'flex w-full items-center justify-between gap-2'
            : 'inline-flex items-center gap-1.5'
        "
        :data-testid="`usage-item-${item.key}`"
        :data-level="getLevel(item.percent)"
      >
        <span class="shrink-0 text-[var(--text-secondary)]">{{ item.label }}</span>

        <span class="inline-flex shrink-0 items-center gap-2">
          <template v-if="item.percent === null">
            <span class="text-[var(--text-muted)]" data-testid="usage-value">暂不可用</span>
          </template>

          <template v-else>
            <span
              class="tabular-nums"
              :class="textColorClass(getLevel(item.percent))"
              data-testid="usage-value"
            >
              {{ Math.round(item.percent) }}%
            </span>
            <!-- 迷你胶囊进度条：真实零值展示红色空条 -->
            <span
              class="inline-block overflow-hidden rounded-full border"
              :class="[
                stacked ? 'h-1.5 w-12' : 'h-1 w-10',
                item.percent === 0
                  ? 'border-[var(--status-danger)] bg-transparent'
                  : stacked
                    ? 'border-transparent bg-[var(--border-default)]/55'
                    : 'border-transparent bg-[var(--bg-subtle)]',
              ]"
              role="progressbar"
              :aria-label="item.label"
              :aria-valuenow="Math.round(item.percent)"
              aria-valuemin="0"
              aria-valuemax="100"
            >
              <span
                v-if="item.percent > 0"
                class="block h-full rounded-full transition-all duration-150"
                :class="barColorClass(getLevel(item.percent))"
                :style="{ width: `${Math.min(100, Math.max(0, item.percent))}%` }"
              />
            </span>
          </template>
        </span>
      </div>
    </template>
  </div>
</template>
