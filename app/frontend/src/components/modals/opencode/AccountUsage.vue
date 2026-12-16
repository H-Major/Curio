<script setup lang="ts">
import { computed } from 'vue';
import { useQuotaValue, useUsageStore } from '@/stores/usage';
import { GO_WARNING } from '@/lib/opencode';
import { formatDateTime } from '@/lib/utils';
import type { OpenCodeConnection } from '@/types/opencode';

const props = defineProps<{ connection: OpenCodeConnection }>();
const usage = useUsageStore();
const quota = computed(() => {
  const q = props.connection.quota;
  if (!q) return null;
  const current = usage.quotaFor('', q.pool_id);
  return current.seq > q.seq ? current : q;
});
const value = useQuotaValue(() => quota.value);
const windows = computed(() => {
  const q = quota.value;
  return [
    { label: '5 小时', value: value('five_hour'), reset: q?.resets_at?.five_hour },
    { label: '周', value: value('week'), reset: q?.resets_at?.week },
    { label: '月', value: value('monthly'), reset: q?.resets_at?.monthly },
  ];
});
</script>

<template>
  <section class="space-y-1.5 leading-relaxed">
    <div class="flex flex-wrap items-center justify-between gap-1 font-medium">
      <span
        >Go ·
        {{
          connection.go === 'present'
            ? '订阅剩余'
            : connection.go === 'absent'
              ? '未检测到订阅'
              : '订阅状态未知'
        }}</span
      >
      <a
        href="https://opencode.ai/console"
        target="_blank"
        rel="noopener noreferrer"
        class="text-[var(--accent-primary)] hover:underline"
        >打开 Console ↗</a
      >
    </div>
    <div
      v-if="connection.go !== 'absent'"
      class="grid grid-cols-3 gap-1 rounded-md bg-[var(--bg-subtle)] p-2"
    >
      <div v-for="w in windows" :key="w.label" class="min-w-0">
        <div class="text-[var(--text-secondary)]">{{ w.label }}</div>
        <div
          class="font-semibold tabular-nums"
          :class="{ 'text-[var(--status-danger)]': w.value === 0 }"
        >
          {{ w.value == null ? '暂不可用' : Math.round(w.value) + '%' }}
        </div>
        <div v-if="w.reset && w.value != null" class="text-[11px] text-[var(--text-muted)]">
          {{ formatDateTime(new Date(w.reset).toISOString()) }} 重置
        </div>
      </div>
    </div>
    <p class="text-[var(--status-warning)]">{{ GO_WARNING }}</p>
    <p>Zen · 按量扣工作区余额。请在 Console 查看余额、预算和自动充值设置。</p>
    <p v-for="(b, i) in connection.budgets" :key="i" class="text-[var(--text-secondary)]">
      {{ b.shared ? '共享' : '个人' }}月预算（{{ b.coverage === 'all' ? '全部服务' : '指定模型' }}）
      {{ b.per_model ? '单模型最高用量' : '已用' }} $ {{ b.spent }} / $ {{ b.limit }}
      <span v-if="b.resets_at">{{ formatDateTime(new Date(b.resets_at).toISOString()) }} 重置</span>
    </p>
  </section>
</template>
