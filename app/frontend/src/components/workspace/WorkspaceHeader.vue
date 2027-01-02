<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';

import RightSidebarToggle from '@/components/workspace/RightSidebarToggle.vue';
import { computed } from 'vue';
import { useSidebarLayout } from '@/composables/useSidebarLayout';
import { useRightSidebar } from '@/composables/useRightSidebar';
import { Columns2, Maximize, Minimize, Square } from 'lucide-vue-next';
import SidebarTrigger from '@/components/layout/SidebarTrigger.vue';
import Button from '@/components/ui/Button.vue';
import WorkspaceModeToggle from './WorkspaceModeToggle.vue';
import SidebarModeToggle from './SidebarModeToggle.vue';
import MobileNewChatButton from './MobileNewChatButton.vue';
import PanoramaIcon from './PanoramaIcon.vue';
import BranchBreadcrumbs from './BranchBreadcrumbs.vue';
import type { WorkspaceViewMode } from '@/stores/settings';
import type { AnchorInput, BranchNodeSummary } from '@/types/api';

const tr = useDisplayText();

const props = withDefaults(
  defineProps<{
    title?: string;
    ancestorPath?: BranchNodeSummary[];
    isMobile: boolean;
    isSidebarCollapsed: boolean;
    viewMode?: WorkspaceViewMode;
    dualUnavailable?: boolean;
    parentAnchor?: AnchorInput;
    hasParent?: boolean;
    childrenMap?: Record<string, BranchNodeSummary[]>;
    canOpenPanorama?: boolean;
    composingChild?: boolean;
  }>(),
  {
    ancestorPath: () => [],
    childrenMap: () => ({}),
    viewMode: 'single',
    parentAnchor: undefined,
  },
);

const emit = defineEmits<{
  'open-sidebar': [];
  'open-panorama': [];
  'jump-parent': [];
  'select-branch': [branchId: string];
  'update:viewMode': [mode: WorkspaceViewMode];
}>();

const sidebar = useRightSidebar();
const { overlayRight } = useSidebarLayout();
const fullWidth = computed(() => !overlayRight.value && sidebar?.coversConversation.value);
const expandLabel = computed(() =>
  fullWidth.value ? '还原右侧栏并展开对话' : '展开右侧栏并收起对话',
);

const showPanorama = computed(() => {
  const current = props.ancestorPath.at(-1);
  if (!current || props.composingChild) return false;
  return Boolean(current.parent_branch_id || props.childrenMap[current.id]?.length);
});

const showModeToggles = computed(() => props.hasParent && !props.isMobile);

const viewModeToggleLabel = computed(() => {
  if (props.dualUnavailable) {
    return props.viewMode === 'dual'
      ? '当前空间仅够单栏，拉宽后恢复双栏。点击保持单栏'
      : '当前空间仅够单栏，点击后将在拉宽时使用双栏';
  }
  if (props.viewMode === 'dual') {
    return '当前：双栏对照，点击切回单栏视图';
  }
  return '当前：单栏视图，点击切换为双栏对照（左侧显示上级对话）';
});

function toggleViewMode() {
  emit('update:viewMode', props.viewMode === 'dual' ? 'single' : 'dual');
}
</script>

<template>
  <header
    class="workspace-header flex h-[var(--workspace-header-height)] shrink-0 items-center bg-[var(--bg-canvas)]"
    :class="{
      'gap-1 px-2 sm:gap-2 sm:px-4': isMobile,
      'with-right-sidebar': !isMobile && !overlayRight && sidebar?.open.value,
    }"
  >
    <div
      class="workspace-navigation relative flex h-full min-w-0 flex-1 items-center gap-1 sm:gap-2"
      :class="[
        { invisible: fullWidth },
        !isMobile && 'desktop after:pointer-events-none after:absolute after:inset-x-0 after:top-full after:z-10 after:h-4 after:bg-linear-to-b after:from-[var(--bg-canvas)]/70 after:via-[var(--bg-canvas)]/25 after:to-transparent',
      ]"
      :inert="fullWidth || undefined"
    >
      <SidebarTrigger
        v-if="isMobile || isSidebarCollapsed"
        :mobile="isMobile"
        @click="emit('open-sidebar')"
      />

      <span
        v-if="title !== undefined"
        class="sidebar-heading min-w-0 flex-1 truncate text-sm font-medium text-[var(--text-primary)] sm:px-1.5 sm:text-base"
        :title="title"
        >{{ title }}</span
      >
      <BranchBreadcrumbs
        v-else
        class="sidebar-heading"
        :path="ancestorPath"
        :children-map="childrenMap"
        :composing-child="composingChild"
        :is-mobile="isMobile"
        @select="emit('select-branch', $event)"
      />

      <Button
        v-if="parentAnchor"
        variant="ghost"
        size="workspaceIcon"
        data-testid="jump-parent-button"
        :title="tr('返回上级对话')"
        :aria-label="tr('返回上级对话')"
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

      <WorkspaceModeToggle
        v-if="showModeToggles"
        :icon="viewMode === 'dual' ? Columns2 : Square"
        data-testid="view-mode-toggle"
        :data-view-mode="viewMode"
        :aria-pressed="viewMode === 'dual'"
        :title="tr(viewModeToggleLabel)"
        :aria-label="tr(viewModeToggleLabel)"
        @click="toggleViewMode"
      />
      <SidebarModeToggle v-if="showModeToggles" />
      <Button
        v-if="showPanorama"
        variant="ghost"
        size="workspaceIcon"
        data-testid="open-panorama-button"
        :disabled="!canOpenPanorama"
        :title="tr('打开全景图，查看整棵对话树')"
        :aria-label="tr('全景图')"
        class="disabled:pointer-events-auto disabled:cursor-not-allowed"
        @click="emit('open-panorama')"
      >
        <PanoramaIcon />
      </Button>
      <MobileNewChatButton />
    </div>
    <div :class="{ 'absolute right-4 z-10': !isMobile }" class="flex shrink-0 gap-1 empty:hidden">
      <slot name="right-toggle">
        <Button
          v-if="!isMobile && !overlayRight && sidebar?.open.value"
          variant="ghost"
          size="workspaceIcon"
          data-testid="right-sidebar-expand-toggle"
          class="motion-safe:transition-opacity motion-safe:starting:opacity-0"
          :title="expandLabel"
          :aria-label="expandLabel"
          :aria-expanded="fullWidth"
          @click="sidebar.toggleExpanded()"
        >
          <component :is="fullWidth ? Minimize : Maximize" :size="18" :stroke-width="1.75" aria-hidden="true" />
        </Button>
        <RightSidebarToggle
          v-if="sidebar?.showToggle.value"
          :open="sidebar.open.value"
          @toggle="sidebar.change(!sidebar.open.value)"
        />
      </slot>
    </div>
  </header>
</template>

<style scoped>
.workspace-header.with-right-sidebar {
  border-top-right-radius: var(--radius-lg);
}

@media (prefers-reduced-motion: no-preference) {
  /* 与 Sheet 的并排滑入、滑出同步。 */
  .workspace-header {
    transition: border-top-right-radius 150ms var(--ease-standard);
  }

  .workspace-header.with-right-sidebar {
    transition-duration: 180ms;
  }
}

/* 开关锚定整行右缘。侧栏滑入时，导航只需为尚未被侧栏占用的那段空间让位。 */
.workspace-navigation.desktop {
  padding-inline: 1rem max(1rem, 100% - 100cqw + var(--right-toggle-space));
}

header :deep(button:not(.view-mode-toggle):focus-visible) {
  outline-color: var(--text-secondary);
}

@container (width < 32rem) {
  .workspace-navigation.desktop {
    gap: 0.125rem;
    padding-inline: 0.375rem max(0.375rem, 100% - 100cqw + var(--right-toggle-space));
  }
  .workspace-navigation.desktop :deep(> button) {
    width: 1.875rem;
    height: 1.875rem;
    flex-shrink: 0;
  }
}
</style>
