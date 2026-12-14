<script setup lang="ts">
import { computed } from 'vue';
import { useUsageStore } from '@/stores';

const props = withDefaults(
  defineProps<{
    branchId?: string | null;
    showContext?: boolean;
  }>(),
  {
    branchId: null,
    showContext: true,
  },
);

const usageStore = useUsageStore();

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
  return list;
});

function getLevel(percent: number | null): 'unavailable' | 'danger' | 'warning' | 'normal' {
  if (percent === null || percent === undefined || Number.isNaN(percent)) return 'unavailable';
  if (percent < 10) return 'danger';
  if (percent < 20) return 'warning';
  return 'normal';
}

function barColorClass(level: ReturnType<typeof getLevel>): string {
  if (level === 'danger') return 'bg-[var(--status-danger)]';
  if (level === 'warning') return 'bg-[var(--status-warning)]';
  return 'bg-[var(--status-success)]';
}

function textColorClass(level: ReturnType<typeof getLevel>): string {
  if (level === 'unavailable') return 'text-[var(--text-muted)]';
  if (level === 'danger') return 'text-[var(--status-danger)] font-medium';
  if (level === 'warning') return 'text-[var(--status-warning)] font-medium';
  return 'text-[var(--text-secondary)]';
}
</script>

<template>
  <div
    class="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-[11px] leading-none"
    aria-label="实时上下文与额度余量"
  >
    <template v-for="(item, idx) in metrics" :key="item.key">
      <span v-if="idx > 0" class="text-[var(--border-default)]" aria-hidden="true">|</span>
      <div
        class="inline-flex items-center gap-1.5"
        :data-testid="`usage-item-${item.key}`"
        :data-level="getLevel(item.percent)"
      >
        <span class="text-[var(--text-secondary)]">{{ item.label }}</span>

        <template v-if="item.percent === null">
          <span class="text-[var(--text-muted)]" data-testid="usage-value">暂不可用</span>
        </template>

        <template v-else>
          <span :class="textColorClass(getLevel(item.percent))" data-testid="usage-value">
            {{ Math.round(item.percent) }}%
          </span>
          <!-- 迷你胶囊进度条：40px 宽，4px 高，真实零值展示红色空条 -->
          <span
            class="inline-block h-1 w-10 overflow-hidden rounded-full border"
            :class="
              item.percent === 0
                ? 'border-[var(--status-danger)] bg-transparent'
                : 'border-transparent bg-[var(--bg-subtle)]'
            "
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
      </div>
    </template>
  </div>
</template>
