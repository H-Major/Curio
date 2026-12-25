<script setup lang="ts">
import { computed, watch } from 'vue';
import { useQuotaValue } from '@/stores/usage';
import { useSettingsStore, useUsageStore } from '@/stores';
import RemainingRing from './RemainingRing.vue';

const props = withDefaults(
  defineProps<{
    branchId?: string | null;
    harnessId?: string;
    modelId?: string | null;
    mode?: 'all' | 'expanded' | 'collapsed' | 'summary';
    showContext?: boolean;
    stacked?: boolean;
  }>(),
  {
    branchId: null,
    harnessId: undefined,
    modelId: null,
    mode: 'all',
    showContext: true,
    stacked: false,
  },
);

const usageStore = useUsageStore();
const settingsStore = useSettingsStore();
const selected = computed(() =>
  settingsStore.harness(props.harnessId)?.models.find((m) => m.id === props.modelId),
);
const fields = computed(() => selected.value?.supported_usage_fields ??
  settingsStore.harness(props.harnessId)?.supported_usage_fields);
const reportsQuota = computed(() => fields.value?.five_hour || fields.value?.week || fields.value?.monthly);
const pool = computed(() => {
  if (settingsStore.accountCapabilities || selected.value?.pool_id ||
      (props.modelId && selected.value?.connection_id)) {
    return usageStore.quotaFor(props.branchId ?? '', selected.value?.pool_id ?? props.harnessId + ':pending');
  }
  return props.branchId ? usageStore.quotaFor(props.branchId) : usageStore.quota;
});
const { value, historical } = useQuotaValue(() => pool.value);
watch(
  () => props.mode === 'expanded' && props.harnessId && reportsQuota.value &&
    selected.value?.pool_id && props.branchId,
  (branchId) => {
    if (branchId) void usageStore.fetchBranchUsage(branchId);
  },
  { immediate: true },
);

interface UsageMetric {
  key: 'context' | 'five_hour' | 'week' | 'monthly';
  label: string;
  percent: number | null;
  historical?: boolean;
}

type Reading = UsageMetric & { percent: number };

const metrics = computed<Reading[]>(() => {
  // 加号菜单只读取所选模型的额度池，首问也不能回退到上次使用的账号。
  if (props.mode === 'summary' && (!selected.value?.available || !selected.value.pool_id)) return [];
  const list: UsageMetric[] = [];
  if (props.mode === 'all' && props.showContext) {
    list.push({
      key: 'context',
      label: '剩余容量',
      percent: usageStore.getContextRemaining(props.branchId),
    });
  }
  list.push(
    {
      key: 'five_hour',
      label: '5 小时剩余',
      percent: value('five_hour'),
    },
    {
      key: 'week',
      label: '本周剩余',
      percent: value('week'),
    },
  );
  const fields =
    pool.value.supported_usage_fields ??
    selected.value?.supported_usage_fields ??
    settingsStore.harness(props.harnessId)?.supported_usage_fields;
  const includeMonth = fields?.monthly === true &&
    (selected.value?.supported_usage_fields?.monthly ?? settingsStore.harness(props.harnessId)?.supported_usage_fields.monthly ?? false);
  if (includeMonth) {
    list.push({ key: 'monthly', label: '本月剩余', percent: value('monthly') });
  }
  const supported = list.filter(
    (item): item is Reading => fields?.[item.key] !== false && Number.isFinite(item.percent),
  );
  if (props.mode === 'all' || !supported.length) return supported;

  // 先比较原始读数，再按显示精度取整。相等时保留排在前面的 5h。
  const lowest = supported.reduce((a, b) => (a.percent <= b.percent ? a : b));
  if (!includeMonth && props.mode !== 'summary') return [lowest];
  const name = { context: '剩余容量', five_hour: '5 小时', week: '本周', monthly: '本月' }[
    lowest.key
  ];
  return [{
    ...lowest,
    historical: lowest.key !== 'context' && historical(lowest.key),
    label: props.mode === 'summary' ? name : name + '剩余最低',
  }];
});

type UsageLevel = 'danger' | 'warning' | 'caution' | 'normal';

function getLevel(percent: number): UsageLevel {
  // 上下文、5h 与 Week 剩余额度统一四档：低于 10% 红，低于 25% 橙，低于 50% 黄，否则绿
  if (percent < 10) return 'danger';
  if (percent < 25) return 'warning';
  if (percent < 50) return 'caution';
  return 'normal';
}

function trackClass(percent: number): string {
  if (props.mode === 'collapsed') {
    return percent === 0
      ? 'h-1.5 w-14 border border-[var(--status-danger-muted)]'
      : 'h-1.5 w-14 bg-[var(--border-default)]';
  }
  const size = props.stacked ? 'h-1.5 w-12' : 'h-1 w-[var(--quota-track-width,2.5rem)]';
  if (percent === 0) return `${size} border border-[var(--status-danger)] bg-transparent`;
  const background = props.stacked ? 'bg-[var(--border-default)]/55' : 'bg-[var(--bg-subtle)]';
  return `${size} border border-transparent ${background}`;
}

function barColorClass(level: UsageLevel): string {
  if (level === 'danger') return 'bg-[var(--status-danger)]';
  if (level === 'warning') return 'bg-[var(--status-orange)]';
  if (level === 'caution') return 'bg-[var(--status-caution)]';
  return 'bg-[var(--status-success)]';
}

function textColorClass(level: UsageLevel): string {
  if (level === 'danger') return 'text-[var(--status-danger)] font-medium';
  if (level === 'warning') return 'text-[var(--status-orange)] font-medium';
  if (level === 'caution') return 'text-[var(--status-caution)] font-medium';
  return 'text-[var(--status-success)] font-medium';
}
</script>

<template>
  <template v-if="mode === 'summary'">
    <span v-if="metrics[0]" class="inline-flex items-center gap-2 tabular-nums">
      <RemainingRing
        :percent="metrics[0].percent"
        :historical="metrics[0].historical"
        :label="metrics[0].label"
      />
      <span v-if="metrics[0].historical" title="上次读数，可能已变化">上次</span>
      {{ metrics[0].label }}
      <span :class="metrics[0].historical ? 'text-[var(--text-muted)]' : textColorClass(getLevel(metrics[0].percent))">
        {{ Math.round(metrics[0].percent) }}%
      </span>
    </span>
    <span v-else>—</span>
  </template>
  <div
    v-else-if="metrics.length"
    :class="
      stacked
        ? 'flex flex-col gap-2 text-[11px] leading-none'
        : 'flex flex-wrap items-center gap-x-2.5 gap-y-1 text-[12px] leading-none'
    "
    :aria-label="mode === 'all' ? '对话容量与剩余额度' : '剩余额度'"
  >
    <template v-for="(item, idx) in metrics" :key="item.key">
      <span v-if="idx > 0 && !stacked" class="text-[var(--border-default)]" aria-hidden="true"
        >|</span
      >
      <div
        :class="
          stacked
            ? 'flex w-full items-center justify-between gap-2'
            : 'inline-flex items-center gap-1.5'
        "
        :data-testid="`usage-item-${item.key}`"
        :data-level="getLevel(item.percent)"
      >
        <span v-if="mode !== 'collapsed'" class="shrink-0 text-[var(--text-secondary)]">
          {{ item.label }}
        </span>

        <span class="inline-flex shrink-0 items-center gap-2">
          <span
            v-if="mode !== 'collapsed'"
            class="tabular-nums"
            :class="textColorClass(getLevel(item.percent))"
            data-testid="usage-value"
          >
            {{ Math.round(item.percent) }}%
          </span>
          <span
            class="inline-block overflow-hidden rounded-full"
            :class="trackClass(item.percent)"
            role="progressbar"
            :aria-label="item.label"
            :aria-valuenow="Math.round(item.percent)"
            aria-valuemin="0"
            aria-valuemax="100"
          >
            <span
              v-if="item.percent > 0"
              class="block h-full rounded-full transition-all duration-150"
              :class="[
                barColorClass(getLevel(item.percent)),
                mode === 'collapsed' && 'opacity-65',
              ]"
              :style="{ width: `${Math.min(100, Math.max(0, item.percent))}%` }"
            />
          </span>
        </span>
      </div>
    </template>
  </div>
</template>
