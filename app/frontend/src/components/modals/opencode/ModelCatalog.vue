<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue';
import { Check, LockKeyhole, Search } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import { billingLabel, historicalModel, sourceNames } from '@/lib/opencode';
import { formatDateTime } from '@/lib/utils';
import { pushToast } from '@/lib/toast';
import { useSettingsStore } from '@/stores';
import type { HarnessPreferences, ModelCapability } from '@/types/api';
import type { OpenCodeConnection } from '@/types/opencode';

const props = defineProps<{
  connections: OpenCodeConnection[];
  disabled: boolean;
}>();
const settings = useSettingsStore();
const root = ref<HTMLElement>();
const query = ref('');
const connectionId = ref('');
const source = ref('');
const shownOnly = ref(false);
const pending = ref('');
const effort = ref<string | null>(null);
const prefs = computed<HarnessPreferences>(
  () =>
    settings.globalSettings.harness_preferences?.opencode ?? {
      model: null,
      effort: null,
      hidden_models: [],
    },
);
const all = computed(() => settings.harness('opencode')?.models ?? []);
const shown = computed(() => new Set(settings.modelsFor('opencode').map((m) => m.id)));
const active = computed(() => all.value.find((m) => m.id === prefs.value.model));
const busy = computed(() => props.disabled || settings.isSavingSettings);
const sources = computed(() =>
  Array.from(new Set(all.value.flatMap((m) => (m.source ? [m.source] : [])))),
);
const groups = computed(() => {
  const text = query.value.trim().toLowerCase();
  return props.connections
    .filter((c) => !connectionId.value || c.id === connectionId.value)
    .map((c) => ({
      connection: c,
      models: all.value.filter(
        (m) =>
          m.connection_id === c.id &&
          (!shownOnly.value || shown.value.has(m.id)) &&
          (!source.value || source.value === m.source) &&
          [m.label, m.native_id, c.alias, billingLabel(m)].join(' ').toLowerCase().includes(text),
      ),
    }))
    .filter((g) => g.models.length);
});
const filtered = computed(() => groups.value.flatMap((g) => g.models));

function protectedBy(id: string) {
  const roles = [];
  if (id === prefs.value.model) roles.push('默认');
  if (id === settings.globalSettings.title_config?.model) roles.push('标题辅助');
  return roles.join('、');
}

function view(id: string) {
  connectionId.value = id;
  source.value = query.value = pending.value = '';
  shownOnly.value = false;
  void nextTick(() => {
    root.value?.focus({ preventScroll: true });
    root.value?.scrollIntoView?.({ block: 'start' });
  });
}
defineExpose({ view });
watch(sources, (list) => {
  // Losing the last model of a source also removes the filter control.
  if (!list.some((s) => s === source.value)) source.value = '';
});
watch(
  () => props.connections,
  (list) => {
    if (!list.some((c) => c.id === connectionId.value)) connectionId.value = '';
  },
);

async function save(update: Partial<HarnessPreferences>) {
  if (busy.value) return;
  try {
    await settings.patchGlobalSettings({
      harness_preferences: { opencode: { ...prefs.value, ...update } },
    });
    pending.value = '';
    if (update.model) pushToast('已设为 OpenCode 默认模型并在问答中展示', { variant: 'success' });
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '模型设置保存失败', { variant: 'danger' });
  }
}

function choose(model: ModelCapability) {
  if (!model.supports_effort) return save({ model: model.id, effort: null });
  pending.value = model.id;
  effort.value = model.id === prefs.value.model ? prefs.value.effort : null;
}

async function toggle(models: ModelCapability[], visible: boolean, event?: Event) {
  const byConnection = { ...prefs.value.visible_models };
  for (const m of models) {
    if (!m.connection_id || (visible ? !m.available : protectedBy(m.id))) continue;
    const ids = new Set(byConnection[m.connection_id]);
    if (visible) ids.add(m.id);
    else ids.delete(m.id);
    byConnection[m.connection_id] = Array.from(ids);
  }
  await save({ visible_models: byConnection });
  if (event?.target instanceof HTMLInputElement)
    event.target.checked = shown.value.has(models[0].id);
}
</script>

<template>
  <section
    ref="root"
    tabindex="-1"
    class="space-y-2 text-xs outline-none"
    aria-label="OpenCode 模型目录"
  >
    <div class="flex flex-wrap items-center justify-between gap-1">
      <h3 class="text-sm font-semibold">问答模型</h3>
      <span class="text-[var(--text-muted)]">已展示 {{ shown.size }} / {{ all.length }}</span>
    </div>
    <p class="leading-relaxed text-[var(--text-secondary)]">
      设为默认后会自动勾选，已有节点保留原组合。勾选其他模型后可在问答和标题辅助中选择。分支摘要可使用全部可用模型。
    </p>
    <div
      class="flex flex-wrap items-center justify-between gap-1 rounded-md bg-[var(--bg-subtle)] px-2 py-1.5"
    >
      <span v-if="active?.available" class="break-all">
        默认使用 {{ active.label }} ·
        {{ active.efforts.find((e) => e.value === prefs.effort)?.label ?? '模型默认' }}
      </span>
      <span v-else-if="prefs.model" class="break-all text-[var(--status-warning)]">
        原默认模型 {{ historicalModel(prefs.model) }} 不可用，请重连或改选。
      </span>
      <span v-else>请先为新节点选择一个默认模型。</span>
      <Button
        v-if="prefs.model"
        size="xs"
        variant="ghost"
        :disabled="busy"
        @click="save({ model: null, effort: null })"
        >清空默认</Button
      >
    </div>
    <div class="flex flex-wrap items-center gap-1.5">
      <label
        class="flex h-8 min-w-32 flex-1 items-center gap-1 rounded-md border border-[var(--border-default)] bg-[var(--bg-surface)] px-2 focus-within:border-[var(--accent-primary)]"
      >
        <Search :size="13" aria-hidden="true" />
        <input
          v-model="query"
          aria-label="搜索 OpenCode 模型"
          type="search"
          class="min-w-0 flex-1 outline-none"
          placeholder="搜索名称或 ID"
        />
      </label>
      <select
        v-if="connections.length > 1"
        v-model="connectionId"
        aria-label="筛选连接"
        class="h-8 max-w-36 rounded-md border border-[var(--border-default)] bg-[var(--bg-surface)] px-1"
      >
        <option value="">全部连接</option>
        <option v-for="c in connections" :key="c.id" :value="c.id">{{ c.alias }}</option>
      </select>
      <select
        v-if="sources.length > 1"
        v-model="source"
        aria-label="筛选来源"
        class="h-8 rounded-md border border-[var(--border-default)] bg-[var(--bg-surface)] px-1"
      >
        <option value="">全部来源</option>
        <option v-for="s in sources" :key="s" :value="s">{{ sourceNames[s] }}</option>
      </select>
    </div>
    <div class="flex flex-wrap items-center gap-1">
      <label class="mr-auto flex items-center gap-1"
        ><input v-model="shownOnly" type="checkbox" /> 只看已展示</label
      >
      <Button
        size="xs"
        variant="ghost"
        :disabled="busy || !filtered.some((m) => m.available && !shown.has(m.id))"
        @click="toggle(filtered, true)"
        >展示筛选结果</Button
      >
      <Button
        size="xs"
        variant="ghost"
        :disabled="busy || !filtered.some((m) => shown.has(m.id) && !protectedBy(m.id))"
        @click="toggle(filtered, false)"
        >隐藏未锁定项</Button
      >
    </div>
    <p v-if="!groups.length" class="py-3 text-center text-[var(--text-muted)]">
      {{ all.length ? '无匹配模型，请更改筛选条件。' : '暂无可用模型，请重新检测连接。' }}
    </p>
    <div v-else class="max-h-96 overflow-y-auto rounded-md border border-[var(--border-default)]">
      <div v-for="{ connection, models } in groups" :key="connection.id">
        <h4 class="break-all bg-[var(--bg-subtle)] px-2.5 py-1.5 font-semibold">
          {{ connection.alias }} · {{ models.length }}
        </h4>
        <div
          v-for="m in models"
          :key="m.id"
          class="flex flex-wrap items-center gap-x-2 gap-y-1.5 border-b border-[var(--border-default)] p-2.5 last:border-b-0"
        >
          <label class="flex min-w-32 flex-1 items-start gap-2">
            <input
              type="checkbox"
              class="mt-0.5 shrink-0 accent-[var(--accent-primary)]"
              :checked="shown.has(m.id)"
              :disabled="busy || !m.available || !!protectedBy(m.id)"
              :aria-label="'展示 ' + m.label"
              @change="toggle([m], ($event.target as HTMLInputElement).checked, $event)"
            />
            <span class="min-w-0 space-y-0.5 break-all">
              <span class="block font-medium"
                >{{ m.label }}{{ m.available ? '' : ' · 不可用' }}</span
              >
              <span class="block text-[11px] text-[var(--text-secondary)]"
                >{{ billingLabel(m) }} · {{ m.native_id }}</span
              >
              <span
                v-if="connection.last_success[m.id]"
                class="block text-[11px] text-[var(--text-muted)]"
              >
                上次成功 {{ formatDateTime(connection.last_success[m.id]) }}
              </span>
              <span
                v-if="protectedBy(m.id)"
                class="flex items-center gap-1 text-[var(--accent-primary)]"
              >
                <LockKeyhole :size="10" />{{ protectedBy(m.id) }}使用中
              </span>
            </span>
          </label>
          <Button
            v-if="m.id !== pending && (m.id !== prefs.model || m.supports_effort)"
            size="xs"
            :variant="prefs.model ? 'outline' : 'subtle'"
            :disabled="busy || !m.available"
            @click="choose(m)"
            >{{ m.id === prefs.model ? '修改强度' : '设为默认' }}</Button
          >
          <div v-if="m.id === pending" class="flex w-full flex-wrap items-center gap-1 pl-5">
            <select
              v-model="effort"
              aria-label="默认思考强度"
              class="max-w-full rounded-md border border-[var(--border-default)] bg-[var(--bg-surface)] p-1.5"
            >
              <option :value="null" disabled>选择思考强度</option>
              <option v-for="e in m.efforts" :key="e.value" :value="e.value">{{ e.label }}</option>
            </select>
            <Button
              size="xs"
              :disabled="busy || !m.available || !m.efforts.some((e) => e.value === effort)"
              @click="save({ model: m.id, effort })"
              ><Check :size="12" /> 保存默认</Button
            >
            <Button size="xs" variant="ghost" :disabled="busy" @click="pending = ''">取消</Button>
          </div>
        </div>
      </div>
    </div>
  </section>
</template>
