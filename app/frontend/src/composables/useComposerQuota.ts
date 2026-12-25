import { computed, onScopeDispose, watch, watchEffect, type Ref } from 'vue';
import { useProjectStore, useRunStore, useSettingsStore, useUsageStore } from '@/stores';
import { useAuthStore } from '@/stores/auth';
import { quotaFields, useQuotaValue } from '@/stores/usage';
import type { ModelCapability } from '@/types/api';

export function useComposerQuota(
  harnessId: () => string | null | undefined,
  model: Ref<ModelCapability | undefined>,
  toolsOpen: Ref<boolean>,
) {
  const auth = useAuthStore();
  const projects = useProjectStore();
  const runs = useRunStore();
  const settings = useSettingsStore();
  const usage = useUsageStore();
  const target = computed(() => {
    const h = harnessId();
    const m = model.value;
    if (!h || !m?.available || !m.pool_id || !projects.libraryId) return;
    const fields = m.supported_usage_fields ?? settings.harness(h)?.supported_usage_fields;
    if (!fields || !quotaFields.some((key) => fields[key])) return;
    return { harness: h, model: m.id, pool: m.pool_id, fields };
  });

  function refresh() {
    const next = target.value;
    if (!next || auth.masked || document.hidden) return;
    void usage.ensureQuota(next.harness, next.model, next.pool, next.fields);
  }

  watch(
    [
      () => target.value?.pool,
      () => target.value?.model,
      () => auth.masked,
      () => projects.libraryId,
    ],
    refresh,
    { immediate: true },
  );
  watch(toolsOpen, (open) => {
    if (open) refresh();
  });
  watch(
    () => runs.wsState,
    (state, previous) => {
      if (state === 'connected' && previous === 'reconnecting') refresh();
    },
  );
  document.addEventListener('visibilitychange', refresh);
  window.addEventListener('online', refresh);
  onScopeDispose(() => {
    document.removeEventListener('visibilitychange', refresh);
    window.removeEventListener('online', refresh);
  });

  // Schedule only provider-declared resets, including windows longer than a JS timer.
  watchEffect((cleanup) => {
    const pool = target.value?.pool;
    if (!pool) return;
    const resets = usage.quotaFor('', pool).resets_at;
    if (!resets) return;
    let timer: ReturnType<typeof setTimeout>;
    function schedule() {
      const now = Date.now();
      const end = Math.min(...Object.values(resets ?? {}).filter((time) => time > now));
      if (!Number.isFinite(end)) return;
      timer = setTimeout(
        () => {
          if (Date.now() >= end) refresh();
          schedule();
        },
        Math.min(end - now, 2_147_483_647),
      );
    }
    schedule();
    cleanup(() => clearTimeout(timer));
  });

  const quotaPool = computed(() => {
    const m = model.value;
    if (settings.accountCapabilities || m?.pool_id || (m?.id && m.connection_id)) {
      return usage.quotaFor('', m?.pool_id ?? harnessId() + ':pending');
    }
    return usage.quota;
  });
  const { value } = useQuotaValue(() => quotaPool.value);
  const hasQuota = computed(() => {
    const m = model.value;
    if (!m?.available || !m.pool_id) return false;
    const h = harnessId();
    const fields =
      quotaPool.value.supported_usage_fields ??
      m.supported_usage_fields ??
      settings.harness(h)?.supported_usage_fields;
    const includeMonth =
      fields?.monthly === true &&
      (m.supported_usage_fields?.monthly ??
        settings.harness(h)?.supported_usage_fields.monthly ??
        false);
    const active = includeMonth ? quotaFields : (['five_hour', 'week'] as const);
    return active.some((key) => fields?.[key] !== false && value(key) !== null);
  });

  return { hasQuota };
}
