import { isAdapter } from '@/lib/personal';
import { useDevicePreferences } from '@/lib/devicePreferences';
import { ref, watchEffect } from 'vue';
import { defineStore } from 'pinia';
import { getApiClient } from '@/api/transport';
import type { QuotaUsage, UsageSnapshot } from '@/types/api';

interface BranchContextEntry {
  last_remaining_percent?: number | null;
  generation: number;
  seq: number;
  remaining_percent: number | null;
}

type QuotaPoolState = Omit<QuotaUsage, 'pool_id'> & { pool_id: string | null };

// 服务端快照失效或窗口重置时停止显示旧值，即使此时 WS 已离线。
export function useQuotaValue(snapshot: () => QuotaPoolState | null) {
  const clock = ref(Date.now());
  const deadline = (field: string) =>
    Math.min(
      snapshot()?.expires_at?.[field] ?? Infinity,
      snapshot()?.resets_at?.[field] ?? Infinity,
    );
  watchEffect((cleanup) => {
    const now = Math.max(clock.value, Date.now());
    const end = Math.min(...['five_hour', 'week', 'monthly'].map(deadline).filter((t) => t > now));
    if (!Number.isFinite(end)) return;
    const timer = setTimeout(
      () => {
        clock.value = Date.now();
      },
      Math.min(end - now, 2_147_483_647),
    );
    cleanup(() => clearTimeout(timer));
  });
  return (field: 'five_hour' | 'week' | 'monthly') => {
    const reading =
      snapshot()?.[
        (field + '_percent') as 'five_hour_percent' | 'week_percent' | 'monthly_percent'
      ];
    return reading != null &&
      Number.isFinite(reading) &&
      reading >= 0 &&
      reading <= 100 &&
      deadline(field) > Math.max(clock.value, Date.now())
      ? reading
      : null;
  };
}

export const useUsageStore = defineStore('usage', () => {
  const device = useDevicePreferences();
  const contextByBranch = ref<Record<string, BranchContextEntry>>({});
  const pools = ref<Record<string, QuotaUsage>>({});
  const branchPool = ref<Record<string, string>>({});
  let generation = 0;
  const requests = new Map<string, number>();
  let allowedConnections: Set<string> | null = null;
  function allowed(pool: string) {
    const [harness, connection] = pool.split(':', 2);
    // Keep the old simulator's unscoped pools. Account quota must correspond
    // to a currently available personal connection, including Codex.
    if (device.legacy && (!connection || !isAdapter(harness))) return true;
    if (!connection) return false;
    if (device.legacy && harness === 'codex') return true;
    return allowedConnections?.has(harness + ':' + connection) ?? device.legacy;
  }
  function limitConnectionUsage(ids: Set<string>) {
    const restored = Object.entries(branchPool.value).filter(
      ([, pool]) => !allowed(pool) && ids.has(pool.split(':', 2).join(':')),
    );
    allowedConnections = ids;
    for (const pool of Object.keys(pools.value)) {
      if (!allowed(pool)) delete pools.value[pool];
    }
    if (quota.value.pool_id && !allowed(quota.value.pool_id)) {
      quota.value = { pool_id: null, seq: -1, five_hour_percent: null, week_percent: null };
    }
    for (const [branch] of restored) void fetchBranchUsage(branch);
  }
  function quotaFor(id: string, expected?: string | null): QuotaPoolState {
    return (
      pools.value[expected ?? branchPool.value[id]] ?? {
        pool_id: null,
        seq: -1,
        five_hour_percent: null,
        week_percent: null,
        supported_usage_fields: undefined,
      }
    );
  }
  const quota = ref<QuotaPoolState>({
    pool_id: null,
    seq: -1,
    five_hour_percent: null,
    week_percent: null,
  });

  function applyQuota(next: QuotaUsage) {
    if (!device.live()) return;
    if (!allowed(next.pool_id)) return;
    const prior = pools.value[next.pool_id];
    if (!prior || prior.seq <= next.seq) pools.value[next.pool_id] = next;
  }

  function applyUsageSnapshot(snapshot: UsageSnapshot): void {
    if (!device.live()) return;
    // 1. 按 branch_id + generation + context.seq 严格合并节点上下文余量
    const existingCtx = contextByBranch.value[snapshot.branch_id];
    if (
      !existingCtx ||
      snapshot.generation > existingCtx.generation ||
      (snapshot.generation === existingCtx.generation && snapshot.context.seq >= existingCtx.seq)
    ) {
      contextByBranch.value[snapshot.branch_id] = {
        generation: snapshot.generation,
        seq: snapshot.context.seq,
        remaining_percent: snapshot.context.remaining_percent,
        last_remaining_percent: snapshot.context.last_remaining_percent,
      };
    }

    const key = snapshot.quota.pool_id;
    applyQuota(snapshot.quota);
    if (!existingCtx || snapshot.generation >= existingCtx.generation)
      branchPool.value[snapshot.branch_id] = key;
    if (!allowed(key)) return;
    // 2. 按 pool_id + quota.seq 跨节点共享合并 5h 与 Week 额度
    if (
      quota.value.pool_id === null ||
      snapshot.quota.pool_id !== quota.value.pool_id ||
      snapshot.quota.seq >= quota.value.seq
    ) {
      quota.value = { ...snapshot.quota };
    }
  }

  async function fetchBranchUsage(branchId: string): Promise<UsageSnapshot | null> {
    const seq = ++generation;
    requests.set(branchId, seq);
    try {
      const snap = await getApiClient().getBranchUsage(branchId);
      if (!device.live() || requests.get(branchId) !== seq || snap.branch_id !== branchId) return null;
      applyUsageSnapshot(snap);
      return snap;
    } catch {
      return null;
    }
  }

  function getContextRemaining(branchId: string | null): number | null {
    if (!branchId) return null;
    return contextByBranch.value[branchId]?.remaining_percent ?? null;
  }

  function removeBranchContext(branchIds: string[]): void {
    for (const id of branchIds) {
      requests.delete(id);
      delete contextByBranch.value[id];
      delete branchPool.value[id];
    }
  }

  function resetAll(forgetConnections = false): void {
    if (forgetConnections) allowedConnections = new Set();
    requests.clear();
    contextByBranch.value = {};
    branchPool.value = {};
    pools.value = {};
    quota.value = {
      pool_id: null,
      seq: -1,
      five_hour_percent: null,
      week_percent: null,
    };
  }

  return {
    contextByBranch,
    quota,
    quotaFor,
    limitConnectionUsage,
    applyQuota,
    applyUsageSnapshot,
    fetchBranchUsage,
    getContextRemaining,
    removeBranchContext,
    resetAll,
  };
});
