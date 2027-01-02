import { computed, ref, shallowRef, watch } from 'vue';
import { useAuthStore } from '@/stores/auth';
import { useSettingsStore } from '@/stores/settings';
import { authFailure, authMessage } from '@/lib/authForms';
import { DEFAULT_ERROR_MESSAGES } from '@/lib/errorMessages';
import { harnessLabel } from '@/lib/harnessLabel';
import { pushToast } from '@/lib/toast';
import { isPublicDomain } from '@/lib/publicDomains';
import type { CustomService, KeyChange, KeyEntry, KeyPage } from '@/types/apiKeys';
import { useAccountActions } from './accountActions';
import { useNativeConnectionSnapshot, usePersonalConnectionSnapshot } from './connectionSnapshots';

type Mode = 'new' | 'scope' | 'replace' | 'delete';
type Group = {
  all: { h: string; row: KeyEntry }[];
  provider: string;
  suffix: string;
  entries: Record<string, KeyEntry>;
  enabledHarnesses: Set<string>;
};
type Job = { h: string; revision: number; body: KeyChange };

export function useApiKeys() {
  const auth = useAuthStore();
  const settings = useSettingsStore();
  const signal = auth.client.signal;
  const snapshots = new Map(
    [...settings.registered.keys()].map((h) => [h, usePersonalConnectionSnapshot(h)]),
  );
  const nativeSnapshots = new Map(
    [...settings.registered.keys()].map((h) => [h, useNativeConnectionSnapshot(h)]),
  );
  const page = shallowRef<KeyPage>();
  const actions = useAccountActions(async (current) => {
    const fresh = await auth.client.apiKeys();
    if (current()) page.value = fresh;
  });
  const detail = ref('');
  watch(
    () => settings.accountCapabilities,
    () => {
      if (actions.ready) void actions.sync();
    },
  );
  function refresh() {
    void actions.run(async () => {
      detail.value = '';
      if ((await auth.client.admin.nativeMode()).enabled) {
        const settled = await Promise.allSettled(
          [...nativeSnapshots].map(async ([h, snapshot]) => {
            if (h === 'fake' || signal.aborted) return;
            await auth.client.admin.nativeRefresh(h, true);
            snapshot.invalidate();
          }),
        );
        if (settled.some((r) => r.status === 'rejected'))
          actions.message = '部分本机来源暂时无法刷新。';
        void settings.refreshCapabilities().catch(() => {});
      }
    });
  }
  const provider = ref('');
  const key = ref('');
  const mode = ref<Mode>('new');
  const selected = ref<string[]>([]);
  const original = shallowRef<Group>();
  const progress = ref<Record<string, string>>({});
  const retry = shallowRef<Job[]>([]);
  const protocol = ref<CustomService['protocol']>('openai_chat');
  const address = ref('');
  const modelId = ref('');
  const manual = ref(false);
  const modelError = ref('');
  const custom = computed(() => provider.value === 'custom');
  const base = computed(() =>
    address.value
      .trim()
      .replace(/^https:/i, 'https:')
      .replace(/\/+$/, ''),
  );
  const destination = computed(() => {
    const url = base.value;
    if (!/^https:\/\/[a-z0-9.-]+(?::[1-9]\d{0,4})?(?:\/[a-z0-9._~-]+)*$/i.test(url)) return '';
    if (url.includes('..') || url.split('/').includes('.')) return '';
    try {
      const host = new URL(url).hostname;
      if (!isPublicDomain(host) || /\.(local|lan|internal|home\.arpa)$/.test(host)) return '';
    } catch {
      return '';
    }
    return url + (protocol.value === 'openai_chat' ? '/chat/completions' : '/v1/messages');
  });
  // Only the settings form adds this option. Existing key actions require a real preset.
  const providers = computed(() => [
    ...(page.value?.providers ?? []),
    {
      id: 'custom',
      name: '自定义服务',
      url: destination.value ? base.value : '',
      targets: protocol.value === 'openai_chat' ? ['opencode', 'dsh'] : ['dsh'],
    },
  ]);
  const choice = computed(() => providers.value.find((p) => p.id === provider.value));
  watch(
    [base, protocol],
    ([, format], [, previous]) => {
      if (!custom.value) return;
      key.value = '';
      modelId.value = '';
      manual.value = false;
      progress.value = {};
      if (format !== previous) choose('custom');
    },
    { flush: 'sync' },
  );
  watch(
    [manual, base, protocol, provider],
    () => {
      modelError.value = '';
    },
    { flush: 'sync' },
  );
  function clearCustom() {
    address.value = '';
    protocol.value = 'openai_chat';
    modelId.value = '';
    manual.value = false;
  }
  const groups = computed(() => {
    const result = new Map<string, Group>();
    for (const [h, state] of Object.entries(page.value?.harnesses ?? {})) {
      for (const row of state.entries) {
        const g: Group = result.get(row.group) ?? {
          provider: row.provider,
          suffix: row.suffix,
          entries: {},
          enabledHarnesses: new Set<string>(),
          all: [],
        };
        g.all.push({ h, row });
        if (row.enabled) g.enabledHarnesses.add(h);
        if (!g.entries[h] || (row.shareable && !g.entries[h].shareable)) g.entries[h] = row;
        result.set(row.group, g);
      }
    }
    return [...result.values()];
  });
  function scoped(g: Group) {
    return (
      page.value?.providers.some((p) => p.id === g.provider) &&
      g.all.some(({ row }) => row.shareable)
    );
  }
  function standalone(g: Group) {
    return (
      page.value?.providers.some((p) => p.id === g.provider) &&
      !g.all.some(({ row }) => row.origin) &&
      g.all.length === Object.keys(g.entries).length
    );
  }
  function pinned(h: string) {
    return (
      (original.value?.all.filter((t) => t.h === h).length ?? 0) > 1 ||
      original.value?.entries[h]?.enabled === false
    );
  }
  const name = (id: string) =>
    page.value?.providers.find((p) => p.id === id)?.name ??
    groups.value.find((g) => g.provider === id)?.all[0]?.row.alias ??
    id;
  function reason(h: string) {
    const state = page.value?.harnesses[h];
    if (!state || state.reason === 'unavailable') return '安装或选择程序';
    if (state.reason === 'disabled') return '前往启用';
    if (original.value?.entries[h]?.enabled === false) return '连接已停用';
    return '';
  }
  function reset() {
    mode.value = 'new';
    original.value = undefined;
    selected.value = [];
    provider.value = '';
    clearCustom();
    key.value = '';
    progress.value = {};
    retry.value = [];
  }
  function revise() {
    if (mode.value !== 'new') return reset();
    selected.value = retry.value.map((job) => job.h);
    retry.value = [];
    progress.value = {};
  }
  function choose(id: string) {
    if (provider.value !== id && (provider.value || id === 'custom')) key.value = '';
    provider.value = id;
    if (!custom.value) clearCustom();
    selected.value = choice.value?.targets.filter((h) => !reason(h)) ?? [];
    progress.value = {};
  }
  function edit(group: Group, kind: Mode) {
    reset();
    detail.value = '';
    original.value = group;
    mode.value = kind;
    provider.value = group.provider;
    selected.value = Object.keys(group.entries);
  }
  function toggle(h: string) {
    selected.value = selected.value.includes(h)
      ? selected.value.filter((t) => t !== h)
      : [...selected.value, h];
    progress.value = {};
  }
  // Prefer an existing Curio connection when both sources represent the same key.
  const source = computed(
    () =>
      Object.entries(original.value?.entries ?? {})
        .filter(([h, e]) => e.shareable && !reason(h))
        .sort((a, b) => Number(!!a[1].origin) - Number(!!b[1].origin))[0],
  );
  const changed = computed(
    () =>
      choice.value?.targets.filter(
        (h) => selected.value.includes(h) !== !!original.value?.entries[h],
      ) ?? [],
  );
  const blocked = computed(() => {
    if (actions.busy || !actions.ready || !choice.value) return true;
    if (retry.value.length) return false;
    if (!selected.value.length) return true;
    if (custom.value && (!destination.value || (manual.value && !modelId.value.trim())))
      return true;
    if (mode.value === 'delete') return false;
    if (mode.value === 'scope')
      return (
        !changed.value.length ||
        (!source.value && changed.value.some((h) => selected.value.includes(h)))
      );
    return !/^[!-~]{1,8192}$/.test(key.value);
  });
  function plan(): Job[] {
    const jobs: Job[] = [];
    for (const h of choice.value!.targets) {
      const old = original.value?.entries[h];
      const body: KeyChange = { provider: provider.value };
      if (mode.value === 'delete' || !selected.value.includes(h)) {
        if (!old) continue;
        body.remove_id = old.id;
      } else if (mode.value === 'scope') {
        if (old) continue;
        const [harness, { id, revision, origin, group }] = source.value!;
        body.source = { harness, id, revision, group, native: !!origin };
      } else {
        body.key = key.value;
        if (custom.value) {
          body.custom = { base_url: base.value, protocol: protocol.value };
          if (manual.value) body.custom.model_id = modelId.value;
        }
        if (old) body.replace_id = old.id;
      }
      jobs.push({ h, revision: old?.revision ?? page.value!.harnesses[h].revision, body });
    }
    return jobs;
  }
  async function run(jobs: Job[]) {
    detail.value = '';
    const failures: Job[] = [];
    modelError.value = '';
    const missingModels: string[] = [];
    const live = () => !signal.aborted && !auth.masked;
    // Native toggles share one revision. Advance only on acknowledged writes.
    let nativeRevision: number | undefined;
    async function apply(job: Job) {
      const { h, revision, body } = job;
      progress.value[h] = 'pending';
      try {
        if (!live()) throw new Error();
        const origin = body.remove_id && original.value?.entries[h]?.origin;
        if (origin) {
          const expected = nativeRevision ?? revision;
          await auth.client.admin.nativeRefresh(h, false, undefined, expected, {
            origin,
            enabled: false,
          });
          nativeRevision = expected + 1;
          for (const snapshot of nativeSnapshots.values()) snapshot.invalidate();
        } else await auth.client.changeApiKey(h, revision, body);
        snapshots.get(h)?.clear();
        progress.value[h] = 'ok';
      } catch (error) {
        failures.push(job);
        const { code } = authFailure(error);
        if (
          body.custom &&
          !body.custom.model_id &&
          (code === 'CUSTOM_MODELS_UNAVAILABLE' ||
            code === 'MODEL_UNAVAILABLE' ||
            code === 'DSH_NO_MODELS' ||
            code === 'OPENCODE_EMPTY')
        ) {
          missingModels.push(h);
          delete progress.value[h];
        } else if (code === 'OPENCODE_CHANGED')
          progress.value[h] = '此服务已有连接，请在下方连接详情中查看或替换。';
        else if (code === 'REVISION_CONFLICT')
          progress.value[h] = '已有连接或配置已更新，请核对连接后再操作。';
        else progress.value[h] = authMessage(error, '暂时无法确认结果，请核对已配置列表。');
      }
    }
    // Keep a working source until every requested addition has committed.
    await Promise.all(jobs.filter((j) => !j.body.remove_id).map(apply));
    const removals = jobs.filter((j) => j.body.remove_id);
    if (failures.length) failures.push(...removals);
    else for (const job of removals) await apply(job);
    if (!live()) return;
    retry.value = missingModels.length ? [] : failures;
    if (missingModels.length) {
      manual.value = true;
      selected.value = missingModels;
      modelError.value = DEFAULT_ERROR_MESSAGES.CUSTOM_MODELS_UNAVAILABLE;
    }
    if (!failures.length) {
      if (!jobs.some((j) => j.body.source?.native))
        pushToast(mode.value === 'delete' ? '已删除 API Key' : '配置已保存', {
          variant: 'success',
        });
      reset();
    }
    void settings.refreshCapabilities().catch(() => {});
  }
  function submit() {
    if (blocked.value) return;
    const jobs = retry.value.length ? retry.value : plan();
    const removing = jobs.filter((j) => j.body.remove_id);
    if (removing.length || mode.value === 'replace') {
      void actions.ask({
        title:
          mode.value === 'replace'
            ? '更换 API Key'
            : mode.value === 'delete'
              ? '删除 API Key'
              : '移除连接',
        description: '将断开原连接，使用它的任务可能中止。供应商账户中的 Key 不会被注销。',
        target:
          name(provider.value) +
          ' · ' +
          (removing.length ? removing : jobs).map((j) => harnessLabel(j.h)).join('、'),
        submit: () => run(jobs),
        cancel: () => {
          if (mode.value === 'delete') reset();
        },
      });
    } else void actions.run(() => run(jobs));
  }
  function remove(group: Group) {
    edit(group, 'delete');
    submit();
  }
  return {
    page,
    actions,
    detail,
    refresh,
    scoped,
    standalone,
    pinned,
    provider,
    providers,
    custom,
    address,
    destination,
    protocol,
    manual,
    modelId,
    modelError,
    key,
    mode,
    selected,
    original,
    progress,
    retry,
    choice,
    groups,
    name,
    reason,
    revise,
    choose,
    edit,
    toggle,
    blocked,
    submit,
    remove,
    source,
  };
}
