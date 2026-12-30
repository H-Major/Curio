import { getActivePinia } from 'pinia';
import { useDevicePreferences } from '@/lib/devicePreferences';
import { ref, watchEffect } from 'vue';
import { defineStore } from 'pinia';
import { getApiClient } from '@/api/transport';
import type { ContextUsage, QuotaUsage, UsageSnapshot } from '@/types/api';

interface BranchContextEntry extends ContextUsage {
  generation: number;
}

type QuotaPoolState = Omit<QuotaUsage, 'pool_id'> & { pool_id: string | null };

export const quotaFields = ['five_hour', 'week', 'monthly'] as const;
type WindowName = (typeof quotaFields)[number];

function deadline(pool: QuotaPoolState, field: WindowName) {
  return Math.min(pool.expires_at?.[field] ?? Infinity, pool.resets_at?.[field] ?? Infinity);
}

function reading(pool: QuotaPoolState, field: WindowName, now: number) {
  const value = pool[`${field}_percent`];
  return value != null &&
    Number.isFinite(value) &&
    value >= 0 &&
    value <= 100 &&
    deadline(pool, field) > now
    ? value
    : null;
}

function stale(pool: QuotaPoolState, field: WindowName, now: number) {
  return (pool.fresh_until?.[field] ?? Infinity) <= now;
}

// 只更新菜单显示。新鲜期结束不触发网络请求。
export function useQuotaValue(snapshot: () => QuotaPoolState) {
  const clock = ref(Date.now());
  watchEffect((cleanup) => {
    const now = Math.max(clock.value, Date.now());
    const pool = snapshot();
    const deadlines = quotaFields.flatMap((field) => [
      deadline(pool, field),
      pool.fresh_until?.[field] ?? Infinity,
    ]);
    const end = Math.min(...deadlines.filter((t) => t > now));
    if (!Number.isFinite(end)) return;
    const timer = setTimeout(
      () => {
        clock.value = Date.now();
      },
      Math.min(end - now, 2_147_483_647),
    );
    cleanup(() => clearTimeout(timer));
  });
  const now = () => Math.max(clock.value, Date.now());
  return {
    value: (field: WindowName) => reading(snapshot(), field, now()),
    historical: (field: WindowName) => stale(snapshot(), field, now()),
  };
}

export const useUsageStore = defineStore('usage', () => {
  const pinia=getActivePinia();
  const device = useDevicePreferences(pinia);
  const contextByBranch = ref<Record<string, BranchContextEntry>>({});
  const pools = ref<Record<string, QuotaUsage>>({});
  const branchPool = ref<Record<string, string>>({});
  const requests = new Map<string, Promise<UsageSnapshot | null>>();
  const pending = new Map<string, symbol>();
  let allowedConnections = new Set<string>();
  let allowedPools: Set<string> | undefined;
  function allowed(pool: string) {
    const [harness, connection] = pool.split(':', 2);
    if (!connection) return false;
    return (
      allowedConnections.has(harness + ':' + connection) &&
      (!allowedPools || allowedPools.has(pool))
    );
  }
  function limitConnectionUsage(ids: Set<string>, activePools?: Set<string>) {
    const restored = Object.entries(branchPool.value).filter(
      ([, pool]) => !allowed(pool) && ids.has(pool.split(':', 2).join(':')),
    );
    allowedConnections = ids;
    allowedPools = activePools;
    for (const pool of pending.keys()) {
      if (!allowed(pool)) pending.delete(pool);
    }
    for (const pool of Object.keys(pools.value)) {
      if (!allowed(pool)) delete pools.value[pool];
    }
    if (quota.value.pool_id && !allowed(quota.value.pool_id)) {
      quota.value = { pool_id: null, seq: -1, five_hour_percent: null, week_percent: null };
    }
    for (const [branch, pool] of restored) if (allowed(pool)) void fetchBranchUsage(branch, true);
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

  async function ensureQuota(
    harnessId: string,
    model: string,
    pool: string,
    supported: NonNullable<QuotaUsage['supported_usage_fields']>,
  ) {
    if (!device.live() || !allowed(pool) || pending.has(pool)) return;
    const prior = pools.value[pool];
    const now = Date.now();
    const fields = prior?.supported_usage_fields ?? supported;
    if (
      prior &&
      quotaFields.every(
        (field) =>
          !fields[field] || (reading(prior, field, now) !== null && !stale(prior, field, now)),
      )
    )
      return;

    const token = Symbol();
    pending.set(pool, token);
    try {
      const next = await getApiClient(pinia).getQuota(harnessId, model);
      if (pending.get(pool) === token && next.pool_id === pool) applyQuota(next);
    } catch {
      // Keep the last bounded reading. Only a later user or connection event retries.
    } finally {
      if (pending.get(pool) === token) pending.delete(pool);
    }
  }

  function applyQuota(next: QuotaUsage) {
    if (!device.live()) return;
    if (!allowed(next.pool_id)) return;
    const prior = pools.value[next.pool_id];
    if (prior && prior.seq > next.seq) return;
    // A restarted server can send an empty snapshot before its first successful read.
    if (
      prior &&
      quotaFields.every((field) => next[`${field}_percent`] == null) &&
      quotaFields.some(
        (field) =>
          next.supported_usage_fields?.[field] !== false &&
          reading(prior, field, Date.now()) !== null,
      )
    )
      return;
    pools.value[next.pool_id] = next;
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
      const previous = existingCtx?.generation === snapshot.generation ? existingCtx : undefined;
      contextByBranch.value[snapshot.branch_id] = {
        ...snapshot.context,
        generation: snapshot.generation,
        last_remaining_percent:
          snapshot.context.last_remaining_percent ??
          previous?.remaining_percent ??
          previous?.last_remaining_percent,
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

  function fetchBranchUsage(branchId: string, fresh = false): Promise<UsageSnapshot | null> {
    const prior = requests.get(branchId);
    if (!fresh && prior) return prior;
    const work = getApiClient(pinia).getBranchUsage(branchId)
      .then((snap) => {
        if (!device.live() || requests.get(branchId) !== work || snap.branch_id !== branchId)
          return null;
        applyUsageSnapshot(snap);
        return snap;
      })
      .catch(() => null)
      .finally(() => {
        if (requests.get(branchId) === work) requests.delete(branchId);
      });
    requests.set(branchId, work);
    return work;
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

  function reconnect(): void {
    // Context sequence numbers restart with the server. Keep the same account's readings.
    for (const pool of Object.keys(pools.value)) {
      pools.value[pool] = { ...pools.value[pool], seq: -1 };
    }
    quota.value = { ...quota.value, seq: -1 };
    requests.clear();
    for (const context of Object.values(contextByBranch.value)) {
      context.seq = -1;
      context.last_remaining_percent = context.remaining_percent ?? context.last_remaining_percent;
      context.remaining_percent = null;
    }
    branchPool.value = {};
  }

  function resetAll(forgetConnections = false): void {
    if (forgetConnections) allowedConnections = new Set();
    pending.clear();
    reconnect();
    contextByBranch.value = {};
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
    ensureQuota,
    applyQuota,
    applyUsageSnapshot,
    fetchBranchUsage,
    getContextRemaining,
    removeBranchContext,
    reconnect,
    resetAll,
  };
});
