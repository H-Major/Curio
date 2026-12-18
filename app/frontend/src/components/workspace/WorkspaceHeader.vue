<script setup lang="ts">
import { computed } from 'vue';
import { ChevronRight, Columns2, Menu, MoreHorizontal, PanelLeftOpen, Square } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import DropdownMenu from '@/components/ui/DropdownMenu.vue';
import type { WorkspaceViewMode } from '@/stores/settings';
import type { BranchNodeSummary } from '@/types/api';

const props = withDefaults(
  defineProps<{
    ancestorPath: BranchNodeSummary[];
    isMobile: boolean;
    isSidebarCollapsed: boolean;
    viewMode?: WorkspaceViewMode;
    hasParentBranch?: boolean;
    canOpenPanorama?: boolean;
    composingChild?: boolean;
  }>(),
  {
    viewMode: 'single',
    hasParentBranch: false,
  },
);

const emit = defineEmits<{
  'open-sidebar': [];
  'open-panorama': [];
  'select-branch': [branchId: string];
  'update:viewMode': [mode: WorkspaceViewMode];
}>();

const shouldCollapse = computed(() => props.ancestorPath.length > 4);
const rootNode = computed(() => props.ancestorPath[0] ?? null);
const collapsedMiddle = computed(() =>
  shouldCollapse.value ? props.ancestorPath.slice(1, -2) : [],
);
const tailNodes = computed(() =>
  shouldCollapse.value ? props.ancestorPath.slice(-2) : props.ancestorPath,
);

const effectiveViewMode = computed<WorkspaceViewMode>(() =>
  props.isMobile ? 'single' : props.viewMode,
);

const viewModeToggleLabel = computed(() => {
  if (props.isMobile) return '窄屏下自动使用单层视图';
  if (effectiveViewMode.value === 'dual') {
    return '当前：双层视图，点击切换为单层视图';
  }
  return props.hasParentBranch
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
    class="flex h-12 shrink-0 items-center gap-1 border-b border-[var(--border-default)] bg-[var(--bg-sidebar)]/70 px-1.5 sm:gap-2 sm:px-4"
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

    <nav
      aria-label="分支祖先面包屑"
      class="relative flex min-w-0 flex-1 items-center text-sm sm:gap-1 max-sm:[&>button]:px-0 max-sm:[&>span]:px-0 max-sm:[&>svg]:size-3"
    >
      <template v-if="ancestorPath.length === 0">
        <span class="text-[var(--text-muted)]">未选择分支</span>
      </template>

      <!-- 层级 <= 4 时完整展示 -->
      <template v-else-if="!shouldCollapse">
        <template v-for="(node, idx) in ancestorPath" :key="node.id">
          <ChevronRight
            v-if="idx > 0"
            :size="16"
            :stroke-width="1.75"
            class="shrink-0 text-[var(--text-muted)]"
          />
          <button
            v-if="composingChild || idx < ancestorPath.length - 1"
            type="button"
            class="max-w-[160px] truncate rounded-[var(--radius-sm)] px-1.5 py-1 text-[var(--text-secondary)] transition-colors hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]"
            :title="node.title"
            @click="emit('select-branch', node.id)"
          >
            {{ node.title }}
          </button>
          <span
            v-else
            class="max-w-[240px] truncate px-1.5 py-1 font-semibold text-[var(--text-primary)]"
            aria-current="page"
            :title="node.title"
          >
            {{ node.title }}
          </span>
        </template>
      </template>

      <!-- 层级 > 4 时中间折叠为：根分支 / … / 父分支 / 当前分支 -->
      <template v-else>
        <button
          v-if="rootNode"
          type="button"
          class="max-w-[140px] truncate rounded-[var(--radius-sm)] px-1.5 py-1 text-[var(--text-secondary)] transition-colors hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]"
          :title="rootNode.title"
          @click="emit('select-branch', rootNode.id)"
        >
          {{ rootNode.title }}
        </button>

        <ChevronRight :size="16" :stroke-width="1.75" class="shrink-0 text-[var(--text-muted)]" />

        <DropdownMenu align="left" wrapper-class="max-sm:static" class="w-56">
          <template #trigger>
            <button
              type="button"
              class="inline-flex h-6 items-center justify-center rounded-[var(--radius-sm)] px-1.5 text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]"
              title="查看被折叠的祖先分支"
              aria-label="展开被折叠的祖先分支"
              data-testid="breadcrumb-ellipsis"
            >
              <MoreHorizontal :size="17" :stroke-width="1.75" />
            </button>
          </template>
          <template #default="{ close }">
            <div class="px-2 py-1 text-[13px] font-medium text-[var(--text-muted)]">
              已折叠的祖先路径（{{ collapsedMiddle.length }} 层）
            </div>
            <button
              v-for="(anc, i) in collapsedMiddle"
              :key="anc.id"
              type="button"
              role="menuitem"
              class="flex w-full items-center gap-2 rounded-[var(--radius-sm)] px-2.5 py-1.5 text-left text-[var(--text-primary)] hover:bg-[var(--bg-subtle)]"
              @click="
                emit('select-branch', anc.id);
                close();
              "
            >
              <span class="shrink-0 text-[13px] text-[var(--text-muted)]">L{{ i + 2 }}</span>
              <span class="truncate">{{ anc.title }}</span>
            </button>
          </template>
        </DropdownMenu>

        <template v-for="(node, idx) in tailNodes" :key="node.id">
          <ChevronRight :size="16" :stroke-width="1.75" class="shrink-0 text-[var(--text-muted)]" />
          <button
            v-if="composingChild || idx < tailNodes.length - 1"
            type="button"
            class="max-w-[160px] truncate rounded-[var(--radius-sm)] px-1.5 py-1 text-[var(--text-secondary)] transition-colors hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]"
            :title="node.title"
            @click="emit('select-branch', node.id)"
          >
            {{ node.title }}
          </button>
          <span
            v-else
            class="max-w-[240px] truncate px-1.5 py-1 font-semibold text-[var(--text-primary)]"
            aria-current="page"
            :title="node.title"
          >
            {{ node.title }}
          </span>
        </template>
      </template>
      <template v-if="composingChild">
        <ChevronRight :size="16" class="shrink-0 text-[var(--text-muted)]" />
        <span aria-current="page" class="shrink-0 font-semibold">新建分支</span>
      </template>
    </nav>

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
