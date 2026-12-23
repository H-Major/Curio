<script setup lang="ts">
import { computed, inject } from 'vue';
import { ChevronDown, ChevronRight } from 'lucide-vue-next';
import { useNavigation } from '@/composables/workspaceNavigation';
import { CHATS } from '@/engine/catalog';
import BranchRow from './BranchRow.vue';
import SidebarTitle from './SidebarTitle.vue';
import Tooltip from '@/components/ui/Tooltip.vue';
import { useSidebarRead } from '@/composables/useSidebarRead';
import { useBranchStore, useTreeStore, useProjectStore } from '@/stores';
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
const navigation = useNavigation();
const target = computed(() => navigation?.opening.value);
const branches = useBranchStore();
const projects = useProjectStore();
const chat = computed(
  () => !props.depth && treeStore.summaries[props.node.tree_id]?.project_id === CHATS,
);
const actions = inject<{
  openChild: (tree: string, parent: string, id: string) => void;
} | null>('workspaceActions', null);
const drafts = computed(() => branches.childRows(props.node.id, props.node.tree_id));

const children = computed(() => {
  // The last real child may have been deleted while this root was folded.
  if (!props.depth && treeStore.summaries[props.node.tree_id]?.branch_count === 1) return [];
  return treeStore.childrenMap[props.node.id] ?? [];
});
const hasChildren = computed(
  () =>
    drafts.value.length > 0 ||
    children.value.length > 0 ||
    (!props.depth &&
      (projects.draftRoots[props.node.tree_id] ||
        treeStore.summaries[props.node.tree_id]?.branch_count > 1)),
);
const expanded = computed(() => treeStore.isExpanded(props.node.id));
const isActive = computed(
  () => !branches.activeSession && !branches.childSession && props.activeBranchId === props.node.id,
);
const { row, failed, retry } = useSidebarRead(
  () => {
    if (props.depth) return '';
    const tid = props.node.tree_id;
    const root = treeStore.summaries[tid];
    if (!root) return '';
    // Legacy servers lack the sparse hint. Only visible singletons need a fallback read.
    const fallback = root.branch_count === 1 && projects.draftRoots[tid] === undefined;
    if (!fallback && !(expanded.value && hasChildren.value)) return '';
    return [tid, root.revision, projects.rowEpoch[root.project_id] ?? 0].join('/');
  },
  async () => {
    const tid = props.node.tree_id;
    const root = treeStore.summaries[tid];
    const stale = (treeStore.treeDetailsById[tid]?.revision ?? 0) < root.revision;
    const [indexed] = await Promise.all([
      branches.loadChildIndex(tid),
      expanded.value && stale && root.branch_count > 1 ? treeStore.loadTree(tid) : undefined,
    ]);
    if (!indexed) throw new Error('子分支草稿列表加载失败');
  },
);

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
}

function selectNode() {
  if (branches.activeSession) {
    emit('select', props.node.id);
    return;
  }
  if (isActive.value && navigation?.blocked.value) {
    navigation.cancel();
    return;
  }
  if (hasChildren.value && (isActive.value || !expanded.value)) toggleExpand();
  if (!isActive.value) emit('select', props.node.id);
}
</script>

<template>
  <div ref="row" class="select-none">
    <BranchRow
      :id="'branch-row-' + node.id"
      :node="node"
      :active="isActive"
      :style="{ paddingLeft: 6 + depth * 16 + 'px' }"
      @click="selectNode"
      @rename="emit('rename', $event)"
      @delete="emit('delete', $event)"
    >
      <span
        v-if="depth && !hasChildren"
        class="mr-0.5 inline-flex size-5 shrink-0 items-center justify-center"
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
        class="flex min-w-[72px] flex-1 items-center gap-2 text-left [contain:inline-size]"
        :aria-current="isActive ? 'page' : undefined"
        :aria-expanded="chat && hasChildren ? expanded : undefined"
      >
        <!-- 根会话留出文件夹列，名称与项目名对齐。 -->
        <span v-if="!depth && !chat" class="w-[18px] shrink-0" aria-hidden="true" />
        <Tooltip :text="node.title" position="right" content-class="text-sm" class="min-w-0 flex-1">
          <SidebarTitle>{{ node.title }}</SidebarTitle>
        </Tooltip>

        <span
          v-if="target?.branchId === node.id && !target.draft"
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
        v-if="hasChildren && !chat"
        type="button"
        class="inline-flex size-5 shrink-0 items-center justify-center rounded text-[var(--text-muted)] hover:bg-[var(--border-default)]/50 hover:text-[var(--text-primary)]"
        :class="{ 'order-first mr-0.5': depth }"
        :aria-label="expanded ? '折叠下级分支' : '展开下级分支'"
        :aria-expanded="expanded"
        @click.stop="toggleExpand"
      >
        <component :is="expanded ? ChevronDown : ChevronRight" :size="16" :stroke-width="1.75" />
      </button>
    </BranchRow>
    <button
      v-if="failed"
      type="button"
      class="min-h-9 pl-6 text-[var(--text-secondary)] hover:underline"
      @click="retry"
    >
      加载分支失败，重试
    </button>
    <!-- 递归渲染子分支（不设缩进上限） -->
    <div v-if="hasChildren && expanded" class="mt-0.5 space-y-0.5">
      <button
        v-for="(draft, i) in drafts"
        :id="'draft-row-' + draft.key"
        :key="draft.key"
        type="button"
        data-testid="child-draft-row"
        :aria-current="draft.active && !branches.activeSession ? 'page' : undefined"
        :title="draft.hint"
        :style="{ paddingLeft: 16 + (depth + 1) * 16 + 'px' }"
        class="flex w-full min-w-max items-center gap-2 rounded-[var(--radius-md)] py-2 pr-2"
        :class="
          draft.active && !branches.activeSession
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
