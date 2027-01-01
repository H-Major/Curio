<script setup lang="ts">
import { computed, inject, nextTick, onBeforeUnmount, ref, watch } from 'vue';
import { PopoverAnchor, PopoverContent, PopoverPortal, PopoverRoot } from 'reka-ui';
import {
  Check,
  ChevronDown,
  Layers,
  Monitor,
  Search,
  X,
  Unlink,
} from 'lucide-vue-next';
import ModelIcon from '@/components/ui/ModelIcon.vue';
import { useSidebarLayout } from '@/composables/useSidebarLayout';
import { useBranchStore } from '@/stores/branch';
import { useProjectStore } from '@/stores/project';
import { useControls, useLayer } from '@/remote/controller';
import { folderColor } from '@/lib/accentTheme';
import { formatRelativeTime } from '@/lib/utils';
import { pushToast } from '@/lib/toast';
import type { SessionCandidate as Candidate } from '@/types/api';

const props = defineProps<{ branch: string; title: string; disabled: boolean }>();
const selected = defineModel<Candidate[]>({ required: true });
const emit = defineEmits<{ focusComposer: [] }>();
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
  open.value = true;
  expanded.value = false;
  device.value = query.value = error.value = '';
  options.value = [];
  pending.value = true;
  const seq = ++sequence;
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
function navigate(e: KeyboardEvent) {
  if (e.isComposing || e.keyCode === 229 || !['Enter', 'ArrowUp', 'ArrowDown'].includes(e.key))
    return;
  e.preventDefault();
  const n = results.value.length;
  if (!n) return;
  if (e.key === 'Enter') return choose(results.value[cursor.value]);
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
    sequence++;
    mode.value = 'pick';
    updateFocus('close');
  }
});
onBeforeUnmount(() => sequence++);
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
          <span class="truncate">{{ manage ? `已引用的会话 · ${title}` : '跨会话交流' }}</span>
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
        <div class="relative mb-2">
          <div class="hidden gap-1 overflow-x-auto min-[960px]:flex">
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
              <component :is="d.id ? Monitor : Layers" :size="15" />{{ d.name }}
            </button>
          </div>
          <button
            type="button"
            class="tab min-[960px]:!hidden"
            :aria-expanded="expanded"
            @click="expanded = !expanded"
          >
            <component :is="device ? Monitor : Layers" :size="15" />{{
              devices.find((d) => d.id === device)?.name
            }}<ChevronDown :size="14" />
          </button>
          <div
            v-if="expanded"
            class="absolute top-full z-10 mt-1 max-h-48 w-full overflow-auto rounded-xl border border-[var(--border-default)] bg-[var(--bg-surface)] p-1 shadow-[var(--shadow-popover)] min-[960px]:hidden"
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
              <component :is="d.id ? Monitor : Layers" :size="16" />{{ d.name
              }}<Check
                v-if="device === d.id"
                class="ml-auto text-[var(--accent-primary)]"
                :size="16"
              />
            </button>
          </div>
        </div>
        <label
          class="mb-2 flex shrink-0 items-center gap-2 rounded-xl bg-[var(--bg-subtle)] px-3 py-2 text-[var(--text-muted)]"
        >
          <Search :size="16" /><input
            ref="search"
            v-model="query"
            aria-label="搜索会话或项目"
            placeholder="搜索会话或项目"
            class="min-w-0 flex-1 bg-transparent text-base text-[var(--text-primary)] outline-none min-[960px]:text-sm"
            @keydown="navigate"
            @focus="expanded = false"
          />
        </label>
        <div v-if="!results.length" class="p-5 text-center text-[var(--text-muted)]">
          {{
            error ||
            (pending
              ? '正在读取会话…'
              : query
                ? '没有匹配的会话'
                : manage
                  ? '还没有引用会话'
                  : '暂无其他会话')
          }}
          <button v-if="error" class="text-[var(--accent-primary)]" @click="show(mode)">
            重试
          </button>
        </div>
        <div ref="list" class="space-y-1 overflow-y-auto overscroll-contain">
          <div
            v-for="(r, i) in results"
            :key="r.address"
            class="tinted flex items-center rounded-[var(--radius-md)]"
            :class="{ focused: cursor === i }"
            :style="color(r)"
            @pointermove="cursor = i"
          >
            <button
              type="button"
              class="flex h-11 min-w-0 flex-1 cursor-pointer items-center gap-2 px-2 text-left min-[960px]:h-10"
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
  <div v-if="selected.length" class="flex max-h-28 flex-wrap gap-1.5 overflow-auto px-2 pt-1 pb-2">
    <span
      v-for="r in selected"
      :key="r.address"
      class="tinted inline-flex max-w-full items-center gap-1.5 rounded-full pl-2.5 text-xs text-[var(--text-primary)]"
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
        class="grid size-[26px] shrink-0 place-items-center rounded-full hover:bg-[var(--bg-subtle)]"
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
