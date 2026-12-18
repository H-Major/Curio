<script setup lang="ts">
import { computed } from 'vue';
import { Columns2, LocateFixed, Menu, PanelLeftOpen, Square } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import BranchBreadcrumbs from './BranchBreadcrumbs.vue';
import type { WorkspaceViewMode } from '@/stores/settings';
import type { AnchorInput, BranchNodeSummary } from '@/types/api';

const props = withDefaults(
  defineProps<{
    ancestorPath: BranchNodeSummary[];
    isMobile: boolean;
    isSidebarCollapsed: boolean;
    viewMode?: WorkspaceViewMode;
    parentAnchor?: AnchorInput;
    childrenMap: Record<string, BranchNodeSummary[]>;
    canOpenPanorama?: boolean;
    composingChild?: boolean;
  }>(),
  {
    viewMode: 'single',
    parentAnchor: undefined,
  },
);

const emit = defineEmits<{
  'open-sidebar': [];
  'open-panorama': [];
  'jump-parent': [];
  'locate-parent': [];
  'select-branch': [branchId: string];
  'update:viewMode': [mode: WorkspaceViewMode];
}>();

const effectiveViewMode = computed<WorkspaceViewMode>(() =>
  props.isMobile ? 'single' : props.viewMode,
);

const viewModeToggleLabel = computed(() => {
  if (props.isMobile) return '窄屏下自动使用单层视图';
  if (effectiveViewMode.value === 'dual') {
    return '当前：双层视图，点击切换为单层视图';
  }
  return props.parentAnchor
    ? '当前：单层视图，点击切换为双层视图（左侧查看上一层）'
    : '当前：单层视图，点击切换为双层视图（进入子分支后左侧显示上一层）';
});

function toggleViewMode() {
  if (props.isMobile) return;
  emit('update:viewMode', effectiveViewMode.value === 'dual' ? 'single' : 'dual');
}
</script>

<template>
  <header
    class="relative flex h-12 shrink-0 items-center gap-1 bg-[var(--bg-sidebar)]/70 px-1.5 sm:gap-2 sm:px-4
      after:pointer-events-none after:absolute after:inset-x-0 after:top-full after:z-10 after:h-4 after:bg-linear-to-b after:from-[var(--bg-sidebar)]/70 after:via-[var(--bg-sidebar)]/25 after:to-transparent"
  >
    <Button
      v-if="isMobile || isSidebarCollapsed"
      variant="ghost"
      size="icon"
      :title="isMobile ? '打开导航菜单' : '展开侧栏'"
      :aria-label="isMobile ? '打开导航菜单' : '展开侧栏'"
      @click="emit('open-sidebar')"
    >
      <Menu v-if="isMobile" :size="20" :stroke-width="1.75" />
      <PanelLeftOpen v-else :size="20" :stroke-width="1.75" />
    </Button>

    <BranchBreadcrumbs
      :path="ancestorPath"
      :children-map="childrenMap"
      :composing-child="composingChild"
      :is-mobile="isMobile"
      @select="emit('select-branch', $event)"
    />

    <Button
      v-if="effectiveViewMode === 'dual' && parentAnchor"
      variant="ghost"
      size="iconSm"
      data-testid="locate-source-in-parent"
      :title="
        parentAnchor.kind === 'answer'
          ? '在左侧上一层中定位来源回答'
          : '在左侧上一层中定位并高亮原选文'
      "
      :aria-label="parentAnchor.kind === 'answer' ? '定位来源回答' : '定位原文'"
      @click="emit('locate-parent')"
    >
      <LocateFixed :size="16" :stroke-width="1.75" />
    </Button>

    <Button
      v-if="parentAnchor"
      class="w-9 shrink-0 px-0"
      variant="subtle"
      size="xs"
      data-testid="jump-parent-button"
      title="返回上一层"
      aria-label="返回上一层"
      @click="emit('jump-parent')"
    >
      <svg width="24" height="16" viewBox="0 0 24 14" fill="none" aria-hidden="true">
        <path
          d="M21 7H3.5M8.5 2.5L3.5 7L8.5 11.5"
          stroke="currentColor"
          stroke-width="1.75"
          stroke-linecap="round"
          stroke-linejoin="round"
        />
      </svg>
    </Button>

    <!-- 页面右上角：单层 / 双层视图切换（纯图标，点击控件任意位置即切换） -->
    <button
      type="button"
      data-testid="view-mode-toggle"
      :data-view-mode="effectiveViewMode"
      :aria-pressed="effectiveViewMode === 'dual'"
      :disabled="isMobile"
      :title="viewModeToggleLabel"
      :aria-label="viewModeToggleLabel"
      class="inline-flex shrink-0 cursor-pointer items-center gap-0.5 rounded-[var(--radius-md)] border border-[var(--border-default)] bg-[var(--bg-canvas)] p-0.5 transition-colors hover:border-[var(--border-strong)] disabled:cursor-not-allowed disabled:opacity-45"
      @click="toggleViewMode"
    >
      <span
        data-testid="view-mode-single"
        aria-hidden="true"
        class="inline-flex h-6 w-6 items-center justify-center rounded-[calc(var(--radius-md)-2px)] transition-colors"
        :class="
          effectiveViewMode === 'single'
            ? 'bg-[var(--accent-primary-soft)] text-[var(--accent-primary)]'
            : 'text-[var(--text-secondary)]'
        "
      >
        <Square :size="16" :stroke-width="1.75" />
      </span>
      <span
        data-testid="view-mode-dual"
        aria-hidden="true"
        class="inline-flex h-6 w-6 items-center justify-center rounded-[calc(var(--radius-md)-2px)] transition-colors"
        :class="
          effectiveViewMode === 'dual'
            ? 'bg-[var(--accent-primary-soft)] text-[var(--accent-primary)]'
            : 'text-[var(--text-secondary)]'
        "
      >
        <Columns2 :size="16" :stroke-width="1.75" />
      </span>
    </button>

    <button
      type="button"
      data-testid="open-panorama-button"
      :disabled="!canOpenPanorama"
      :title="canOpenPanorama ? '打开当前对话树全景图' : '正在加载当前会话'"
      aria-label="全景图"
      class="inline-flex h-7 w-[42px] shrink-0 cursor-pointer items-center justify-center rounded-[var(--radius-sm)] bg-[var(--bg-subtle)] text-[var(--accent-primary)]/70 transition-colors hover:bg-[var(--border-default)] hover:text-[var(--accent-primary)] disabled:cursor-not-allowed disabled:opacity-45"
      @click="emit('open-panorama')"
    >
      <svg
        width="24"
        height="16"
        viewBox="0 0 24 16"
        fill="none"
        aria-hidden="true"
        class="shrink-0"
      >
        <path
          d="M3.5 8H7.5M7.5 8C9.2 8 9.2 4.5 11.2 4.5M7.5 8C9.2 8 9.2 11.5 11.2 11.5M12.5 4.5H15.2M15.2 4.5C16.7 4.5 16.7 2.8 18.8 2.8M15.2 4.5C16.7 4.5 16.7 6.5 18.8 6.5M12.5 11.5H15.2M15.2 11.5C16.7 11.5 16.7 9.8 18.8 9.8M15.2 11.5C16.7 11.5 16.7 13.5 18.8 13.5"
          stroke="currentColor"
          stroke-width="1.35"
          stroke-linecap="round"
          stroke-linejoin="round"
        />
        <circle cx="3.2" cy="8" r="1.5" fill="currentColor" />
        <circle cx="11.8" cy="4.5" r="1.35" fill="currentColor" />
        <circle cx="11.8" cy="11.5" r="1.35" fill="currentColor" />
        <circle cx="19.6" cy="2.8" r="1.15" fill="currentColor" />
        <circle cx="19.6" cy="6.5" r="1.15" fill="currentColor" />
        <circle cx="19.6" cy="9.8" r="1.15" fill="currentColor" />
        <circle cx="19.6" cy="13.5" r="1.15" fill="currentColor" />
      </svg>
    </button>
  </header>
</template>
