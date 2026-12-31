<script setup lang="ts">
import ModelIcon from '@/components/ui/ModelIcon.vue';
import { computed, onScopeDispose, ref, shallowReactive } from 'vue';
import { ChevronDown, Copy, RefreshCw } from 'lucide-vue-next';
import { useAuthStore } from '@/stores/auth';
import { useProjectStore } from '@/stores/project';
import { authMessage } from '@/lib/authForms';
import { localHttpOnly } from '@/lib/publicDomains';
import { pushToast } from '@/lib/toast';
import type { DemoOption, DemoOptions, DemoPolicy } from '@/types/auth';
import Switch from '@/components/ui/Switch.vue';
import Button from '@/components/ui/Button.vue';
import { demoModelGroups } from './demoModelGroups';
import SettingRow from './SettingRow.vue';
import AccountActions from './AccountActions.vue';
import { useAccountActions } from './accountActions';

const emit = defineEmits<{ network: [] }>();
const auth = useAuthStore();
const admin = auth.client.admin;
const session = auth.view?.state === 'authenticated' ? auth.view.session.id : null;
const sameSession = () => auth.view?.state === 'authenticated' && auth.view.session.id === session;
const project = useProjectStore();
const local = auth.view?.entry === 'local';
const localOnly = localHttpOnly();
const policy = ref<DemoPolicy>();
const expanded = ref('');
const search = ref('');
const selectedOnly = ref(false);
const options = ref<DemoOptions>();
const domains = ref<string[]>([]);
const domain = ref('');
const manual = ref('');
const saving = ref(false);
const savingModels = ref(false);
type ModelEdit = {
  harness: string;
  library: string;
  selected: boolean;
  original: boolean;
  revision: number;
  catalogRevision: string;
};
const modelEdits = shallowReactive(new Map<string, ModelEdit>());
let lastModelRevision: number | undefined;
const loading = ref(false);
const message = ref('');
const modelGroups = computed(() => demoModelGroups(options.value?.items ?? []));
const tags = { local: '本机', intranet: '内网', http: '明文 HTTP' };
let disposed = false;
let generation = 0;
let timer: ReturnType<typeof setTimeout> | undefined;
let debounce: ReturnType<typeof setTimeout> | undefined;
let delay = 1000;
const actions = useAccountActions(load);
const modelLocked = computed(
  () => saving.value || actions.busy || !!actions.pending || auth.masked,
);
const busy = computed(() => modelLocked.value || savingModels.value);
const available = computed(() =>
  policy.value?.harnesses.some(
    (h) => h.enabled && (h.available_count === null || h.available_count > 0),
  ),
);
const status = computed(() => {
  const p = policy.value;
  if (!p) return '';
  if (p.state === 'preparing') return '正在准备共享工作区…';
  if (p.state === 'failed') return '工作区准备失败，可以继续准备。';
  if (!p.enabled)
    return p.link_issued ? '已关闭 · 再次开启后原链接仍然有效' : '已关闭 · 可先选择允许体验的模型';
  if (!available.value) return '暂无可用模型，体验者可浏览历史，暂时无法发送问题。';
  return '已开启 · 所有体验者共用一个工作区，模型用量由你承担。';
});
onScopeDispose(() => {
  disposed = true;
  generation++;
  clearTimeout(timer);
  clearTimeout(debounce);
  manual.value = '';
});
function apply(next: DemoPolicy) {
  if (disposed || next.revision < (policy.value?.revision ?? 0)) return;
  clearTimeout(timer);
  policy.value = next;
  manual.value = '';
  if (next.state === 'preparing') {
    timer = setTimeout(() => {
      if (!disposed) void actions.reload();
    }, delay);
    delay = Math.min(10000, delay * 2);
  } else delay = 1000;
}
async function load() {
  const [next, hosts] = await Promise.all([
    admin.demo(),
    local && !localOnly ? admin.domains() : undefined,
  ]);
  if (disposed) return;
  domains.value = hosts?.domains ?? [];
  if (!domains.value.includes(domain.value)) domain.value = domains.value[0] ?? '';
  apply(next);
  if (expanded.value) await query();
}
function ask(operation: 'toggle' | 'rotate') {
  const p = policy.value;
  if (!p || busy.value) return;
  const rotate = operation === 'rotate';
  const enable = !p.enabled;
  void actions.ask({
    title: rotate ? '重新生成体验链接' : enable ? '开启体验模式' : '关闭体验模式',
    target: '体验用户 · 共享工作区',
    danger: rotate || !enable,
    description: rotate
      ? '旧链接将永久失效。所有体验者立即下线，正在生成的回答会停止。工作区和模型选择保留。'
      : enable
        ? (p.link_issued ? '以前收到链接的人也能重新进入。' : '') +
          '链接被转发后，收到的人也能进入。体验者共享内容，包括草稿和待发附件，可修改或删除这些内容。调用你勾选的模型会消耗你的额度。AI 在你的电脑上运行，无法靠提示词完全隔离本机文件，请只发给完全信任的熟人。'
        : '所有体验者立即下线，正在生成的回答会停止。工作区和模型选择保留，重新开启后原链接仍可使用。',
    submit: async () => {
      apply(rotate ? await admin.rotateDemo(p.revision) : await admin.setDemo(p.revision, enable));
      if (!disposed && expanded.value) await query();
    },
    reloadAfterSubmit: false,
  });
}
async function copy() {
  if (modelLocked.value) return;
  saving.value = true;
  message.value = '';
  manual.value = '';
  try {
    const { url } = await admin.demoLink(local ? domain.value || undefined : undefined);
    if (disposed) return;
    try {
      await navigator.clipboard.writeText(url);
      pushToast('体验链接已复制', { variant: 'success' });
    } catch {
      if (!disposed) manual.value = url;
    }
  } catch (err) {
    message.value = authMessage(err, '未能复制，请检查远程访问设置。');
  } finally {
    saving.value = false;
  }
}
async function query(more = false, quietly = false) {
  const turn = ++generation;
  clearTimeout(debounce);
  const h = expanded.value;
  if (!h) {
    loading.value = false;
    return;
  }
  const before = options.value;
  const append = more && before?.revision === policy.value?.revision;
  const previousCount = before?.items.length ?? 0;
  loading.value = !quietly || !before;
  try {
    const page = await admin.demoOptions(
      project.libraryId,
      h,
      search.value,
      selectedOnly.value,
      append ? before?.catalog.next_cursor : null,
    );
    if (disposed || generation !== turn) return;
    // Rebuild the visible range if the write invalidated the previous cursor.
    if (!append) {
      const minimum = previousCount + (more ? 1 : 0);
      while (page.items.length < minimum && page.catalog.next_cursor) {
        const next = await admin.demoOptions(
          project.libraryId,
          h,
          search.value,
          selectedOnly.value,
          page.catalog.next_cursor,
        );
        if (disposed || generation !== turn) return;
        page.items.push(...next.items);
        page.catalog = next.catalog;
      }
    }
    if (page.revision !== policy.value?.revision) {
      if ((quietly && before) || savingModels.value) return;
      options.value = undefined;
      message.value = '设置刚有变化，请刷新后核对。';
      return;
    }
    if (append && before) page.items.unshift(...before.items);
    options.value = page;
  } catch (err) {
    if (generation === turn && (!quietly || !before) && !savingModels.value) {
      options.value = undefined;
      message.value = authMessage(err, '暂时无法读取模型，请重新展开或刷新。');
    }
  } finally {
    if (generation === turn) loading.value = false;
  }
}
function expand(id: string) {
  generation++;
  search.value = '';
  selectedOnly.value = false;
  options.value = undefined;
  expanded.value = id;
  message.value = '';
  void query();
}
function filter() {
  generation++;
  clearTimeout(debounce);
  options.value = undefined;
  loading.value = true;
  debounce = setTimeout(() => void query(), 220);
}
async function save(operation: () => Promise<DemoPolicy>, open?: string) {
  if (busy.value) return;
  saving.value = true;
  message.value = '';
  try {
    const next = await operation();
    if (disposed) return;
    apply(next);
    if (open && expanded.value !== open) expand(open);
    else if (expanded.value) await query();
  } catch (err) {
    if (disposed) return;
    message.value = authMessage(err, '暂时无法确认操作结果，已重新读取设置。');
    await actions.reload();
  } finally {
    saving.value = false;
  }
}
function modelSelected(item: DemoOption) {
  return modelEdits.get(item.option_id)?.selected ?? item.selected;
}
async function saveModels(revision: number) {
  if (savingModels.value) return;
  savingModels.value = true;
  message.value = '';
  const saved = new Map<string, boolean>();
  try {
    while (modelEdits.size && sameSession()) {
      const [id, edit] = modelEdits.entries().next().value!;
      if (auth.masked || edit.library !== project.libraryId)
        throw new Error('连接中断，未能保存剩余的模型勾选。');
      if ((saved.get(id) ?? edit.original) === edit.selected) {
        modelEdits.delete(id);
        continue;
      }
      // A grant changes the policy revision, which also invalidates the old catalog token.
      let catalogRevision = edit.catalogRevision;
      if (edit.revision !== revision) {
        const page = await admin.demoOptions(edit.library, edit.harness, '', false);
        if (!sameSession() || edit.library !== project.libraryId) return;
        if (page.revision !== revision) throw new Error('设置刚有变化，请核对模型勾选。');
        if (modelEdits.get(id) !== edit) continue;
        catalogRevision = page.catalog.revision;
      }
      const next = await admin.selectDemo(
        edit.library,
        edit.harness,
        revision,
        id,
        edit.selected,
        catalogRevision,
      );
      if (!sameSession() || edit.library !== project.libraryId) return;
      revision = lastModelRevision = next.revision;
      saved.set(id, edit.selected);
      apply(next);
      const row =
        expanded.value === edit.harness && options.value && options.value.revision <= revision
          ? options.value.items.find((item) => item.option_id === id)
          : undefined;
      if (row) row.selected = edit.selected;
      if (modelEdits.get(id)?.selected === edit.selected) modelEdits.delete(id);
    }
  } catch (err) {
    modelEdits.clear();
    if (disposed || !sameSession()) return;
    message.value = authMessage(err, '未能确认模型勾选是否保存，请核对当前选择。');
    await actions.reload();
    return;
  } finally {
    modelEdits.clear();
    savingModels.value = false;
  }
  if (!disposed && sameSession() && expanded.value) void query(false, true);
}
function toggleModel(item: DemoOption, input: HTMLInputElement) {
  const page = options.value;
  const revision = policy.value?.revision;
  const harness = expanded.value;
  if (
    !modelLocked.value &&
    page &&
    revision !== undefined &&
    (page.revision === revision || lastModelRevision === revision) &&
    policy.value?.harnesses.some((group) => group.harness_id === harness && group.enabled) &&
    (item.available || !input.checked)
  ) {
    modelEdits.set(item.option_id, {
      harness,
      library: project.libraryId,
      selected: input.checked,
      original: item.selected,
      revision: page.revision,
      catalogRevision: page.catalog.revision,
    });
    void saveModels(revision);
  }
  input.checked = modelSelected(item);
}
</script>

<template>
  <AccountActions :actions="actions">
    <template #intro
      >只向完全可信的熟人分享链接。体验者共用一个工作区，可以查看和修改彼此的内容。</template
    >
    <section v-if="policy" class="rounded-xl border border-[var(--border-default)] px-4 pb-3">
      <SettingRow label="体验模式" :description="status">
        <div class="flex flex-wrap items-center gap-3">
          <Button variant="outline" size="sm" :disabled="modelLocked || !policy.can_copy" @click="copy"
            ><Copy :size="14" />复制体验链接</Button
          >
          <Switch
            aria-label="体验模式"
            :model-value="policy.enabled"
            :disabled="busy"
            @update:model-value="ask('toggle')"
          />
        </div>
      </SettingRow>
      <div class="flex flex-wrap items-center gap-2 text-xs">
        <Button
          v-if="policy.state === 'failed'"
          :disabled="busy"
          size="sm"
          @click="save(() => admin.setDemo(policy!.revision, true))"
          >继续准备</Button
        >
        <template v-if="policy.state === 'ready' && !policy.can_copy">
          <span>{{ localOnly ? '分享链接需要先启用 HTTPS 和远程访问。' : '请先启用公网域名。' }}</span>
          <Button v-if="local" size="sm" variant="outline" @click="emit('network')"
            >前往远程访问</Button
          >
        </template>
        <select
          v-if="local && domains.length > 1"
          v-model="domain"
          aria-label="体验链接域名"
          class="curio-select h-9 max-w-full pl-2.5"
          @change="manual = ''"
        >
          <option v-for="host in domains" :key="host">{{ host }}</option>
        </select>
        <button
          v-if="policy.link_issued"
          class="ml-auto inline-flex min-h-9 items-center gap-1 text-[var(--text-secondary)] hover:underline"
          :disabled="busy"
          @click="ask('rotate')"
        >
          <RefreshCw :size="13" />重新生成链接
        </button>
      </div>
      <div v-if="manual" class="flex items-center gap-2 py-2">
        <input
          aria-label="请手动复制体验链接"
          readonly
          class="min-w-0 flex-1 bg-transparent"
          :value="manual"
          @focus="($event.target as HTMLInputElement).select()"
        /><Button size="sm" variant="ghost" @click="manual = ''">隐藏</Button>
      </div>
      <p class="mb-2 mt-3 text-xs text-[var(--text-secondary)]">
        选择可供体验的 Harness 和模型。新增模型默认不开放。
      </p>
      <p v-if="message" role="alert" class="text-xs text-[var(--status-danger)]">
        {{ message }} <button class="underline" @click="actions.reload()">刷新</button>
      </p>
      <div
        v-for="group in policy.harnesses"
        :key="group.harness_id"
        class="border-t border-[var(--border-default)]"
      >
        <div class="flex min-h-12 items-center gap-2">
          <input
            type="checkbox"
            class="size-4"
            :aria-label="'允许体验 ' + group.display_name"
            :checked="group.enabled"
            :disabled="busy"
            @change="
              save(
                () => admin.demoGroup(policy!.revision, group.harness_id, !group.enabled),
                group.enabled ? undefined : group.harness_id,
              )
            "
          />
          <button
            type="button"
            class="flex min-w-0 flex-1 flex-wrap items-center gap-2 py-3 text-left"
            :aria-expanded="expanded === group.harness_id"
            @click="expand(expanded === group.harness_id ? '' : group.harness_id)"
          >
            <span class="font-medium">{{ group.display_name }}</span>
            <span class="ml-auto text-xs text-[var(--text-secondary)]"
              >已选 {{ group.selected_count }} ·
              {{ group.enabled ? '可用 ' + (group.available_count ?? '…') : '未开放' }}</span
            >
            <ChevronDown
              class="size-4 transition-transform duration-150 ease-[var(--ease-standard)]"
              :stroke-width="1.75"
              :class="{ 'rotate-180': expanded === group.harness_id }"
            />
          </button>
        </div>
        <Transition name="curio-fade">
          <div
            v-if="expanded === group.harness_id"
            class="mb-3 rounded-[var(--radius-md)] bg-[var(--bg-subtle)] p-3"
          >
            <div class="flex flex-wrap items-center gap-3">
              <input
                v-model="search"
                type="search"
                aria-label="搜索体验模型"
                placeholder="搜索模型或连接"
                class="curio-input h-8 min-w-24 flex-1 px-2.5 text-sm"
                @input="filter"
              />
              <label class="flex items-center gap-1.5 text-xs"
                ><input v-model="selectedOnly" type="checkbox" @change="filter" />仅看已选</label
              >
            </div>
            <p v-if="!group.enabled" class="mt-2 text-xs">勾选上方 Harness 后可编辑开放范围。</p>
            <p v-else-if="!group.selected_count" class="mt-2 text-xs">请选择供体验的模型。</p>
            <div class="max-h-72 overflow-auto" :aria-busy="loading">
              <div
                v-for="[key, provider] in modelGroups"
                :key="key"
                role="group"
                :aria-label="provider.name"
                class="border-b border-[var(--border-default)] last:border-0"
              >
                <h4 class="sticky top-0 bg-[var(--bg-subtle)] py-2 text-xs font-medium text-[var(--text-secondary)] [overflow-wrap:anywhere]">
                  {{ provider.name }}
                  <span v-for="tag in provider.tags" :key="tag" class="ml-1 rounded border px-1">
                    {{ tags[tag] }}
                  </span>
                </h4>
                <label
                  v-for="{ option: item, name } in provider.items"
                  :key="item.option_id"
                  class="flex min-h-10 items-center gap-2.5 py-1.5 pl-2 has-[:disabled]:opacity-60"
                >
                  <input
                    type="checkbox"
                    class="size-4 shrink-0"
                    :checked="modelSelected(item)"
                    :disabled="
                      modelLocked || !group.enabled || (!item.available && !modelSelected(item))
                    "
                    @change="toggleModel(item, $event.target as HTMLInputElement)"
                  />
                  <ModelIcon :model="name" />
                  <span class="min-w-0 break-all">{{ name }}</span>
                  <span v-if="!item.available" class="shrink-0 text-xs text-[var(--text-secondary)]">暂不可用</span>
                </label>
              </div>
              <p
                v-if="!loading && !options?.items.length"
                class="py-3 text-xs text-[var(--text-secondary)]"
              >
                没有匹配的模型
              </p>
              <Button
                v-if="options?.catalog.next_cursor"
                variant="ghost"
                size="sm"
                :disabled="loading"
                @click="query(true)"
                >加载更多</Button
              >
            </div>
          </div>
        </Transition>
      </div>
    </section>
  </AccountActions>
</template>
<style scoped>
input[type='checkbox'] {
  accent-color: var(--accent-primary);
}
button:not(:disabled),
input[type='checkbox']:not(:disabled) {
  cursor: pointer;
}
</style>
