<script setup lang="ts">
import { useRowOwner } from '@/remote/deviceDirectory';
const owner = useRowOwner();
import { computed } from 'vue';
import { useTreeStore, useProjectStore } from '@/stores';
import { useSidebarRead } from '@/composables/useSidebarRead';
import { useWaitPhase } from '@/composables/useWaitPhase';
import ContentSkeleton from '@/components/ui/ContentSkeleton.vue';
import { CHATS } from '@/engine/catalog';
import type { BranchNodeSummary, Project } from '@/types/api';
import { useFlatRows } from '@/composables/useFlatRows';
import ChildDraftRow from './ChildDraftRow.vue';
import BranchTreeNode from './BranchTreeNode.vue';
import SidebarListActions from './SidebarListActions.vue';

const props = defineProps<{ project?: Project; activeBranchId: string | null }>();
const emit = defineEmits<{
  select: [branchId: string];
  rename: [branch: BranchNodeSummary];
  delete: [branch: BranchNodeSummary];
}>();
const trees = useTreeStore(owner?.source.pinia);
const projects = useProjectStore(owner?.source.pinia);
const pid = props.project?.id ?? CHATS;
const flat = useFlatRows(pid, owner?.source.pinia);
const showFlat = computed(
  () => !(projects.aggregate?.treeMode ?? projects.treeMode) && !!projects.flatPages[pid],
);
const state = computed(() =>
  owner ? { open: true, limit: owner.source.limits[pid] ?? 6 } : projects.sidebar.projects[pid],
);
const roots = computed(() => {
  const rows = trees.rootsFor(pid);
  return pid === CHATS ? rows.filter((t) => t.id !== projects.chatDraftId) : rows;
});
const { row, failed, retry } = useSidebarRead(
  () =>
    owner && owner.machine.light !== '已连接'
      ? ''
      : projects.libraryId && projects.libraryId + '/' + projects.pageRequest(pid).key,
  async () => {
    if (!projects.rowsReady(pid)) await projects.list(pid);
  },
);
// An empty array is a confirmed result. Keep it and any visible rows during refreshes.
const loading = computed(() => !failed.value && !projects.order[pid]);
const phase = useWaitPhase(() => (loading.value ? performance.now() : undefined));
</script>

<template>
  <!-- Align each model with the project title (18px folder + 8px gap). -->
  <div ref="row" class="space-y-0.5" :class="{ '[--project-indent:26px]': project }" :aria-busy="loading">
    <template v-if="showFlat">
      <template
        v-for="item in [...flat.pending, ...flat.rows.slice(0, state.limit)]"
        :key="item.key"
      >
        <BranchTreeNode
          v-if="'node' in item"
          :node="item.node"
          :depth="0"
          flat
          :active-branch-id="activeBranchId"
          @select="emit('select', $event)"
          @rename="emit('rename', $event)"
          @delete="emit('delete', $event)"
        />
        <ChildDraftRow
          v-else
          flat
          :draft="item.draft"
          :tree-id="item.tree"
          :parent-id="item.draft.parentId"
          :indent="project ? 32 : 6"
        />
      </template>
    </template>
    <template v-else>
      <BranchTreeNode
        v-for="tree in roots.slice(0, state.limit)"
        :key="tree.id"
        :node="tree.root"
        :depth="0"
        :active-branch-id="activeBranchId"
        @select="emit('select', $event)"
        @rename="emit('rename', $event)"
        @delete="emit('delete', $event)"
      />
    </template>
    <div v-if="loading" class="flex h-9 items-center" :class="project ? 'pl-8' : 'pl-1.5'">
      <ContentSkeleton v-if="phase !== 'immediate'" shape="line" class="w-2/3" />
    </div>
    <button
      v-else-if="failed"
      type="button"
      class="min-h-9 text-[var(--text-secondary)] hover:underline"
      :class="project ? 'pl-8' : 'pl-1.5'"
      @click="retry"
    >
      加载{{ project ? '会话' : '聊天' }}失败，重试
    </button>
    <p v-else-if="project && !roots.length" class="py-2 pl-8 text-[13px] text-[var(--text-muted)]">
      暂无会话
    </p>
    <SidebarListActions
      :project="project"
      :chats="!project"
      :state="state"
      :header-id="owner ? 'project-' + owner.source.generation + '-' + pid : undefined"
      :resize="
        owner ? (more) => (owner!.source.limits[pid] = more ? state.limit + 6 : 6) : undefined
      "
      :count="showFlat ? flat.total : roots.length"
    />
  </div>
</template>
