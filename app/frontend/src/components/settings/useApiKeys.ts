import { computed, ref, shallowRef } from 'vue';
import { useAuthStore } from '@/stores/auth';
import { useSettingsStore } from '@/stores/settings';
import { authFailure, authMessage } from '@/lib/authForms';
import { harnessLabel } from '@/lib/harnessLabel';
import { pushToast } from '@/lib/toast';
import type { KeyChange, KeyEntry, KeyPage } from '@/types/apiKeys';
import { useAccountActions } from './accountActions';
import { usePersonalConnectionSnapshot } from './connectionSnapshots';

type Mode = 'new' | 'scope' | 'replace' | 'delete';
type Group = { provider: string; suffix: string; entries: Record<string, KeyEntry> };
type Job = { h: string; revision: number; body: KeyChange };

export function useApiKeys() {
  const auth = useAuthStore();
  const settings = useSettingsStore();
  const signal = auth.client.signal;
  const snapshots = new Map(
    [...settings.registered.keys()].map((h) => [h, usePersonalConnectionSnapshot(h)]),
  );
  const page = shallowRef<KeyPage>();
  const actions = useAccountActions(async (current) => {
    const fresh = await auth.client.apiKeys();
    if (current()) page.value = fresh;
  });
  const provider = ref('');
  const key = ref('');
  const mode = ref<Mode>('new');
  const selected = ref<string[]>([]);
  const original = shallowRef<Group>();
  const progress = ref<Record<string, string>>({});
  const retry = shallowRef<Job[]>([]);
  const choice = computed(() => page.value?.providers.find((p) => p.id === provider.value));
  const groups = computed(() => {
    const result = new Map<string, Group>();
    for (const [h, state] of Object.entries(page.value?.harnesses ?? {})) {
      for (const row of state.entries) {
        const g: Group = result.get(row.group) ?? {
          provider: row.provider,
          suffix: row.suffix,
          entries: {},
        };
        g.entries[h] = row;
        result.set(row.group, g);
      }
    }
    return [...result.values()];
  });
  const name = (id: string) => page.value?.providers.find((p) => p.id === id)?.name ?? id;
  function reason(h: string) {
    const state = page.value?.harnesses[h];
    if (!state || state.reason === 'unavailable') return '安装或选择程序';
    if (state.reason === 'disabled') return '前往启用';
    if (state.reason === 'occupied') return '已有独立连接';
    if (original.value?.entries[h]?.enabled === false) return '连接已停用';
    return '';
  }
  function reset() {
    mode.value = 'new';
    original.value = undefined;
    selected.value = [];
    provider.value = '';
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
    if (provider.value && provider.value !== id) key.value = '';
    provider.value = id;
    selected.value = choice.value?.targets.filter((h) => !reason(h)) ?? [];
    progress.value = {};
  }
  function edit(group: Group, kind: Mode) {
    reset();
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
  const source = computed(() =>
    Object.entries(original.value?.entries ?? {}).find(([h]) => !reason(h)),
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
        const [harness, { id, revision }] = source.value!;
        body.source = { harness, id, revision };
      } else {
        body.key = key.value;
        if (old) body.replace_id = old.id;
      }
      jobs.push({ h, revision: old?.revision ?? page.value!.harnesses[h].revision, body });
    }
    return jobs;
  }
  async function run(jobs: Job[]) {
    const failures: Job[] = [];
    const live = () => !signal.aborted && !auth.masked;
    async function apply(job: Job) {
      const { h, revision, body } = job;
      progress.value[h] = 'pending';
      try {
        if (!live()) throw new Error();
        await auth.client.changeApiKey(h, revision, body);
        snapshots.get(h)?.clear();
        progress.value[h] = 'ok';
      } catch (error) {
        failures.push(job);
        const { code } = authFailure(error);
        if (code === 'OPENCODE_CHANGED')
          progress.value[h] = '此服务已有连接，请在 Harness 设置中查看或替换。';
        else if (code === 'REVISION_CONFLICT')
          progress.value[h] = '已有连接或配置已更新，请核对连接后再操作。';
        else progress.value[h] = authMessage(error, '暂时无法确认结果，请核对已配置列表。');
      }
    }
    // Keep a working source until every requested addition has committed.
    await Promise.all(jobs.filter((j) => !j.body.remove_id).map(apply));
    const removals = jobs.filter((j) => j.body.remove_id);
    if (failures.length) failures.push(...removals);
    else await Promise.all(removals.map(apply));
    if (!live()) return;
    retry.value = failures;
    if (!failures.length) {
      pushToast(mode.value === 'delete' ? '已删除 API Key' : '配置已保存', { variant: 'success' });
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
    provider,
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
