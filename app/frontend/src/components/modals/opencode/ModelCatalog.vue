<script setup lang="ts">
import { computed, nextTick, onDeactivated, ref, watch } from 'vue';
import { ArrowUp, Check, ChevronDown, Search, SlidersHorizontal } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import {
  billingLabel,
  historicalModel,
  openCodeUses,
  providerId,
  providerName,
  sourceNames,
} from '@/lib/opencode';
import { formatDateTime } from '@/lib/utils';
import { pushToast } from '@/lib/toast';
import { useSettingsStore } from '@/stores';
import type { HarnessPreferences, ModelCapability, PatchGlobalSettingsRequest } from '@/types/api';
import type { OpenCodeCommand } from '@/types/opencode';
import EffortEditor from './EffortEditor.vue';
import ConfirmDialog from '../ConfirmDialog.vue';
import ProviderIcon from './ProviderIcon.vue';

type CatalogConnection = {
  id: string;
  alias: string;
  kind: string;
  provider: string;
  last_success?: Record<string, string>;
};

const props = defineProps<{
  connections: CatalogConnection[];
  providers: Record<string, string>;
  disabled: boolean;
  submit: (command: OpenCodeCommand) => Promise<boolean>;
  readonly?: boolean;
}>();
const emit = defineEmits<{ providers: [] }>();
const settings = useSettingsStore();
const root = ref<HTMLElement>();
const filters = ref<HTMLElement>();
const query = ref('');
const source = ref('');
const shownOnly = ref(false);
const collapsed = ref(new Set<string>());
const pending = ref('');
const editing = ref('');
const effort = ref<string | null>(null);
const hiding = ref<ModelCapability[]>([]);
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
const busy = computed(() => props.disabled || props.readonly || settings.isSavingSettings);
const sources = computed(() =>
  Array.from(new Set(all.value.flatMap((m) => (m.source ? [m.source] : [])))),
);
const filtering = computed(() => !!(query.value.trim() || source.value || shownOnly.value));

function groupName(c: CatalogConnection) {
  const brand = c.kind === 'console' ? 'OpenCode' : props.providers[c.provider];
  const name = providerName(c);
  return brand && !name.startsWith(brand) ? brand + ' · ' + name : name;
}

const groups = computed(() => {
  const text = query.value.trim().toLowerCase();
  return props.connections
    .map((c) => {
      const name = groupName(c);
      const models = all.value.filter(
        (m) =>
          m.connection_id === c.id &&
          (!shownOnly.value || shown.value.has(m.id)) &&
          (!source.value || source.value === m.source) &&
          [m.label, m.native_id, name, billingLabel(m)].join(' ').toLowerCase().includes(text),
      );
      return {
        connection: c,
        name,
        models,
        visible: models.filter((m) => shown.value.has(m.id)).length,
        expanded: filtering.value || !collapsed.value.has(c.id),
      };
    })
    .filter((g) => g.models.length);
});

function toggleGroup(id: string) {
  if (collapsed.value.has(id)) collapsed.value.delete(id);
  else collapsed.value.add(id);
}

function view(id: string) {
  editing.value = '';
  collapsed.value.delete(id);
  query.value = source.value = pending.value = '';
  shownOnly.value = false;
  void nextTick(() => {
    const heading = root.value?.querySelector<HTMLElement>('[id="provider-models-' + id + '"]');
    heading?.focus({ preventScroll: true });
    heading?.scrollIntoView?.({ block: 'start' });
  });
}
defineExpose({ view });
watch(sources, (list) => {
  if (!list.some((s) => s === source.value)) source.value = '';
});
watch(
  [query, source, shownOnly],
  () => {
    // 从长目录中间开始筛选时，先看到第一组命中项。
    const first = root.value?.querySelector('[data-model-group]');
    if (
      first &&
      filters.value &&
      first.getBoundingClientRect().top < filters.value.getBoundingClientRect().bottom
    ) {
      first.scrollIntoView?.({ block: 'start' });
    }
  },
  { flush: 'post' },
);
onDeactivated(() => {
  hiding.value = [];
});

async function save(update: Partial<HarnessPreferences>, other: PatchGlobalSettingsRequest = {}) {
  if (busy.value) return;
  try {
    await settings.patchGlobalSettings({
      ...other,
      harness_preferences: { opencode: { ...prefs.value, ...update } },
    });
    pending.value = '';
    if (update.model) pushToast('已设为 OpenCode 默认模型', { variant: 'success' });
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '模型设置保存失败', { variant: 'danger' });
  }
}

function choose(model: ModelCapability) {
  editing.value = '';
  if (!model.supports_effort) return save({ model: model.id, effort: null });
  pending.value = model.id;
  effort.value = model.id === prefs.value.model ? (prefs.value.effort ?? 'default') : 'default';
}

function edit(model: ModelCapability) {
  pending.value = '';
  editing.value = editing.value === model.id ? '' : model.id;
}

async function saveEfforts(model: ModelCapability, efforts: string[] | null) {
  if (busy.value || !model.connection_id || editing.value !== model.id) return;
  if (
    await props.submit({ action: 'efforts', id: model.connection_id, model: model.id, efforts })
  ) {
    editing.value = '';
    pushToast(efforts ? '已保存思考档位' : '已恢复自动档位', { variant: 'success' });
  }
}

const uses = computed(() => openCodeUses(settings.globalSettings));
const roleLabels = computed(() => {
  const labels = new Map<string, string[]>();
  for (const { id, label } of uses.value) {
    if (id) labels.set(id, [...(labels.get(id) ?? []), label]);
  }
  return labels;
});
const affected = computed(() =>
  uses.value.filter(({ id }) => hiding.value.some((m) => m.id === id)),
);

async function toggle(models: ModelCapability[], visible: boolean) {
  const changed = models.filter((m) =>
    visible ? m.available && !shown.value.has(m.id) : shown.value.has(m.id),
  );
  if (busy.value || hiding.value.length || !changed.length) return;
  if (!visible && changed.some((m) => roleLabels.value.has(m.id))) {
    hiding.value = changed;
    return;
  }
  await setVisible(changed, visible);
}

async function setVisible(models: ModelCapability[], visible: boolean) {
  // 单行与批量操作都限定在同一提供商内，保留其他提供商的展示范围。
  const connection = models[0]?.connection_id;
  if (!connection) return;
  const ids = new Set(prefs.value.visible_models?.[connection]);
  for (const m of models) {
    if (visible) ids.add(m.id);
    else ids.delete(m.id);
  }
  // 用户确认后，在同一次设置写入中清空涉及的用途。
  const clear = affected.value.map(({ key }) => key);
  await save(
    {
      visible_models: { ...prefs.value.visible_models, [connection]: [...ids] },
      ...(clear.includes('default') && { model: null, effort: null }),
    },
    {
      ...(clear.includes('title') && { title_config: null }),
      ...(clear.includes('summary') && { branch_summary: null }),
    },
  );
  hiding.value = [];
}

async function onCheck(m: ModelCapability, event: Event) {
  const input = event.target as HTMLInputElement;
  await toggle([m], input.checked);
  input.checked = shown.value.has(m.id);
}
</script>

<template>
  <section ref="root" class="space-y-3 text-xs" aria-label="OpenCode 模型目录">
    <p v-if="connections.length" class="leading-relaxed text-[var(--text-secondary)]">
      取消勾选后，所有模型选择器都会隐藏该模型，包括标题辅助和分支摘要。
    </p>
    <div
      v-if="connections.length || prefs.model"
      class="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-[var(--bg-subtle)] px-3 py-2"
    >
      <div class="min-w-0 flex-1 basis-36 space-y-1">
        <h4 class="font-medium">默认问答</h4>
        <p v-if="active?.available" class="break-all text-[var(--text-secondary)]">
          {{ active.label }} ·
          {{ active.efforts.find((e) => e.value === prefs.effort)?.label ?? '模型默认' }}
        </p>
        <p v-else-if="prefs.model" class="break-all text-[var(--status-warning)]">
          {{ historicalModel(prefs.model) }} 不可用，请启用提供商或改选。
        </p>
        <p v-else class="text-[var(--text-secondary)]">
          设为默认后会自动勾选，新建对话树时即可选择 OpenCode。
        </p>
      </div>
      <Button
        v-if="prefs.model && !readonly"
        size="xs"
        variant="ghost"
        :disabled="busy"
        @click="save({ model: null, effort: null })"
        >清空默认</Button
      >
    </div>
    <div
      v-if="!connections.length"
      class="space-y-3 rounded-lg border border-dashed border-[var(--border-default)] px-4 py-10 text-center"
    >
      <p class="text-[var(--text-secondary)]">暂无模型，先添加或启用一个提供商。</p>
      <Button v-if="!readonly" variant="outline" size="sm" @click="emit('providers')">
        前往提供商 <ArrowUp :size="13" />
      </Button>
    </div>
    <div v-else ref="filters" class="sticky -top-px z-10 space-y-2 bg-[var(--bg-surface)] py-1.5">
      <div class="flex items-center gap-2">
        <label
          class="flex h-8 min-w-0 flex-1 items-center gap-1.5 rounded-md border border-[var(--border-default)] bg-[var(--bg-surface)] px-2 focus-within:border-[var(--accent-primary)]"
        >
          <Search :size="14" class="shrink-0 text-[var(--text-muted)]" />
          <input
            v-model="query"
            aria-label="搜索 OpenCode 模型"
            type="search"
            class="min-w-0 flex-1 outline-none"
            placeholder="搜索名称或 ID"
          />
        </label>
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
      <div class="flex flex-wrap items-center justify-between gap-1.5 text-[var(--text-secondary)]">
        <span>已展示 {{ shown.size }} / {{ all.length }}</span>
        <label class="flex items-center gap-1.5"
          ><input
            v-model="shownOnly"
            type="checkbox"
            class="accent-[var(--accent-primary)]"
          />只看已展示</label
        >
      </div>
    </div>
    <p
      v-if="connections.length && !groups.length"
      class="py-4 text-center text-[var(--text-muted)]"
    >
      {{ all.length ? '无匹配模型，请更改筛选条件。' : '暂无可用模型，请重新检测连接。' }}
    </p>
    <section
      v-for="group in groups"
      :key="group.connection.id"
      :aria-label="group.name + ' 模型'"
      data-model-group
      class="scroll-mt-20 space-y-1.5"
    >
      <div
        class="sticky top-[calc(4.25rem-1px)] z-[1] flex items-center justify-between gap-1.5 bg-[var(--bg-surface)] py-1"
      >
        <button
          :id="'provider-models-' + group.connection.id"
          type="button"
          :aria-expanded="group.expanded"
          :aria-disabled="filtering"
          class="flex min-w-0 flex-1 scroll-mt-20 items-center gap-2 text-left max-[360px]:gap-1"
          @click="!filtering && toggleGroup(group.connection.id)"
        >
          <ProviderIcon
            :provider="providerId(group.connection)"
            :name="group.name"
            class="max-[360px]:hidden"
          />
          <span
            class="line-clamp-2 min-w-0 text-sm font-medium [overflow-wrap:anywhere]"
            :title="group.name"
            >{{ group.name }}</span
          >
          <span class="text-[var(--text-muted)]">{{ group.models.length }}</span>
          <ChevronDown
            v-if="!filtering"
            :size="13"
            class="shrink-0 text-[var(--text-secondary)]"
            :class="{ '-rotate-90': !group.expanded }"
          />
        </button>
        <div v-if="!readonly && group.expanded" class="flex items-center">
          <Button
            size="xs"
            variant="ghost"
            :disabled="busy || !group.models.some((m) => m.available && !shown.has(m.id))"
            @click="toggle(group.models, true)"
            >全选</Button
          >
          <Button
            size="xs"
            variant="ghost"
            :disabled="busy || !group.visible"
            @click="toggle(group.models, false)"
            >全不选</Button
          >
        </div>
      </div>
      <div
        v-if="group.expanded"
        class="divide-y divide-[var(--border-default)] rounded-lg border border-[var(--border-default)]"
      >
        <div
          v-for="m in group.models"
          :key="m.id"
          class="flex flex-wrap items-center gap-x-2 gap-y-1.5 px-3 py-2.5 hover:bg-[var(--bg-subtle)]"
        >
          <label
            :for="'oc-visible-' + m.id"
            class="min-w-0 flex-1 cursor-pointer space-y-0.5 [overflow-wrap:anywhere]"
            :class="{ 'max-sm:basis-full': !readonly }"
          >
            <span class="block font-medium">{{ m.label }}{{ m.available ? '' : ' · 不可用' }}</span>
            <span class="block text-[11px] text-[var(--text-secondary)]"
              >{{ m.native_id }} · {{ billingLabel(m) }}</span
            >
            <span
              v-if="group.connection.last_success?.[m.id]"
              class="block text-[11px] text-[var(--text-muted)]"
            >
              上次成功 {{ formatDateTime(group.connection.last_success[m.id]) }}
            </span>
            <span
              v-if="roleLabels.has(m.id)"
              class="block text-[11px] text-[var(--accent-primary)]"
            >
              {{ roleLabels.get(m.id)?.join(' · ') }}
            </span>
          </label>
          <Button
            v-if="!readonly"
            size="xs"
            :variant="editing === m.id ? 'subtle' : 'ghost'"
            :disabled="busy || !m.available"
            :aria-label="'配置思考档位 ' + m.label"
            :aria-expanded="editing === m.id"
            @click="edit(m)"
          >
            <SlidersHorizontal :size="12" />档位
          </Button>
          <Button
            v-if="!readonly && m.id !== pending && (m.id !== prefs.model || m.supports_effort)"
            size="xs"
            variant="ghost"
            :disabled="busy || !m.available"
            @click="choose(m)"
          >
            {{ m.id === prefs.model ? '修改强度' : '设为默认' }}
          </Button>
          <input
            :id="'oc-visible-' + m.id"
            type="checkbox"
            :checked="shown.has(m.id)"
            :disabled="busy || (!m.available && !shown.has(m.id))"
            :aria-label="'展示 ' + m.label"
            class="size-4 shrink-0 cursor-pointer accent-[var(--accent-primary)] max-sm:ml-auto disabled:cursor-not-allowed"
            @change="onCheck(m, $event)"
          />
          <EffortEditor
            v-if="!readonly && editing === m.id"
            :model="m"
            :disabled="busy || !m.available"
            @close="editing = ''"
            @save="saveEfforts(m, $event)"
          />
          <div v-if="m.id === pending" class="flex w-full flex-wrap items-center gap-1">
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
    </section>
    <ConfirmDialog
      :open="!!hiding.length"
      :danger="false"
      :loading="busy"
      :title="
        hiding.length === 1
          ? '隐藏「' + hiding[0].label + '」？'
          : '隐藏 ' + hiding.length + ' 个模型？'
      "
      :description="
        '同时清空' +
        affected.map((u) => u.label).join('、') +
        '设置。已有节点保留原选择，发送前需改选或重新勾选。'
      "
      confirm-label="清空并隐藏"
      @update:open="!$event && (hiding = [])"
      @confirm="setVisible(hiding, false)"
    />
  </section>
</template>
