<script setup lang="ts">
import { computed, watch } from 'vue';
import { useQuotaValue } from '@/stores/usage';
import { useSettingsStore, useUsageStore } from '@/stores';

const props = withDefaults(
  defineProps<{
    branchId?: string | null;
    harnessId?: string;
    modelId?: string | null;
    mode?: 'all' | 'expanded' | 'collapsed';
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
const value = useQuotaValue(() => pool.value);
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
}

const metrics = computed<UsageMetric[]>(() => {
  const list: UsageMetric[] = [];
  if (props.mode === 'all' && props.showContext) {
    list.push({
      key: 'context',
      label: '上下文',
      percent: usageStore.getContextRemaining(props.branchId),
    });
  }
  list.push(
    {
      key: 'five_hour',
      label: '5h 剩余',
      percent: value('five_hour'),
    },
    {
      key: 'week',
      label: 'Week 剩余',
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
    list.push({ key: 'monthly', label: '月剩余', percent: value('monthly') });
  }
  const supported = list.filter(({ key }) => fields?.[key] !== false);
  if (selected.value?.source === 'gemini_key') supported.push({ key: 'five_hour', label: '额度', percent: null });
  if (props.mode === 'all' || !supported.length) return supported;

  // 先比较原始读数，再按显示精度取整。相等时保留排在前面的 5h。
  let lowest: UsageMetric | undefined;
  for (const item of supported) {
    if (item.percent === null) continue;
    if (item.percent < (lowest?.percent ?? Infinity)) lowest = item;
  }
  if (!lowest) return [{ ...supported[0], label: '额度', percent: null }];
  if (!includeMonth) return [lowest];
  const name = { context: '上下文', five_hour: '5 小时', week: '周', monthly: '月' }[lowest.key];
  return [{ ...lowest, label: name + '额度最低' }];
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
        : 'flex flex-wrap items-center gap-x-2.5 gap-y-1 text-[12px] leading-none'
    "
    :aria-label="mode === 'all' ? '实时上下文与额度余量' : '剩余额度'"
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
          <template v-if="item.percent === null">
            <span
              v-if="mode === 'collapsed'"
              class="h-1.5 w-14 rounded-full border border-dashed border-[var(--text-muted)]"
              role="img"
              aria-label="额度暂不可用"
            />
            <span v-else class="text-[var(--text-muted)]" data-testid="usage-value">暂不可用</span>
          </template>

          <template v-else>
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
          </template>
        </span>
      </div>
    </template>
  </div>
</template>
