<script setup lang="ts">
import { computed, inject, nextTick, useId, onBeforeUnmount, ref, watch } from 'vue';
import { PopoverAnchor, PopoverContent, PopoverPortal, PopoverRoot } from 'reka-ui';
import { File, Folder, Check, ChevronDown, Monitor, Search, X, Unlink } from 'lucide-vue-next';
import PathCandidate from './PathCandidate.vue';
import ModelIcon from '@/components/ui/ModelIcon.vue';
import { useSidebarLayout } from '@/composables/useSidebarLayout';
import { useBranchStore } from '@/stores/branch';
import { useProjectStore } from '@/stores/project';
import AllDevicesIcon from '@/remote/AllDevicesIcon.vue';
import { useControls, useLayer } from '@/remote/controller';
import { folderColor } from '@/lib/accentTheme';
import { formatRelativeTime } from '@/lib/utils';
import { pushToast } from '@/lib/toast';
import type { SessionCandidate as Candidate } from '@/types/api';

import type { PathItem } from '@/lib/pathSpans';
import { useDevelopment } from '@/lib/development';

const development = useDevelopment();
const listId = useId();
const pages = [
  { id: 'files', label: '文件' },
  { id: 'sessions', label: '会话' },
] as const;
type Page = (typeof pages)[number]['id'];
const page = ref<Page>('sessions');
const files = computed(() => page.value === 'files');
const paths = ref<PathItem[]>([]);
const searchLabel = computed(() => (files.value ? '搜索文件或目录' : '搜索会话或项目'));
const props = defineProps<{
  target?: { project_id: string; development_id: string; branch_id?: string };
  body?: string;
  branch: string;
  title: string;
  disabled: boolean;
}>();
const selected = defineModel<Candidate[]>({ required: true });
const emit = defineEmits<{ focusComposer: []; opening: []; insert: [item: PathItem] }>();
const { isMobile } = useSidebarLayout();
const branches = useBranchStore();
const layer = useLayer();
const controls = useControls();
const projects = useProjectStore();
const workspace = inject<{ navigateToBranch: (tree: string, branch: string) => void } | undefined>(
  'workspaceActions',
  undefined,
);
const open = ref(false);
type PickerMode = 'pick' | 'manage' | 'mention';
const mode = ref<PickerMode>('pick');
const manage = computed(() => mode.value === 'manage');
const pending = ref(false);
const error = ref('');
const query = ref('');
const device = ref('');
const expanded = ref(false);
const options = ref<Candidate[]>([]);
const closeButton = ref<HTMLButtonElement>();
const search = ref<HTMLInputElement>();
const list = ref<HTMLElement>();
const cursor = ref(0);
let sequence = 0;
const deviceOf = (r: Candidate) => (r.address.includes(':') ? r.address.split(':')[0] : 'local');
const devices = computed(() => {
  const rows = new Map([
    ['', '全部'],
    ['local', controls?.name() || '本机'],
  ]);
  for (const r of options.value) if (deviceOf(r) !== 'local') rows.set(deviceOf(r), r.device);
  return Array.from(rows, ([id, name]) => ({ id, name }));
});
const results = computed(() => {
  const filter = query.value.toLocaleLowerCase().trim();
  return options.value
    .filter(
      (r) =>
        r.address !== props.branch &&
        (!device.value || deviceOf(r) === device.value) &&
        (r.name + ' ' + r.project).toLocaleLowerCase().includes(filter),
    )
    .sort((a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at));
});
const chosen = computed(() => new Set(selected.value.map((r) => r.address)));
function color(item: Candidate) {
  const project =
    deviceOf(item) === 'local' && projects.projects.find((p) => p.id === item.project_id);
  const current = project
    ? project.icon_color
    : controls?.projectColor?.(deviceOf(item), item.project_id);
  return folderColor(current ?? item.icon_color ?? undefined);
}
function show(source: PickerMode) {
  if (props.disabled) return;
  mode.value = source;
  device.value = query.value = '';
  open.value = true;
  page.value = source === 'mention' && props.target ? 'files' : 'sessions';
  emit('opening');
  load();
}
let controller: AbortController | undefined;
let timer: ReturnType<typeof setTimeout> | undefined;
function cancel() {
  sequence++;
  controller?.abort();
  clearTimeout(timer);
}
function load() {
  cancel();
  const seq = sequence;
  options.value = [];
  paths.value = [];
  error.value = '';
  cursor.value = 0;
  expanded.value = false;
  pending.value = true;
  if (files.value) {
    if (!props.target) {
      pending.value = false;
      return;
    }
    controller = new AbortController();
    const signal = controller.signal;
    const body = { ...props.target, action: 'search', query: query.value };
    async function read() {
      try {
        const result = await development.request<{ items: PathItem[]; complete: boolean }>(
          'files',
          body,
          signal,
        );
        if (seq !== sequence) return;
        paths.value = result.items;
        pending.value = !result.complete;
        if (!result.complete) timer = setTimeout(read, 160);
      } catch {
        if (seq !== sequence) return;
        pending.value = false;
        error.value = '未能读取工作目录。';
      }
    }
    void read();
    return;
  }
  void (
    manage.value
      ? branches.sessionReferences(props.branch)
      : branches.sessionCandidates(controls?.connected?.())
  )
    .then((rows) => {
      if (seq === sequence) options.value = rows;
    })
    .catch(() => {
      if (seq === sequence) error.value = '未能读取会话，请重试。';
    })
    .finally(() => {
      if (seq === sequence) pending.value = false;
    });
}
function activate(id: Page) {
  if (page.value === id) return;
  page.value = id;
  load();
  void nextTick(() => {
    document.getElementById(listId + id)?.scrollIntoView?.({ block: 'nearest', inline: 'nearest' });
  });
}
function insert(item: PathItem) {
  if (props.disabled || !props.target) return;
  open.value = false;
  emit('insert', item);
}
watch(
  query,
  () => {
    if (open.value && files.value) load();
    cursor.value = 0;
  },
  { flush: 'sync' },
);
watch([() => props.body, () => props.branch, () => props.disabled], () => {
  if (open.value && !manage.value) open.value = false;
});
watch(
  () => JSON.stringify(props.target),
  () => {
    if (open.value && files.value) load();
  },
  { flush: 'sync' },
);
function updateFocus(action: 'open' | 'select' | 'close') {
  const manual = isMobile.value || window.matchMedia?.('(pointer: coarse)').matches;
  if (manual) {
    if (action !== 'open') return;
    // 键入 @ 时继续搜索。点按钮则移出发送框，避免保留软键盘。
    if (mode.value !== 'mention') return closeButton.value?.focus({ preventScroll: true });
  }
  if (action === 'close') return emit('focusComposer');
  void nextTick(() => {
    if (open.value) search.value?.focus({ preventScroll: true });
  });
}
function choose(r: Candidate) {
  if (props.disabled) return;
  if (manage.value) {
    if (deviceOf(r) === 'local') workspace?.navigateToBranch(r.tree_id, r.address);
    else if (!controls?.jump?.(deviceOf(r), r.tree_id, r.address.split(':')[1])) {
      pushToast('请先连接 ' + r.device, { variant: 'warning' });
      return;
    }
    open.value = false;
  } else {
    if (!chosen.value.has(r.address)) {
      if (selected.value.length >= 20)
        return pushToast('一次最多附带 20 个会话', { variant: 'warning' });
      selected.value = [...selected.value, r];
    }
    updateFocus('select');
  }
}
async function revoke(r: Candidate) {
  if (!r.reference) return;
  try {
    await branches.revokeReference(props.branch, r.reference);
    options.value = options.value.filter((t) => t.reference !== r.reference);
  } catch {
    pushToast('解除引用失败，请重试。', { variant: 'danger' });
  }
}
const count = computed(() => (files.value ? paths.value.length : results.value.length));
function navigate(e: KeyboardEvent) {
  if (e.isComposing || e.keyCode === 229 || e.altKey || e.ctrlKey || e.shiftKey || e.metaKey)
    return;
  if (!manage.value && ['ArrowLeft', 'ArrowRight'].includes(e.key)) {
    e.preventDefault();
    e.stopPropagation();
    const index = pages.findIndex((p) => p.id === page.value);
    activate(pages[(index + (e.key === 'ArrowRight' ? 1 : -1) + pages.length) % pages.length].id);
    return;
  }
  if (e.target !== search.value || !['Enter', 'ArrowUp', 'ArrowDown'].includes(e.key)) return;
  e.preventDefault();
  e.stopPropagation();
  const n = count.value;
  if (!n) return;
  if (e.key === 'Enter')
    return files.value ? insert(paths.value[cursor.value]) : choose(results.value[cursor.value]);
  cursor.value = (cursor.value + (e.key === 'ArrowDown' ? 1 : -1) + n) % n;
  list.value?.children[cursor.value]?.scrollIntoView?.({ block: 'nearest' });
}
async function drop(value: string) {
  if (props.disabled) return;
  const branch = props.branch;
  const token = sequence;
  try {
    const [library, id] = JSON.parse(value);
    if (library !== projects.libraryId || id === branch) return;
    const row = (await branches.sessionCandidates()).find((r) => r.address === id);
    if (token === sequence && branch === props.branch && row && !manage.value) choose(row);
  } catch {
    pushToast('未能添加会话，请重试。', { variant: 'warning' });
  }
}
watch(results, () => {
  cursor.value = 0;
  if (list.value) list.value.scrollTop = 0;
});
watch(open, (v) => {
  if (!v) {
    cancel();
    mode.value = 'pick';
    updateFocus('close');
  }
});
onBeforeUnmount(cancel);
defineExpose({ show, drop });
</script>
<template>
  <PopoverRoot v-model:open="open">
    <PopoverAnchor as-child><span class="pointer-events-none absolute inset-0" /></PopoverAnchor>
    <PopoverPortal :to="layer">
      <PopoverContent
        side="top"
        align="start"
        :side-offset="8"
        :collision-padding="10"
        style="max-height: min(27rem, var(--reka-popover-content-available-height))"
        class="session-picker pointer-events-auto z-50 flex w-[min(33rem,calc(100vw-1.5rem))] flex-col rounded-2xl border border-[var(--border-default)] bg-[var(--bg-surface)] p-2 text-sm text-[var(--text-primary)] shadow-[var(--shadow-popover)]"
        :aria-label="manage ? '已引用的会话' : '引用会话'"
        @open-auto-focus.prevent="updateFocus('open')"
        @close-auto-focus.prevent
      >
        <div class="mb-1 flex items-center gap-2 px-2 py-1 text-xs text-[var(--text-secondary)]">
          <span v-if="manage" class="truncate">已引用的会话 · {{ title }}</span>
          <div
            v-else
            class="flex gap-4 overflow-x-auto text-sm"
            role="tablist"
            aria-label="引用类型"
            @keydown="navigate"
          >
            <button
              v-for="p of pages"
              :id="listId + p.id"
              :key="p.id"
              type="button"
              role="tab"
              :aria-selected="page === p.id"
              class="shrink-0 border-b-2 border-transparent py-1 aria-selected:border-current aria-selected:font-semibold aria-selected:text-[var(--text-primary)]"
              @mousedown.prevent
              @click="activate(p.id)"
            >
              {{ p.label }}
            </button>
          </div>
          <button
            ref="closeButton"
            type="button"
            aria-label="关闭"
            class="ml-auto rounded-full p-1 hover:bg-[var(--bg-subtle)]"
            @click="open = false"
          >
            <X :size="15" />
          </button>
        </div>
        <label
          class="mb-2 flex shrink-0 items-center gap-2 rounded-xl bg-[var(--bg-subtle)] px-3 py-2 text-[var(--text-muted)]"
        >
          <Search :size="16" /><input
            ref="search"
            v-model="query"
            :aria-label="searchLabel"
            :placeholder="searchLabel"
            role="combobox"
            aria-expanded="true"
            :aria-controls="listId"
            :aria-activedescendant="count ? listId + '-' + cursor : undefined"
            class="min-w-0 flex-1 bg-transparent text-base text-[var(--text-primary)] outline-none desktop:text-sm"
            @keydown="navigate"
            @focus="expanded = false"
          />
        </label>
        <div v-if="!files" class="relative mb-2">
          <div class="hidden gap-1 overflow-x-auto desktop:flex">
            <button
              v-for="d in devices"
              :key="d.id"
              type="button"
              class="tab"
              :aria-pressed="device === d.id"
              @click="
                device = d.id;
                updateFocus('select');
              "
            >
              <component :is="d.id ? Monitor : AllDevicesIcon" :size="15" />{{ d.name }}
            </button>
          </div>
          <button
            type="button"
            class="tab desktop:!hidden"
            :aria-expanded="expanded"
            @click="expanded = !expanded"
          >
            <component :is="device ? Monitor : AllDevicesIcon" :size="15" />{{
              devices.find((d) => d.id === device)?.name
            }}<ChevronDown :size="14" />
          </button>
          <div
            v-if="expanded"
            class="absolute top-full z-10 mt-1 max-h-48 w-full overflow-auto rounded-xl border border-[var(--border-default)] bg-[var(--bg-surface)] p-1 shadow-[var(--shadow-popover)] desktop:hidden"
          >
            <button
              v-for="d in devices"
              :key="d.id"
              type="button"
              class="flex h-11 w-full items-center gap-2 rounded-lg px-3 hover:bg-[var(--bg-subtle)]"
              @click="
                device = d.id;
                expanded = false;
              "
            >
              <component :is="d.id ? Monitor : AllDevicesIcon" :size="16" />{{ d.name
              }}<Check
                v-if="device === d.id"
                class="ml-auto text-[var(--accent-primary)]"
                :size="16"
              />
            </button>
          </div>
        </div>
        <div v-if="!count" role="status" class="p-5 text-center text-[var(--text-muted)]">
          {{
            error ||
            (files
              ? !target
                ? '当前提问没有可搜索的工作目录'
                : pending
                  ? '正在搜索…'
                  : '没有匹配的文件或目录'
              : pending
                ? '正在读取会话…'
                : query
                  ? '没有匹配的会话'
                  : manage
                    ? '还没有引用会话'
                    : '暂无其他会话')
          }}
          <button v-if="error" class="text-[var(--accent-primary)]" type="button" @click="load">
            重试
          </button>
        </div>
        <div
          v-if="files"
          :id="listId"
          ref="list"
          role="listbox"
          class="min-h-0 overflow-y-auto overscroll-contain"
        >
          <button
            v-for="(item, i) in paths"
            :id="listId + '-' + i"
            :key="item.path"
            type="button"
            role="option"
            :aria-selected="cursor === i"
            :title="item.path"
            :class="{ focused: cursor === i }"
            class="flex min-h-12 w-full items-center gap-2 rounded-lg px-2 text-left hover:bg-[var(--bg-subtle)]"
            @pointermove="cursor = i"
            @mousedown.prevent
            @click="insert(item)"
          >
            <component :is="item.kind === 'directory' ? Folder : File" :size="16" />
            <PathCandidate :path="item.path" :query="query" />
            <small class="text-[var(--text-muted)]">{{
              item.kind === 'directory' ? '目录' : '文件'
            }}</small>
          </button>
        </div>
        <div
          v-else
          :id="listId"
          ref="list"
          role="listbox"
          class="space-y-1 overflow-y-auto overscroll-contain"
        >
          <div
            v-for="(r, i) in results"
            :id="listId + '-' + i"
            :key="r.address"
            role="option"
            :aria-selected="chosen.has(r.address)"
            class="tinted flex items-center rounded-[var(--radius-md)]"
            :class="{ focused: cursor === i }"
            :style="color(r)"
            @pointermove="cursor = i"
          >
            <button
              type="button"
              class="flex h-11 min-w-0 flex-1 cursor-pointer items-center gap-2 px-2 text-left desktop:h-10"
              :title="[r.name, r.project, r.device].join(' · ')"
              :aria-pressed="manage ? undefined : chosen.has(r.address)"
              @click="choose(r)"
            >
              <ModelIcon :model="r.model" :size="15" />
              <span class="min-w-0 flex-1 truncate font-medium">{{ r.name }}</span>
              <small class="max-w-[22%] truncate text-xs text-[var(--text-secondary)]">{{
                r.project
              }}</small>
              <small
                v-if="!device && devices.length > 2"
                class="max-w-[18%] truncate text-xs text-[var(--text-secondary)]"
                >{{ deviceOf(r) === 'local' ? devices[1].name : r.device }}</small
              >
              <span class="shrink-0 text-xs text-[var(--text-muted)]">{{
                formatRelativeTime(r.updated_at)
              }}</span>
              <Check
                v-if="!manage"
                :size="16"
                class="shrink-0 text-[var(--accent-primary)]"
                :class="{ invisible: !chosen.has(r.address) }"
              />
            </button>
            <button
              v-if="manage"
              type="button"
              class="p-2 text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
              :aria-label="'解除引用 ' + r.name"
              title="解除引用"
              @click="revoke(r)"
            >
              <Unlink :size="16" />
            </button>
          </div>
        </div>
      </PopoverContent>
    </PopoverPortal>
  </PopoverRoot>
  <div v-if="selected.length" class="contents">
    <span
      v-for="r in selected"
      :key="r.address"
      class="draft-chip tinted"
      :title="r.name"
      :style="color(r)"
    >
      <ModelIcon :model="r.model" :size="14" />
      <span class="truncate"
        >{{ r.name
        }}{{
          selected.some((t) => t.address !== r.address && t.name === r.name)
            ? ' · ' + r.project
            : ''
        }}</span
      >
      <span
        v-if="deviceOf(r) !== 'local'"
        class="inline-flex min-w-0 max-w-[45%] items-center gap-1 text-[var(--text-secondary)]"
      >
        <Monitor :size="13" class="shrink-0" aria-hidden="true" />
        <bdi class="truncate">{{ r.device }}</bdi>
      </span>
      <button
        type="button"
        class="draft-remove grid size-5 shrink-0 place-items-center rounded-full hover:bg-[var(--bg-subtle)]"
        :disabled="disabled"
        :aria-label="'移除 ' + r.name"
        @click="selected = selected.filter((t) => t.address !== r.address)"
      >
        <X :size="15" />
      </button>
    </span>
  </div>
</template>
<style scoped>
:global(.session-picker) {
  --accent-primary: var(--text-primary);
  --accent-primary-soft: color-mix(in srgb, var(--text-primary) 10%, var(--bg-surface));
}
.tab {
  display: inline-flex;
  align-items: center;
  flex: none;
  gap: 6px;
  white-space: nowrap;
  border-radius: var(--radius-md);
  padding: 7px 10px;
  cursor: pointer;
  color: var(--text-secondary);
}
.tab:hover,
.tab[aria-expanded] {
  background: var(--bg-subtle);
}
.tab[aria-pressed='true'] {
  background: var(--accent-primary-soft);
  color: var(--accent-primary);
}
.tinted {
  background: color-mix(in srgb, var(--folder-light, var(--text-muted)) 10%, var(--bg-surface));
}
.dark .tinted {
  background: color-mix(in srgb, var(--folder-dark, var(--text-muted)) 16%, var(--bg-surface));
}
.focused {
  box-shadow: inset 0 0 0 1.5px var(--text-muted);
}
</style>
