import { ref } from 'vue';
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

export const useUsageStore = defineStore('usage', () => {
  const contextByBranch = ref<Record<string, BranchContextEntry>>({});
  const pools = ref<Record<string, QuotaUsage>>({});
  const branchPool = ref<Record<string, string>>({});
  function quotaFor(id: string) {
    return (
      pools.value[branchPool.value[id]] ?? {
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

  function applyUsageSnapshot(snapshot: UsageSnapshot): void {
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
    const prior = pools.value[key];
    if (!prior || prior.seq <= snapshot.quota.seq) pools.value[key] = snapshot.quota;
    branchPool.value[snapshot.branch_id] = key;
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
    try {
      const snap = await getApiClient().getBranchUsage(branchId);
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
      delete contextByBranch.value[id];
      delete branchPool.value[id];
    }
  }

  function resetAll(): void {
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
    applyUsageSnapshot,
    fetchBranchUsage,
    getContextRemaining,
    removeBranchContext,
    resetAll,
  };
});
