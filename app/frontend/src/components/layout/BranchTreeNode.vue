<script setup lang="ts">
import { computed, inject, ref } from 'vue';
import { ChevronDown, ChevronRight, MoreHorizontal } from 'lucide-vue-next';
import { useNavigation } from '@/composables/workspaceNavigation';
import NodeMenu from './NodeMenu.vue';
import { vNodeMenu } from '@/composables/nodeMenu';
import Tooltip from '@/components/ui/Tooltip.vue';
import { useBranchStore, useTreeStore } from '@/stores';
import type { BranchNodeSummary } from '@/types/api';

const props = defineProps<{
  node: BranchNodeSummary;
  depth: number;
  activeBranchId: string | null;
  openingSession?: boolean;
}>();

const emit = defineEmits<{
  select: [branchId: string];
  rename: [branch: BranchNodeSummary];
  delete: [branch: BranchNodeSummary];
}>();

const treeStore = useTreeStore();
const navigation = useNavigation();
const target = computed(() => navigation?.opening.value);
const branches = useBranchStore();
const actions = inject<{
  openCreateTree: () => void;
  openChild: (tree: string, parent: string, id: string) => void;
} | null>('workspaceActions', null);
const drafts = computed(() => branches.childRows(props.node.id, props.node.tree_id));
const contextMenuPos = ref<{ x: number; y: number } | null>(null);

const children = computed(() => treeStore.childrenMap[props.node.id] ?? []);
const hasChildren = computed(
  () =>
    drafts.value.length > 0 ||
    children.value.length > 0 ||
    (!props.depth && treeStore.summaries[props.node.tree_id]?.branch_count > 1),
);
const expanded = computed(() => treeStore.isExpanded(props.node.id));
const isActive = computed(() => !branches.childSession && props.activeBranchId === props.node.id);
const isRoot = computed(() => props.node.parent_branch_id === null);

const statusIndicator = computed<'approval' | 'running' | 'danger' | null>(() => {
  const activeRun = props.node.active_run;
  if (activeRun) {
    if (activeRun.has_pending_approval) return 'approval';
    return 'running';
  }
  if (
    props.node.last_visible_status === 'failed' ||
    props.node.last_visible_status === 'interrupted'
  ) {
    return 'danger';
  }
  return null;
});

const statusLabel = computed(() => {
  if (statusIndicator.value === 'approval') return '等待操作确认';
  if (statusIndicator.value === 'running') return '正在生成';
  if (statusIndicator.value === 'danger') {
    return props.node.last_visible_status === 'interrupted' ? '回答已中断' : '上次生成失败';
  }
  return '';
});

function toggleExpand() {
  treeStore.toggleExpand(props.node.id);
  if (isRoot.value && expanded.value) void branches.loadChildIndex(props.node.tree_id);
}

function selectNode() {
  if (props.openingSession && branches.activeSession && !branches.activeSession.branch) {
    actions?.openCreateTree();
    return;
  }
  if (branches.activeSession) {
    emit('select', props.node.id);
    return;
  }
  if (isActive.value && navigation?.blocked.value) {
    navigation.cancel();
    return;
  }
  if (hasChildren.value && (isActive.value || !expanded.value)) {
    if (isActive.value) toggleExpand();
    else treeStore.toggleExpand(props.node.id); // Navigation will refresh the child draft index.
  }
  if (!isActive.value) emit('select', props.node.id);
}

function openContextMenu(event: MouseEvent) {
  contextMenuPos.value = { x: event.clientX, y: event.clientY };
}

function closeContextMenu() {
  contextMenuPos.value = null;
}
</script>

<template>
  <div class="select-none">
    <div
      :id="'branch-row-' + node.id"
      v-node-menu
      class="group flex h-9 min-w-min cursor-pointer items-center gap-1 rounded-[var(--radius-md)] pr-2 transition-colors duration-150"
      :class="
        isActive
          ? 'bg-[var(--accent-primary-soft)] font-medium text-[var(--text-primary)]'
          : 'text-[var(--sidebar-node-text)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]'
      "
      :style="{ paddingLeft: 4 + depth * 16 + 'px' }"
      @click="selectNode"
      @contextmenu.prevent="openContextMenu"
    >
      <!-- 展开/折叠按钮 -->
      <button
        v-if="hasChildren"
        type="button"
        class="inline-flex h-5 w-5 shrink-0 items-center justify-center rounded text-[var(--text-muted)] hover:bg-[var(--border-default)]/50 hover:text-[var(--text-primary)]"
        :aria-label="expanded ? '折叠下级分支' : '展开下级分支'"
        :aria-expanded="expanded"
        @click.stop="toggleExpand"
      >
        <ChevronDown v-if="expanded" :size="16" :stroke-width="1.75" />
        <ChevronRight v-else :size="16" :stroke-width="1.75" />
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

      <!-- 标题不参与整行的最小宽度计算，只有层级缩进过深时才横向滚动。 -->
      <button
        type="button"
        class="flex min-w-[72px] flex-1 items-center [contain:inline-size] gap-1.5 text-left"
        :aria-current="isActive ? 'page' : undefined"
      >
        <Tooltip
          :text="node.title"
          position="right"
          content-class="text-sm"
          class="min-w-0 flex-1"
        >
          <span class="block truncate whitespace-nowrap">
            {{ node.title }}
          </span>
        </Tooltip>

        <span
          v-if="
            (openingSession && branches.activeSession?.state !== 'merge') ||
            (target?.branchId === node.id && !target.draft)
          "
          aria-label="正在打开"
          class="size-2 shrink-0 rounded-full bg-[var(--text-muted)] motion-safe:animate-pulse"
        />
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

      <button
        type="button"
        class="shrink-0 rounded px-1 py-1 text-[var(--text-muted)] opacity-0 hover:bg-[var(--bg-surface)] group-focus-within:opacity-100 group-hover:opacity-100 [@media(pointer:coarse)]:opacity-100"
        :aria-label="node.title + ' 的更多操作'"
        @click.stop="openContextMenu"
      >
        <MoreHorizontal :size="17" />
      </button>
    </div>
    <Teleport to="body">
      <NodeMenu
        v-if="contextMenuPos"
        :key="contextMenuPos.x + '-' + contextMenuPos.y"
        data-sidebar-region
        v-bind="contextMenuPos"
        class="text-sm [&_svg]:size-4"
        :node="node"
        @close="closeContextMenu"
        @rename="emit('rename', $event)"
        @delete="emit('delete', $event)"
      />
    </Teleport>
    <button
      v-if="expanded && isRoot && treeStore.errors[node.tree_id]"
      class="ml-8 p-1 text-[var(--status-danger)]"
      @click="treeStore.loadTree(node.tree_id).catch(() => {})"
    >
      加载失败，点击重试
    </button>
    <button
      v-if="isRoot && branches.childIndexErrors[node.tree_id]"
      class="ml-8 text-[var(--status-warning)]"
      @click="branches.loadChildIndex(node.tree_id)"
    >
      草稿加载失败，点击重试
    </button>
    <!-- 递归渲染子分支（不设缩进上限） -->
    <div v-if="hasChildren && expanded" class="mt-0.5 space-y-0.5">
      <button
        v-for="(draft, i) in drafts"
        :id="'draft-row-' + draft.key"
        :key="draft.key"
        type="button"
        data-testid="child-draft-row"
        :aria-current="draft.active ? 'page' : undefined"
        :title="draft.hint"
        :style="{ paddingLeft: 12 + (depth + 1) * 16 + 'px' }"
        class="flex w-full min-w-max items-center gap-2 rounded-[var(--radius-md)] py-2 pr-2"
        :class="
          draft.active
            ? 'bg-[var(--accent-primary-soft)] font-medium text-[var(--text-primary)]'
            : 'text-[var(--sidebar-node-text)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]'
        "
        @click="actions?.openChild(node.tree_id, node.id, draft.id)"
      >
        <span class="h-2 w-2 rounded-full border border-dashed border-[var(--accent-primary)]" />
        <span
          v-if="target?.draft === draft.id"
          aria-label="正在打开"
          class="size-2 rounded-full bg-[var(--text-muted)] motion-safe:animate-pulse"
        />
        新建分支{{ drafts.length > 1 ? ' ' + (i + 1) : '' }}
        <span
          v-if="draft.hasContent"
          class="rounded bg-[var(--bg-subtle)] px-1.5 text-[13px] text-[var(--text-muted)]"
          >草稿</span
        >
        <span v-if="draft.error" class="text-[var(--status-warning)]">未保存</span>
      </button>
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
