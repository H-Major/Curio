<script setup lang="ts">
import { computed, onScopeDispose, ref, watch } from 'vue';
import { ChevronDown, Copy, RefreshCw } from 'lucide-vue-next';
import { useAuthStore } from '@/stores/auth';
import { useProjectStore } from '@/stores/project';
import { authMessage } from '@/lib/authForms';
import { pushToast } from '@/lib/toast';
import type { DemoOption, DemoOptions, DemoPolicy } from '@/types/auth';
import Switch from '@/components/ui/Switch.vue';
import Button from '@/components/ui/Button.vue';
import SettingRow from './SettingRow.vue';
import AccountActions from './AccountActions.vue';
import { useAccountActions } from './accountActions';

const props = defineProps<{ revision: number }>();
const emit = defineEmits<{
  changed: [policy: DemoPolicy, saved: boolean];
  security: [];
  network: [];
}>();
const auth = useAuthStore();
const admin = auth.client.admin;
const project = useProjectStore();
const local = auth.view?.entry === 'local';
const policy = ref<DemoPolicy>();
const expanded = ref('');
const search = ref('');
const selectedOnly = ref(false);
const options = ref<DemoOptions>();
const domains = ref<string[]>([]);
const domain = ref('');
const manual = ref('');
const saving = ref(false);
const loading = ref(false);
const message = ref('');
const duplicateNames = computed(() => {
  const known = new Set<string>();
  const duplicates = new Set<string>();
  for (const item of options.value?.items ?? []) {
    const key = item.connection_label + '\n' + item.model_label;
    if (known.has(key)) duplicates.add(key);
    known.add(key);
  }
  return duplicates;
});
const tags = { local: '本机', intranet: '内网', http: '明文 HTTP' };
let disposed = false;
let generation = 0;
let timer: ReturnType<typeof setTimeout> | undefined;
let debounce: ReturnType<typeof setTimeout> | undefined;
let delay = 1000;
const actions = useAccountActions(load);
const busy = computed(() => saving.value || actions.busy || !!actions.pending || auth.masked);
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
function apply(next: DemoPolicy, saved = true) {
  if (disposed || next.revision < (policy.value?.revision ?? 0)) return;
  clearTimeout(timer);
  policy.value = next;
  manual.value = '';
  emit('changed', next, saved);
  if (next.state === 'preparing') {
    timer = setTimeout(() => {
      if (!disposed) void actions.reload();
    }, delay);
    delay = Math.min(10000, delay * 2);
  } else delay = 1000;
}
async function load() {
  const [next, hosts] = await Promise.all([admin.demo(), local ? admin.domains() : undefined]);
  if (disposed) return;
  domains.value = hosts?.domains ?? [];
  if (!domains.value.includes(domain.value)) domain.value = domains.value[0] ?? '';
  apply(next, false);
  if (expanded.value) await query();
}
watch(
  () => props.revision,
  (revision) => {
    if (policy.value && revision > policy.value.revision) void actions.reload();
  },
);
function ask(operation: 'toggle' | 'rotate') {
  const p = policy.value;
  if (!p || busy.value) return;
  const rotate = operation === 'rotate';
  const enable = !p.enabled;
  void actions.ask({
    title: rotate ? '重新生成体验链接' : enable ? '开启体验模式' : '关闭体验模式',
    target: '体验管理员 · 共享工作区',
    recent: false,
    danger: rotate || !enable,
    description: rotate
      ? '旧链接将永久失效。所有体验者立即下线，正在生成的回答会停止。工作区和模型选择保留。'
      : enable
        ? (p.link_issued ? '以前收到链接的人也能重新进入。' : '') +
          '持有链接的人可以调用你勾选的模型，消耗你的额度，并查看、修改或删除体验区内容，包括草稿和待发附件。首次开放后 AI 程序始终需要沙箱。'
        : '所有体验者立即下线，正在生成的回答会停止。工作区和模型选择保留，重新开启后原链接仍可使用。',
    submit: async () => {
      apply(rotate ? await admin.rotateDemo(p.revision) : await admin.setDemo(p.revision, enable));
      if (!disposed && expanded.value) await query();
    },
    reloadAfterSubmit: false,
  });
}
async function copy() {
  if (busy.value) return;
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
    message.value = authMessage(err, '未能复制，请检查公网访问设置。');
  } finally {
    saving.value = false;
  }
}
async function query(more = false) {
  const turn = ++generation;
  clearTimeout(debounce);
  const h = expanded.value;
  if (!h) {
    loading.value = false;
    return;
  }
  loading.value = true;
  const before = options.value;
  try {
    const page = await admin.demoOptions(
      project.libraryId,
      h,
      search.value,
      selectedOnly.value,
      more ? before?.catalog.next_cursor : null,
    );
    if (disposed || generation !== turn) return;
    // Restore visible pages after a mutation replaces the old cursors.
    if (!more && before) {
      while (page.items.length < before.items.length && page.catalog.next_cursor) {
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
      options.value = undefined;
      message.value = '设置刚有变化，请刷新后核对。';
      return;
    }
    if (more && before) page.items.unshift(...before.items);
    options.value = page;
  } catch (err) {
    if (generation === turn) {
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
function toggleModel(item: DemoOption) {
  const page = options.value;
  const h = expanded.value;
  if (!page || loading.value || page.revision !== policy.value?.revision) return;
  void save(() =>
    admin.selectDemo(
      project.libraryId,
      h,
      page.revision,
      item.option_id,
      !item.selected,
      page.catalog.revision,
    ),
  );
}
</script>

<template>
  <AccountActions :actions="actions" compact>
    <section v-if="policy" class="rounded-xl border border-[var(--border-default)] px-4 pb-3">
      <SettingRow label="体验模式" :description="status">
        <div class="flex flex-wrap items-center gap-3">
          <Button variant="outline" size="sm" :disabled="busy || !policy.can_copy" @click="copy"
            ><Copy :size="14" />复制体验链接</Button
          >
          <Switch
            aria-label="体验模式"
            :model-value="policy.enabled"
            :disabled="busy || policy.sandbox_mode !== 'auto'"
            @update:model-value="ask('toggle')"
          />
        </div>
      </SettingRow>
      <div class="flex flex-wrap items-center gap-2 text-xs">
        <Button
          v-if="policy.sandbox_mode !== 'auto'"
          size="sm"
          variant="outline"
          @click="emit('security')"
          >前往安全设置</Button
        >
        <Button
          v-if="policy.state === 'failed'"
          :disabled="busy"
          size="sm"
          @click="save(() => admin.setDemo(policy!.revision, true))"
          >继续准备</Button
        >
        <template v-if="policy.state === 'ready' && !policy.can_copy">
          <span>请先启用公网域名。</span>
          <Button v-if="local" size="sm" variant="outline" @click="emit('network')"
            >前往公网访问</Button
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
          <div v-if="expanded === group.harness_id" class="mb-3 rounded-[var(--radius-md)] bg-[var(--bg-subtle)] p-3">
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
            <label
              v-for="item in options?.items"
              :key="item.option_id"
              class="flex min-h-12 items-center gap-2.5 py-1.5 has-[:disabled]:opacity-60"
            >
              <input
                type="checkbox"
                class="size-4 shrink-0"
                :checked="item.selected"
                :disabled="busy || loading || !group.enabled || (!item.available && !item.selected)"
                @change="toggleModel(item)"
              />
              <span class="min-w-0 break-all"
                >{{ item.model_label
                }}<span class="block text-xs text-[var(--text-secondary)]"
                  >{{ [item.provider, item.connection_label].filter(Boolean).join(' · ')
                  }}{{
                    duplicateNames.has(item.connection_label + '\n' + item.model_label)
                      ? ' · ' + item.option_id.slice(-6)
                      : ''
                  }}
                  <span
                    v-for="tag in item.source_tags"
                    :key="tag"
                    class="ml-1 rounded border px-1"
                    >{{ tags[tag] }}</span
                  >
                  {{ item.available ? '' : '· 暂不可用' }}</span
                ></span
              >
            </label>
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
