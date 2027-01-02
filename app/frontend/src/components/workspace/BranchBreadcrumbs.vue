<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';
import { computed, inject, nextTick, onBeforeUnmount, ref, shallowRef, watch } from 'vue';
import { ChevronRight, GitBranch, MoreHorizontal } from 'lucide-vue-next';
import { sidebarPreviewKey } from '@/composables/useSidebarPreview';
import type { BranchNodeSummary } from '@/types/api';

const tr = useDisplayText();

const props = defineProps<{
  path: BranchNodeSummary[];
  childrenMap: Record<string, BranchNodeSummary[]>;
  composingChild?: boolean;
  isMobile: boolean;
}>();
const emit = defineEmits<{ select: [branchId: string] }>();

const currentId = computed(() => (props.composingChild ? null : props.path.at(-1)?.id));
const sidebarPreview = inject(sidebarPreviewKey, null);
// 两侧栏调宽时，即使是桌面视口，路径也可能只够放下当前标题和祖先菜单。
const nav = ref<HTMLElement>();
const pathWidth = ref(Infinity);
watch([nav, () => props.isMobile], ([el, mobile], _, cleanup) => {
  pathWidth.value = Infinity;
  if (!el || mobile || typeof ResizeObserver === 'undefined') return;
  const observer = new ResizeObserver(([entry]) => {
    pathWidth.value = entry.contentRect.width;
  });
  observer.observe(el);
  cleanup(() => observer.disconnect());
});
const compact = computed(() => {
  const titles = Math.min(4, props.path.length) + (props.composingChild ? 1 : 0);
  return !props.isMobile && titles > 1 && pathWidth.value < titles * 64;
});
const folded = computed(() => {
  if (props.isMobile) return [];
  if (compact.value) return props.composingChild ? props.path : props.path.slice(0, -1);
  return props.path.length > 4 ? props.path.slice(1, -2) : [];
});
const visible = computed(() => {
  if (props.isMobile) {
    if (props.composingChild) return [];
    const current = props.path.at(-1);
    return current ? [current] : [];
  }
  if (compact.value) return props.composingChild ? [null] : [null, ...props.path.slice(-1)];
  return folded.value.length
    ? [props.path[0], null, ...props.path.slice(folded.value.length + 1)]
    : props.path;
});

// 各节点和省略号共用一个菜单。切换悬停目标不会同时留下两个浮层。
const menu = shallowRef<{ trigger: HTMLElement; parentId: string | null } | null>(null);
const panel = ref<HTMLElement>();
const parent = computed(() => props.path.find((node) => node.id === menu.value?.parentId));
const items = computed(() =>
  parent.value ? (props.childrenMap[parent.value.id] ?? []) : folded.value,
);
let closeTimer: ReturnType<typeof setTimeout> | undefined;
let hoveredTab: EventTarget | null = null;

// 浮层移开时，下方的按钮也会收到 mouseenter。只在鼠标实际移入时打开一次。
function hoverTab(event: MouseEvent, id: string) {
  if (event.buttons || hoveredTab === event.currentTarget) return;
  hoveredTab = event.currentTarget;
  void open(event, id);
}

function leaveTab() {
  hoveredTab = null;
  scheduleClose();
}

function keepOpen() {
  clearTimeout(closeTimer);
}

function close() {
  keepOpen();
  menu.value = null;
}

function scheduleClose() {
  if (!parent.value) return;
  // 触屏点按后可能合成 mouseleave，保留菜单直到选择分支或点到外部。
  if (props.isMobile && window.matchMedia?.('(hover: none)').matches) return;
  keepOpen();
  closeTimer = setTimeout(close, 150);
}

function select(id: string) {
  close();
  emit('select', id);
}

async function open(event: Event, parentId: string | null, focusFirst = false) {
  keepOpen();
  const trigger = event.currentTarget as HTMLElement;
  menu.value = { trigger, parentId };
  await nextTick();
  const el = panel.value;
  if (!el || menu.value?.trigger !== trigger) return;
  const navLeft = trigger.getBoundingClientRect().left - trigger.offsetLeft;
  const maxLeft = window.innerWidth - navLeft - el.offsetWidth - 8;
  el.style.left = Math.max(0, Math.min(trigger.offsetLeft, maxLeft)) + 'px';
  if (focusFirst) el.querySelector('button')?.focus();
}

function activate(event: MouseEvent, node: BranchNodeSummary | null) {
  if (node && node.id !== currentId.value) {
    select(node.id);
  } else if (!node && menu.value?.parentId === null) {
    close();
  } else {
    void open(event, node?.id ?? null, event.detail === 0);
  }
}

function moveFocus(event: KeyboardEvent, step: number) {
  const buttons = Array.from((event.currentTarget as HTMLElement).querySelectorAll('button'));
  if (!buttons.length) return;
  const i = buttons.indexOf(event.target as HTMLButtonElement);
  buttons.at((i + step) % buttons.length)?.focus();
}

function onOutside(event: Event) {
  const target = event.target as Node;
  if (!menu.value?.trigger.contains(target) && !panel.value?.contains(target)) close();
}

function onEscape(event: KeyboardEvent) {
  if (event.key !== 'Escape') return;
  if (panel.value?.contains(document.activeElement)) menu.value?.trigger.focus();
  close();
}

watch([currentId, () => props.path.at(-1)?.id, () => props.isMobile, compact], close);
if (sidebarPreview) {
  watch(sidebarPreview.visible, (visible) => {
    if (visible) close();
  });
}
watch(
  () => !!menu.value,
  (open, _, onCleanup) => {
    if (!open) return;
    document.addEventListener('pointerdown', onOutside, true);
    document.addEventListener('focusin', onOutside, true);
    window.addEventListener('keydown', onEscape);
    window.addEventListener('resize', close);
    onCleanup(() => {
      document.removeEventListener('pointerdown', onOutside, true);
      document.removeEventListener('focusin', onOutside, true);
      window.removeEventListener('keydown', onEscape);
      window.removeEventListener('resize', close);
    });
  },
);
onBeforeUnmount(keepOpen);
</script>

<template>
  <nav
    ref="nav"
    :aria-label="isMobile ? tr('当前会话') : tr('对话路径')"
    class="relative flex min-w-0 flex-1 items-center text-sm sm:gap-1 max-sm:[&>svg]:size-3"
  >
    <span v-if="!path.length" class="truncate text-[var(--text-muted)]">{{ tr('未选择对话') }}</span>
    <template v-for="(node, index) in visible" :key="node?.id ?? 'ellipsis'">
      <ChevronRight
        v-if="index && !compact"
        :size="16"
        :stroke-width="1.75"
        class="shrink-0 text-[var(--text-muted)]"
      />
      <button
        type="button"
        :data-testid="node ? 'breadcrumb-' + node.id : 'breadcrumb-ellipsis'"
        :title="node?.title"
        :aria-label="node ? undefined : tr('查看被折叠的上级对话')"
        :aria-current="node && node.id === currentId ? 'page' : undefined"
        :aria-expanded="menu?.parentId === (node?.id ?? null)"
        aria-haspopup="menu"
        aria-keyshortcuts="ArrowDown"
        class="cursor-pointer rounded-[var(--workspace-control-radius)] py-2 transition-colors hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)] aria-expanded:bg-[var(--bg-subtle)] aria-expanded:text-[var(--text-primary)]"
        :class="[
          node ? 'min-w-0 truncate' : 'shrink-0',
          compact ? (!node && 'px-1') : 'sm:px-1.5',
          node && node.id === currentId
            ? [
                'font-medium text-[var(--text-primary)] sm:text-base',
                isMobile ? 'max-w-full' : 'max-w-[240px]',
              ]
            : 'max-w-[160px] text-[var(--text-secondary)]',
        ]"
        @mousemove="node && hoverTab($event, node.id)"
        @mouseleave="leaveTab"
        @keydown.down.prevent="open($event, node?.id ?? null, true)"
        @click="activate($event, node)"
      >
        <template v-if="node">{{ node.title }}</template>
        <MoreHorizontal v-else :size="17" :stroke-width="1.75" />
      </button>
    </template>
    <template v-if="composingChild">
      <ChevronRight v-if="visible.length && !compact" :size="16" class="shrink-0 text-[var(--text-muted)]" />
      <span
        aria-current="page"
        :class="
          isMobile
            ? 'min-w-0 truncate font-medium text-[var(--text-primary)] sm:px-1.5 sm:text-base'
            : 'min-w-0 truncate font-semibold'
        "
        >{{ tr('新建分支') }}</span
      >
    </template>

    <Transition name="curio-popover">
      <div
        v-if="menu"
        ref="panel"
        role="menu"
        :aria-label="parent ? parent.title + tr(' 的下级分支') : tr('上级对话')"
        :data-testid="parent ? 'child-branches-popover' : 'ancestor-popover'"
        class="absolute top-full z-30 mt-1.5 flex max-h-[min(20rem,calc(100dvh-var(--workspace-overlay-top)))] w-60 max-w-[calc(100vw-56px)] flex-col rounded-[var(--radius-md)] border border-[var(--border-default)] bg-[var(--bg-surface)] p-1.5 shadow-[var(--shadow-popover)] before:absolute before:inset-x-0 before:bottom-full before:h-1.5"
        @mouseenter="keepOpen"
        @mouseleave="scheduleClose"
        @focusin="keepOpen"
        @keydown.down.prevent="moveFocus($event, 1)"
        @keydown.up.prevent="moveFocus($event, -1)"
      >
        <div class="flex shrink-0 items-center gap-2 px-2 py-1 text-[13px] text-[var(--text-secondary)]">
          <span class="min-w-0 flex-1 truncate" :title="parent?.title">
            {{ parent?.title ?? tr('上级对话') }}
          </span>
          <span v-if="parent" class="shrink-0">{{ tr('下级分支') }} · {{ items.length }}</span>
        </div>
        <div
          v-if="!items.length"
          data-testid="child-branches-empty"
          class="px-2 py-2 text-[var(--text-secondary)]"
        >
          {{ tr('暂无下级分支') }}
        </div>
        <div v-else :key="menu.parentId ?? 'ancestors'" class="min-h-0 overflow-y-auto overscroll-contain">
          <button
            v-for="node in items"
            :key="node.id"
            type="button"
            role="menuitem"
            :data-testid="parent ? 'child-branch-item-' + node.id : 'ancestor-item-' + node.id"
            :title="node.title"
            :aria-current="node.id === currentId ? 'page' : undefined"
            class="flex w-full cursor-pointer items-center gap-2 rounded-[var(--radius-sm)] px-2 py-1.5 text-left text-[var(--text-primary)] transition-colors hover:bg-[var(--bg-subtle)] focus-visible:bg-[var(--bg-subtle)] focus-visible:-outline-offset-2"
            :class="node.id === currentId && 'bg-[var(--bg-subtle)] font-semibold'"
            @click="select(node.id)"
          >
            <GitBranch v-if="parent" :size="15" :stroke-width="1.75" class="shrink-0 opacity-65" />
            <span v-else class="shrink-0 text-[13px] text-[var(--text-muted)]"
              >{{ tr('第') }} {{ node.depth + 1 }} {{ tr('层') }}</span
            >
            <span class="min-w-0 flex-1 truncate">{{ node.title }}</span>
            <span
              v-if="
                node.active_run ||
                node.last_visible_status === 'failed' ||
                node.last_visible_status === 'interrupted'
              "
              class="h-1.5 w-1.5 shrink-0 rounded-full"
              :class="
                !node.active_run
                  ? 'bg-[var(--status-danger)]'
                  : node.active_run.has_pending_approval
                    ? 'bg-[var(--status-warning)]'
                    : 'curio-status-pulse bg-[var(--text-secondary)]'
              "
            />
          </button>
        </div>
      </div>
    </Transition>
  </nav>
</template>
