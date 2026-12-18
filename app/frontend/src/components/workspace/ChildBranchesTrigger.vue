<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue';
import { ArrowUpRight, GitBranch } from 'lucide-vue-next';
import { clamp } from '@/lib/utils';
import type { BranchNodeSummary } from '@/types/api';

const props = withDefaults(
  defineProps<{
    children: BranchNodeSummary[];
    activeBranchId?: string | null;
    accentIcon?: boolean;
  }>(),
  {
    activeBranchId: null,
    accentIcon: true,
  },
);

const emit = defineEmits<{
  select: [branchId: string];
}>();

const VIEWPORT_PADDING = 8;
const POPOVER_GAP = 6;
const CLOSE_DELAY_MS = 140;

const triggerRef = ref<HTMLButtonElement | null>(null);
const popoverRef = ref<HTMLElement | null>(null);
const open = ref(false);
const positioned = ref(false);
const coords = ref<{ left: number; top: number }>({ left: 0, top: 0 });
let closeTimer: ReturnType<typeof setTimeout> | null = null;

const hasChildren = computed(() => props.children.length > 0);

const triggerLabel = computed(() =>
  hasChildren.value ? `查看当前节点的 ${props.children.length} 个子分支` : '当前节点暂无子分支',
);

function getStatusIndicator(node: BranchNodeSummary): 'approval' | 'running' | 'danger' | null {
  if (node.active_run) {
    return node.active_run.has_pending_approval ? 'approval' : 'running';
  }
  if (node.last_visible_status === 'failed' || node.last_visible_status === 'interrupted') {
    return 'danger';
  }
  return null;
}

function clearCloseTimer() {
  if (closeTimer !== null) {
    clearTimeout(closeTimer);
    closeTimer = null;
  }
}

function updatePosition() {
  const trigger = triggerRef.value;
  if (!trigger || typeof window === 'undefined') return;

  const rect = trigger.getBoundingClientRect();
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const pop = popoverRef.value;
  const popWidth = pop?.offsetWidth ?? 224;
  const popHeight = pop?.offsetHeight ?? 120;

  let left = rect.right - popWidth;
  left = clamp(left, VIEWPORT_PADDING, Math.max(VIEWPORT_PADDING, vw - popWidth - VIEWPORT_PADDING));

  let top = rect.bottom + POPOVER_GAP;
  if (top + popHeight > vh - VIEWPORT_PADDING && rect.top - popHeight - POPOVER_GAP >= VIEWPORT_PADDING) {
    top = rect.top - popHeight - POPOVER_GAP;
  } else {
    top = clamp(top, VIEWPORT_PADDING, Math.max(VIEWPORT_PADDING, vh - popHeight - VIEWPORT_PADDING));
  }

  coords.value = { left: Math.round(left), top: Math.round(top) };
  positioned.value = true;
}

async function openPopover() {
  clearCloseTimer();
  if (open.value) {
    updatePosition();
    return;
  }
  open.value = true;
  positioned.value = false;
  await nextTick();
  if (!open.value) return;
  updatePosition();
}

function scheduleClose() {
  clearCloseTimer();
  closeTimer = setTimeout(() => {
    open.value = false;
    positioned.value = false;
  }, CLOSE_DELAY_MS);
}

function closeImmediately() {
  clearCloseTimer();
  open.value = false;
  positioned.value = false;
}

function togglePopover() {
  if (open.value) {
    closeImmediately();
  } else {
    void openPopover();
  }
}

function handleSelect(branchId: string) {
  closeImmediately();
  emit('select', branchId);
}

function onViewportChange() {
  if (!open.value) return;
  const trigger = triggerRef.value;
  if (!trigger) return;
  const rect = trigger.getBoundingClientRect();
  if (
    rect.bottom < 0 ||
    rect.top > window.innerHeight ||
    rect.right < 0 ||
    rect.left > window.innerWidth
  ) {
    closeImmediately();
    return;
  }
  updatePosition();
}

function onDocumentClick(event: MouseEvent) {
  if (!open.value) return;
  const target = event.target as Node | null;
  if (!target) return;
  if (triggerRef.value?.contains(target) || popoverRef.value?.contains(target)) return;
  closeImmediately();
}

function onKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape' && open.value) {
    closeImmediately();
  }
}

onMounted(() => {
  window.addEventListener('scroll', onViewportChange, true);
  window.addEventListener('resize', onViewportChange);
  document.addEventListener('mousedown', onDocumentClick);
  window.addEventListener('keydown', onKeydown);
});

onBeforeUnmount(() => {
  clearCloseTimer();
  window.removeEventListener('scroll', onViewportChange, true);
  window.removeEventListener('resize', onViewportChange);
  document.removeEventListener('mousedown', onDocumentClick);
  window.removeEventListener('keydown', onKeydown);
});
</script>

<template>
  <button
    ref="triggerRef"
    type="button"
    data-testid="child-branches-trigger"
    :aria-label="triggerLabel"
    :aria-expanded="open"
    aria-haspopup="menu"
    :title="triggerLabel"
    class="inline-flex h-7 min-w-7 shrink-0 cursor-pointer items-center justify-center gap-1 rounded-[var(--radius-sm)] px-1.5 text-sm font-medium transition-colors"
    :class="
      accentIcon
        ? open
          ? 'bg-[var(--anchor-tint-hover)] text-[var(--accent-primary)]'
          : 'bg-[var(--accent-primary-soft)] text-[var(--accent-primary)] hover:bg-[var(--anchor-tint-hover)]'
        : open
          ? 'bg-[var(--border-default)] text-[var(--text-primary)]'
          : 'bg-[var(--bg-subtle)] text-[var(--text-secondary)] hover:bg-[var(--border-default)] hover:text-[var(--text-primary)]'
    "
    @mouseenter="openPopover"
    @mouseleave="scheduleClose"
    @focus="openPopover"
    @blur="scheduleClose"
    @click="togglePopover"
  >
    <!-- 简洁左向右分叉图标（继承按钮配色：右侧/单层为主题色，双层左侧为中性色） -->
    <svg
      width="16"
      height="16"
      viewBox="0 0 16 16"
      fill="none"
      aria-hidden="true"
      class="shrink-0"
    >
      <path
        d="M2.5 8H7.5M7.5 8C9.6 8 9.6 4.5 11.8 4.5M7.5 8C9.6 8 9.6 11.5 11.8 11.5"
        stroke="currentColor"
        stroke-width="1.6"
        stroke-linecap="round"
        stroke-linejoin="round"
      />
      <circle cx="2.5" cy="8" r="1.2" fill="currentColor" />
      <circle cx="12.5" cy="4.5" r="1.5" fill="currentColor" />
      <circle cx="12.5" cy="11.5" r="1.5" fill="currentColor" />
    </svg>
    <span
      v-if="hasChildren"
      data-testid="child-branches-count"
      class="text-[13px] leading-none tabular-nums"
    >
      {{ children.length }}
    </span>
  </button>

  <Teleport to="body">
    <div
      v-if="open"
      ref="popoverRef"
      role="menu"
      aria-label="当前节点的子分支列表"
      data-testid="child-branches-popover"
      :style="{
        left: `${coords.left}px`,
        top: `${coords.top}px`,
        visibility: positioned ? 'visible' : 'hidden',
      }"
      class="fixed z-[60] w-60 rounded-[var(--radius-md)] border border-[var(--border-default)] bg-[var(--bg-surface)] p-1.5 shadow-[var(--shadow-popover)]"
      @mouseenter="clearCloseTimer"
      @mouseleave="scheduleClose"
    >
      <div
        class="flex items-center justify-between px-2 py-1 text-[13px] font-medium text-[var(--text-muted)]"
      >
        <span>{{ hasChildren ? `子分支（${children.length}）` : '子分支' }}</span>
      </div>

      <div
        v-if="!hasChildren"
        data-testid="child-branches-empty"
        class="px-2 py-2 text-sm text-[var(--text-muted)]"
      >
        当前节点暂无子分支
      </div>

      <div v-else class="flex max-h-64 flex-col gap-0.5 overflow-y-auto">
        <button
          v-for="child in children"
          :key="child.id"
          type="button"
          role="menuitem"
          :data-testid="`child-branch-item-${child.id}`"
          class="group flex w-full cursor-pointer items-center justify-between gap-2 rounded-[var(--radius-sm)] px-2 py-1.5 text-left text-sm transition-colors"
          :class="
            child.id === activeBranchId
              ? 'bg-[var(--accent-primary-soft)] font-medium text-[var(--accent-primary)]'
              : 'text-[var(--text-primary)] hover:bg-[var(--bg-subtle)]'
          "
          :title="child.title"
          @click="handleSelect(child.id)"
        >
          <span class="flex min-w-0 flex-1 items-center gap-1.5">
            <GitBranch
              :size="15"
              :stroke-width="1.75"
              class="shrink-0"
              :class="
                child.id === activeBranchId
                  ? 'text-[var(--accent-primary)]'
                  : 'text-[var(--text-muted)] group-hover:text-[var(--accent-primary)]'
              "
            />
            <span class="truncate">{{ child.title }}</span>
            <span
              v-if="getStatusIndicator(child)"
              class="inline-block h-1.5 w-1.5 shrink-0 rounded-full"
              :class="{
                'bg-[var(--accent-primary)] curio-status-pulse':
                  getStatusIndicator(child) === 'running',
                'bg-[var(--status-warning)]': getStatusIndicator(child) === 'approval',
                'bg-[var(--status-danger)]': getStatusIndicator(child) === 'danger',
              }"
            />
          </span>
          <ArrowUpRight
            :size="15"
            :stroke-width="1.75"
            class="shrink-0 text-[var(--text-muted)] transition-colors group-hover:text-[var(--text-primary)]"
          />
        </button>
      </div>
    </div>
  </Teleport>
</template>
