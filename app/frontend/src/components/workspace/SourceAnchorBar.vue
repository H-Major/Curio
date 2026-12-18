<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref } from 'vue';
import { LocateFixed, Quote } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import { clamp } from '@/lib/utils';
import type { BranchNodeSummary, BranchOrigin } from '@/types/api';
import ChildBranchesTrigger from './ChildBranchesTrigger.vue';

withDefaults(
  defineProps<{
    source?: BranchOrigin | null;
    title?: string;
    prefixBadge?: string;
    prefixBadgeTone?: 'neutral' | 'accent';
    clickableTitle?: boolean;
    showJumpParent?: boolean;
    showLocateInParent?: boolean;
    accentChildBranchesIcon?: boolean;
    childBranches?: BranchNodeSummary[];
    activeBranchId?: string | null;
  }>(),
  {
    source: null,
    title: '',
    prefixBadge: '',
    prefixBadgeTone: 'neutral',
    clickableTitle: false,
    showJumpParent: true,
    showLocateInParent: false,
    accentChildBranchesIcon: true,
    childBranches: () => [],
    activeBranchId: null,
  },
);

const emit = defineEmits<{
  'jump-parent': [source: BranchOrigin];
  'locate-parent': [source: BranchOrigin];
  'select-child': [branchId: string];
  'focus-title': [];
}>();

const VIEWPORT_PADDING = 8;
const POPOVER_GAP = 6;
const CLOSE_DELAY_MS = 140;

const quoteTriggerRef = ref<HTMLButtonElement | null>(null);
const quotePopoverRef = ref<HTMLElement | null>(null);
const quoteOpen = ref(false);
const quotePositioned = ref(false);
const quoteCoords = ref<{ left: number; top: number }>({ left: 0, top: 0 });
let quoteCloseTimer: ReturnType<typeof setTimeout> | null = null;

function clearQuoteCloseTimer() {
  if (quoteCloseTimer !== null) {
    clearTimeout(quoteCloseTimer);
    quoteCloseTimer = null;
  }
}

function updateQuotePosition() {
  const trigger = quoteTriggerRef.value;
  if (!trigger || typeof window === 'undefined') return;

  const rect = trigger.getBoundingClientRect();
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const pop = quotePopoverRef.value;
  const popWidth = pop?.offsetWidth ?? 320;
  const popHeight = pop?.offsetHeight ?? 96;

  const left = clamp(
    rect.left,
    VIEWPORT_PADDING,
    Math.max(VIEWPORT_PADDING, vw - popWidth - VIEWPORT_PADDING),
  );

  let top = rect.bottom + POPOVER_GAP;
  if (
    top + popHeight > vh - VIEWPORT_PADDING &&
    rect.top - popHeight - POPOVER_GAP >= VIEWPORT_PADDING
  ) {
    top = rect.top - popHeight - POPOVER_GAP;
  } else {
    top = clamp(
      top,
      VIEWPORT_PADDING,
      Math.max(VIEWPORT_PADDING, vh - popHeight - VIEWPORT_PADDING),
    );
  }

  quoteCoords.value = { left: Math.round(left), top: Math.round(top) };
  quotePositioned.value = true;
}

async function openQuotePopover() {
  clearQuoteCloseTimer();
  if (quoteOpen.value) {
    updateQuotePosition();
    return;
  }
  quoteOpen.value = true;
  quotePositioned.value = false;
  await nextTick();
  if (!quoteOpen.value) return;
  updateQuotePosition();
}

function scheduleCloseQuote() {
  clearQuoteCloseTimer();
  quoteCloseTimer = setTimeout(() => {
    quoteOpen.value = false;
    quotePositioned.value = false;
  }, CLOSE_DELAY_MS);
}

function closeQuoteImmediately() {
  clearQuoteCloseTimer();
  quoteOpen.value = false;
  quotePositioned.value = false;
}

function toggleQuotePopover() {
  if (quoteOpen.value) {
    closeQuoteImmediately();
  } else {
    void openQuotePopover();
  }
}

function onViewportChange() {
  if (!quoteOpen.value) return;
  const trigger = quoteTriggerRef.value;
  if (!trigger) return;
  const rect = trigger.getBoundingClientRect();
  if (
    rect.bottom < 0 ||
    rect.top > window.innerHeight ||
    rect.right < 0 ||
    rect.left > window.innerWidth
  ) {
    closeQuoteImmediately();
    return;
  }
  updateQuotePosition();
}

function onDocumentClick(event: MouseEvent) {
  if (!quoteOpen.value) return;
  const target = event.target as Node | null;
  if (!target) return;
  if (quoteTriggerRef.value?.contains(target) || quotePopoverRef.value?.contains(target)) return;
  closeQuoteImmediately();
}

function onKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape' && quoteOpen.value) {
    closeQuoteImmediately();
  }
}

onMounted(() => {
  window.addEventListener('scroll', onViewportChange, true);
  window.addEventListener('resize', onViewportChange);
  document.addEventListener('mousedown', onDocumentClick);
  window.addEventListener('keydown', onKeydown);
});

onBeforeUnmount(() => {
  clearQuoteCloseTimer();
  window.removeEventListener('scroll', onViewportChange, true);
  window.removeEventListener('resize', onViewportChange);
  document.removeEventListener('mousedown', onDocumentClick);
  window.removeEventListener('keydown', onKeydown);
});
</script>

<template>
  <section
    aria-label="来源锚点"
    class="@container shrink-0 border-b border-[var(--border-default)] bg-[var(--bg-surface)]/90 py-1.5"
  >
    <div
      class="grid w-full grid-cols-[1fr_auto] items-center gap-1 px-1.5 @min-[18rem]:grid-cols-[minmax(max-content,1fr)_minmax(0,auto)_minmax(max-content,1fr)] @min-[18rem]:gap-2 @min-[18rem]:px-4"
    >
      <!-- 左侧：返回上一层（1.5 倍长左箭头）、定位原文、悬停引号 -->
      <div class="flex shrink-0 items-center justify-start gap-1">
        <template v-if="source">
          <Button
            v-if="showJumpParent"
            class="h-7 w-9 shrink-0 rounded-[var(--radius-sm)] px-0"
            variant="subtle"
            size="xs"
            data-testid="jump-parent-button"
            title="返回上一层"
            aria-label="返回上一层"
            @click="emit('jump-parent', source)"
          >
            <!-- 指向左侧的 1.5 倍加长箭头图标 -->
            <svg
              width="24"
              height="16"
              viewBox="0 0 24 14"
              fill="none"
              aria-hidden="true"
              class="shrink-0"
            >
              <path
                d="M21 7H3.5M8.5 2.5L3.5 7L8.5 11.5"
                stroke="currentColor"
                stroke-width="1.75"
                stroke-linecap="round"
                stroke-linejoin="round"
              />
            </svg>
          </Button>
          <Button
            v-if="showLocateInParent"
            class="shrink-0 bg-[var(--bg-subtle)] text-[var(--text-secondary)] hover:bg-[var(--border-default)] hover:text-[var(--text-primary)]"
            variant="ghost"
            size="iconSm"
            data-testid="locate-source-in-parent"
            :title="source.anchor.kind === 'answer' ? '在左侧上一层中定位来源回答' : '在左侧上一层中定位并高亮原选文'"
            :aria-label="source.anchor.kind === 'answer' ? '定位来源回答' : '定位原文'"
            @click="emit('locate-parent', source)"
          >
            <LocateFixed :size="16" :stroke-width="1.75" />
          </Button>

          <!-- 非主题色浅色引号图标，鼠标悬停浮出完整来源引文 -->
          <button
            v-if="source.anchor.kind !== 'answer'"
            ref="quoteTriggerRef"
            type="button"
            data-testid="source-quote-trigger"
            aria-label="查看来源引文"
            :aria-expanded="quoteOpen"
            class="inline-flex h-7 w-7 shrink-0 cursor-pointer items-center justify-center rounded-[var(--radius-sm)] bg-[var(--bg-subtle)] text-[var(--text-muted)] transition-colors hover:bg-[var(--border-default)] hover:text-[var(--text-secondary)]"
            @mouseenter="openQuotePopover"
            @mouseleave="scheduleCloseQuote"
            @focus="openQuotePopover"
            @blur="scheduleCloseQuote"
            @click="toggleQuotePopover"
          >
            <Quote :size="16" :stroke-width="1.75" />
          </button>
        </template>
      </div>

      <!-- 中间：当前面板节点名居中展示（双层左侧节点名前标注「上一层」） -->
      <div class="col-span-full row-start-1 flex min-w-0 items-center justify-center gap-1.5 @min-[18rem]:col-auto @min-[18rem]:row-auto">
        <span
          v-if="prefixBadge"
          data-testid="pane-title-badge"
          class="shrink-0 rounded-full px-2 py-0.5 text-[13px] font-medium"
          :class="
            prefixBadgeTone === 'accent'
              ? 'bg-[var(--accent-primary-soft)] text-[var(--accent-primary)]'
              : 'bg-[var(--bg-subtle)] text-[var(--text-secondary)]'
          "
        >
          {{ prefixBadge }}
        </span>
        <button
          v-if="clickableTitle && title"
          type="button"
          data-testid="pane-node-title"
          class="min-w-0 cursor-pointer truncate rounded-[var(--radius-sm)] px-1.5 py-0.5 text-sm font-medium text-[var(--text-primary)] transition-colors hover:bg-[var(--bg-subtle)]"
          :title="`${title}（点击进入此层）`"
          @click="emit('focus-title')"
        >
          {{ title }}
        </button>
        <span
          v-else-if="title"
          data-testid="pane-node-title"
          class="min-w-0 truncate text-sm font-medium text-[var(--text-primary)]"
          :title="title"
        >
          {{ title }}
        </span>
      </div>

      <!-- 右侧：当前节点子分支悬停控件 -->
      <div class="flex shrink-0 items-center justify-end">
        <slot name="actions">
          <ChildBranchesTrigger
            :children="childBranches"
            :active-branch-id="activeBranchId"
            :accent-icon="accentChildBranchesIcon"
            @select="emit('select-child', $event)"
          />
        </slot>
      </div>
    </div>
  </section>

  <Teleport to="body">
    <div
      v-if="source && source.anchor.kind !== 'answer' && quoteOpen"
      ref="quotePopoverRef"
      role="tooltip"
      aria-label="来源引文"
      data-testid="source-quote-popover"
      :style="{
        left: `${quoteCoords.left}px`,
        top: `${quoteCoords.top}px`,
        visibility: quotePositioned ? 'visible' : 'hidden',
      }"
      class="fixed z-[60] w-80 max-w-[min(360px,calc(100vw-16px))] rounded-[var(--radius-md)] border border-[var(--border-default)] bg-[var(--bg-surface)] p-2.5 shadow-[var(--shadow-popover)]"
      @mouseenter="clearQuoteCloseTimer"
      @mouseleave="scheduleCloseQuote"
    >
      <div class="mb-1.5 text-[13px] font-medium text-[var(--text-muted)]">来源引文</div>
      <blockquote
        data-testid="source-quote-content"
        class="max-h-60 overflow-y-auto rounded-[var(--radius-sm)] border-l-2 border-[var(--border-default)] bg-[var(--bg-subtle)] px-2.5 py-2 text-sm leading-relaxed whitespace-pre-wrap break-words text-[var(--text-secondary)]"
      >
        {{ source.anchor.exact_text }}
      </blockquote>
    </div>
  </Teleport>
</template>
