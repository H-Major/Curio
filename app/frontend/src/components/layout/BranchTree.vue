<script setup lang="ts">
import { computed } from 'vue';
import { useTreeStore, useProjectStore } from '@/stores';
import { useSidebarRead } from '@/composables/useSidebarRead';
import type { BranchNodeSummary, Project } from '@/types/api';
import BranchTreeNode from './BranchTreeNode.vue';
import SidebarListActions from './SidebarListActions.vue';

const props = defineProps<{ project: Project; activeBranchId: string | null }>();
const emit = defineEmits<{
  select: [branchId: string];
  rename: [branch: BranchNodeSummary];
  delete: [branch: BranchNodeSummary];
}>();
const trees = useTreeStore();
const projects = useProjectStore();
const pid = props.project.id;
const state = computed(() => projects.sidebar.projects[pid]);
const roots = computed(() => trees.rootsFor(pid));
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
      class="h-9 pl-8 text-[var(--text-secondary)] hover:underline"
      @click="retry"
    >
      加载会话失败，重试
    </button>
    <p
      v-else-if="projects.order[pid] && !roots.length"
      class="py-2 pl-8 text-[13px] text-[var(--text-muted)]"
    >
      暂无会话
    </p>
    <SidebarListActions :project="project" :state="state" :count="roots.length" />
  </div>
</template>
