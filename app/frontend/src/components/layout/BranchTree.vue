<script setup lang="ts">
import { useRowOwner } from '@/remote/deviceDirectory';
const owner = useRowOwner();
import { computed } from 'vue';
import { useProjectStore } from '@/stores';
import { useSidebarRead } from '@/composables/useSidebarRead';
import { useWaitPhase } from '@/composables/useWaitPhase';
import ContentSkeleton from '@/components/ui/ContentSkeleton.vue';
import { CHATS } from '@/engine/catalog';
import type { BranchNodeSummary, Project } from '@/types/api';
import { useBranchRows } from '@/composables/useBranchRows';
import ChildDraftRow from './ChildDraftRow.vue';
import BranchTreeNode from './BranchTreeNode.vue';
import SidebarListActions from './SidebarListActions.vue';

const props = defineProps<{ project?: Project; activeBranchId: string | null }>();
const emit = defineEmits<{
  select: [branchId: string];
  rename: [branch: BranchNodeSummary];
  delete: [branch: BranchNodeSummary, event: MouseEvent];
}>();
const projects = useProjectStore(owner?.source.pinia);
const pid = props.project?.id ?? CHATS;
const { flat, showFlat, state, roots, flatRows, visibleRoots } = useBranchRows(pid, owner);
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
  <div ref="row" class="space-y-0.5" :class="{ 'project-sessions': project }" :aria-busy="loading">
    <template v-if="showFlat">
      <template v-for="item in flatRows" :key="item.key">
        <BranchTreeNode
          v-if="'node' in item"
          :node="item.node"
          :depth="0"
          flat
          :active-branch-id="activeBranchId"
          @select="emit('select', $event)"
          @rename="emit('rename', $event)"
          @delete="(node, event) => emit('delete', node, event)"
        />
        <ChildDraftRow
          v-else
          :flat="project ? 'project' : 'chat'"
          :draft="item.draft"
          :tree-id="item.tree"
          :parent-id="item.draft.parentId"
        />
      </template>
    </template>
    <template v-else>
      <BranchTreeNode
        v-for="tree in visibleRoots"
        :key="tree.id"
        :node="tree.root"
        :depth="0"
        :active-branch-id="activeBranchId"
        @select="emit('select', $event)"
        @rename="emit('rename', $event)"
        @delete="(node, event) => emit('delete', node, event)"
      />
    </template>
    <div v-if="loading" class="flex h-9 items-center" :class="project ? 'pl-[var(--row-title)]' : 'pl-[var(--row-pad)]'">
      <ContentSkeleton v-if="phase !== 'immediate'" shape="line" class="w-2/3" />
    </div>
    <button
      v-else-if="failed"
      type="button"
      class="min-h-9 text-[var(--text-secondary)] hover:underline"
      :class="project ? 'pl-[var(--row-title)]' : 'pl-[var(--row-pad)]'"
      @click="retry"
    >
      加载{{ project ? '会话' : '聊天' }}失败，重试
    </button>
    <p v-else-if="project && !roots.length" class="py-2 pl-[var(--row-title)] text-[13px] text-[var(--text-muted)]">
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
