<script setup lang="ts">
import { computed } from 'vue';
import { useTreeStore, useProjectStore } from '@/stores';
import { useSidebarRead } from '@/composables/useSidebarRead';
import { CHATS } from '@/engine/catalog';
import type { BranchNodeSummary, Project } from '@/types/api';
import BranchTreeNode from './BranchTreeNode.vue';
import SidebarListActions from './SidebarListActions.vue';

const props = defineProps<{ project?: Project; activeBranchId: string | null }>();
const emit = defineEmits<{
  select: [branchId: string];
  rename: [branch: BranchNodeSummary];
  delete: [branch: BranchNodeSummary];
}>();
const trees = useTreeStore();
const projects = useProjectStore();
const pid = props.project?.id ?? CHATS;
const state = computed(() => projects.sidebar.projects[pid]);
const roots = computed(() => {
  const rows = trees.rootsFor(pid);
  return pid === CHATS ? rows.filter((t) => t.id !== projects.chatDraftId) : rows;
});
const { row, failed, retry } = useSidebarRead(
  () => projects.libraryId && projects.libraryId + '/' + (projects.rowEpoch[pid] ?? 0),
  async () => {
    if (!projects.rowsReady(pid)) await projects.list(pid);
  },
);
</script>

<template>
  <div ref="row" class="space-y-0.5">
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
    <button
      v-if="failed"
      type="button"
      class="min-h-9 text-[var(--text-secondary)] hover:underline"
      :class="project ? 'pl-8' : 'pl-1.5'"
      @click="retry"
    >
      加载{{ project ? '会话' : '聊天' }}失败，重试
    </button>
    <p
      v-else-if="project && projects.order[pid] && !roots.length"
      class="py-2 pl-8 text-[13px] text-[var(--text-muted)]"
    >
      暂无会话
    </p>
    <SidebarListActions :project="project" :chats="!project" :state="state" :count="roots.length" />
  </div>
</template>
