<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue';
import { ChevronDown, ChevronRight, Pencil, Trash2 } from 'lucide-vue-next';
import Tooltip from '@/components/ui/Tooltip.vue';
import { useTreeStore } from '@/stores';
import type { BranchNodeSummary } from '@/types/api';

const props = defineProps<{
  node: BranchNodeSummary;
  depth: number;
  activeBranchId: string | null;
}>();

const emit = defineEmits<{
  select: [branchId: string];
  rename: [branch: BranchNodeSummary];
  delete: [branch: BranchNodeSummary];
}>();

const treeStore = useTreeStore();
const contextMenuPos = ref<{ x: number; y: number } | null>(null);

const children = computed(() => treeStore.childrenMap[props.node.id] ?? []);
const hasChildren = computed(() => children.value.length > 0);
const expanded = computed(() => treeStore.isExpanded(props.node.id));
const isActive = computed(() => props.activeBranchId === props.node.id);
const isRoot = computed(() => props.node.parent_branch_id === null);

const statusIndicator = computed<'approval' | 'running' | 'danger' | null>(() => {
  const activeRun = props.node.active_run;
  if (activeRun) {
    if (activeRun.has_pending_approval) return 'approval';
    return 'running';
  }
  if (props.node.last_visible_status === 'failed' || props.node.last_visible_status === 'interrupted') {
    return 'danger';
  }
  return null;
});

const statusLabel = computed(() => {
  if (statusIndicator.value === 'approval') return '等待工具审批';
  if (statusIndicator.value === 'running') return '正在生成';
  if (statusIndicator.value === 'danger') {
    return props.node.last_visible_status === 'interrupted' ? '任务已中断' : '上次生成失败';
  }
  return '';
});

function openContextMenu(event: MouseEvent) {
  contextMenuPos.value = { x: event.clientX, y: event.clientY };
}

function closeContextMenu() {
  contextMenuPos.value = null;
}

function onGlobalClick() {
  if (contextMenuPos.value) closeContextMenu();
}

function onKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape' && contextMenuPos.value) {
    closeContextMenu();
  }
}

onMounted(() => {
  window.addEventListener('click', onGlobalClick);
  window.addEventListener('keydown', onKeydown);
});

onBeforeUnmount(() => {
  window.removeEventListener('click', onGlobalClick);
  window.removeEventListener('keydown', onKeydown);
});
</script>

<template>
  <div class="select-none">
    <div
      class="group relative flex items-center gap-1 rounded-[var(--radius-md)] py-1.5 pr-2 text-xs transition-colors duration-150"
      :class="
        isActive
          ? 'bg-[var(--accent-primary-soft)] font-medium text-[var(--text-primary)]'
          : 'text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]'
      "
      :style="{ paddingLeft: `${8 + depth * 16}px` }"
      @contextmenu.prevent="openContextMenu"
    >
      <!-- 当前节点左侧强调条 -->
      <span
        v-if="isActive"
        class="absolute top-1.5 bottom-1.5 left-0 w-[2.5px] rounded-full bg-[var(--accent-primary)]"
        aria-hidden="true"
      />

      <!-- 展开/折叠按钮 -->
      <button
        v-if="hasChildren"
        type="button"
        class="inline-flex h-5 w-5 shrink-0 items-center justify-center rounded text-[var(--text-muted)] hover:bg-[var(--border-default)]/50 hover:text-[var(--text-primary)]"
        :aria-label="expanded ? '折叠子分支' : '展开子分支'"
        @click.stop="treeStore.toggleExpand(node.id)"
      >
        <ChevronDown v-if="expanded" :size="14" :stroke-width="1.75" />
        <ChevronRight v-else :size="14" :stroke-width="1.75" />
      </button>
      <span
        v-else
        class="inline-flex h-5 w-5 shrink-0 items-center justify-center"
        aria-hidden="true"
      >
        <span
          class="inline-block h-[5px] w-[5px] rounded-full transition-colors duration-150"
          :class="
            isActive
              ? 'bg-[var(--accent-primary)]/80'
              : 'bg-[var(--text-muted)]/60 group-hover:bg-[var(--text-secondary)]/75'
          "
        />
      </span>

      <!-- 分支标题（单行显示 + Tooltip 完整标题） -->
      <button
        type="button"
        class="flex min-w-[112px] flex-1 items-center gap-1.5 text-left"
        @click="emit('select', node.id)"
      >
        <Tooltip :text="node.title" position="right" class="min-w-0 max-w-[180px]">
          <span class="block truncate whitespace-nowrap">
            {{ node.title }}
          </span>
        </Tooltip>

        <!-- 迷你状态点 (6~8px) -->
        <span
          v-if="statusIndicator"
          class="inline-block h-[7px] w-[7px] shrink-0 rounded-full"
          :class="{
            'bg-[var(--accent-primary)] curio-status-pulse': statusIndicator === 'running',
            'bg-[var(--status-warning)]': statusIndicator === 'approval',
            'bg-[var(--status-danger)]': statusIndicator === 'danger',
          }"
          :title="statusLabel"
          :aria-label="statusLabel"
        />
      </button>

      <!-- 悬停操作按钮 -->
      <div
        class="ml-1 flex shrink-0 items-center gap-0.5 opacity-0 transition-opacity duration-150 group-hover:opacity-100 group-focus-within:opacity-100"
      >
        <button
          type="button"
          class="inline-flex h-6 w-6 items-center justify-center rounded-[var(--radius-sm)] text-[var(--text-secondary)] hover:bg-[var(--bg-surface)] hover:text-[var(--text-primary)]"
          title="重命名分支"
          aria-label="重命名分支"
          @click.stop="emit('rename', node)"
        >
          <Pencil :size="13" :stroke-width="1.75" />
        </button>
        <button
          v-if="!isRoot"
          type="button"
          class="inline-flex h-6 w-6 items-center justify-center rounded-[var(--radius-sm)] text-[var(--text-secondary)] hover:bg-[var(--status-danger-soft)] hover:text-[var(--status-danger)]"
          title="删除分支"
          aria-label="删除分支"
          @click.stop="emit('delete', node)"
        >
          <Trash2 :size="13" :stroke-width="1.75" />
        </button>
      </div>
    </div>

    <!-- 右键上下文菜单 -->
    <Teleport to="body">
      <div
        v-if="contextMenuPos"
        role="menu"
        class="fixed z-50 w-40 rounded-[var(--radius-md)] border border-[var(--border-default)] bg-[var(--bg-surface)] p-1 text-xs shadow-[var(--shadow-popover)]"
        :style="{ left: `${contextMenuPos.x}px`, top: `${contextMenuPos.y}px` }"
        @click.stop
      >
        <button
          type="button"
          role="menuitem"
          class="flex w-full items-center gap-2 rounded-[var(--radius-sm)] px-2.5 py-1.5 text-[var(--text-primary)] hover:bg-[var(--bg-subtle)]"
          @click="
            emit('rename', node);
            closeContextMenu();
          "
        >
          <Pencil :size="13" :stroke-width="1.75" />
          重命名分支
        </button>
        <button
          v-if="!isRoot"
          type="button"
          role="menuitem"
          class="flex w-full items-center gap-2 rounded-[var(--radius-sm)] px-2.5 py-1.5 text-[var(--status-danger)] hover:bg-[var(--status-danger-soft)]"
          @click="
            emit('delete', node);
            closeContextMenu();
          "
        >
          <Trash2 :size="13" :stroke-width="1.75" />
          删除分支
        </button>
      </div>
    </Teleport>

    <!-- 递归渲染子分支（不设缩进上限） -->
    <div v-if="hasChildren && expanded" class="mt-0.5 space-y-0.5">
      <BranchTreeNode
        v-for="child in children"
        :key="child.id"
        :node="child"
        :depth="depth + 1"
        :active-branch-id="activeBranchId"
        @select="emit('select', $event)"
        @rename="emit('rename', $event)"
        @delete="emit('delete', $event)"
      />
    </div>
  </div>
</template>
