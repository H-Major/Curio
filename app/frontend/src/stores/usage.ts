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
    }
  }

  function resetAll(): void {
    contextByBranch.value = {};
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
    applyUsageSnapshot,
    fetchBranchUsage,
    getContextRemaining,
    removeBranchContext,
    resetAll,
  };
});
