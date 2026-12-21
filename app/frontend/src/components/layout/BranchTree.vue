<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue';
import { SquarePen } from 'lucide-vue-next';
import { useTreeStore, useBranchStore, useProjectStore } from '@/stores';
import type { BranchNodeSummary } from '@/types/api';
import BranchRow from './BranchRow.vue';
import BranchTreeNode from './BranchTreeNode.vue';

const props = defineProps<{
  activeBranchId: string | null;
}>();

const emit = defineEmits<{
  'create-tree': [];
  select: [branchId: string];
  rename: [branch: BranchNodeSummary];
  delete: [branch: BranchNodeSummary];
}>();

const treeStore = useTreeStore();
const projects = useProjectStore();
const branches = useBranchStore();
// Mirror the first reusable root in the pinned row. Other roots (including
// additional blanks moved into this project) must remain reachable by ID.
const blank = computed(() =>
  treeStore.trees.find(
    (tree) =>
      ['新建对话', '新建会话'].includes(tree.title) &&
      tree.branch_count === 1 &&
      !tree.root.active_run &&
      !tree.root.last_visible_status,
  ),
);
const history = computed(() => treeStore.trees.filter((tree) => tree.id !== blank.value?.id));
const selectedNew = computed(
  () =>
    !!projects.current &&
    (!!branches.activeSession ||
      !props.activeBranchId ||
      props.activeBranchId === blank.value?.root_branch_id),
);
const viewport = ref<HTMLElement>();

// 仅跟随置顶前仍在视口内的当前行，用户已滚去查看别处时不抢回位置。
watch(
  () => history.value[0]?.id,
  async (first, previous) => {
    const pane = viewport.value;
    if (!pane || !previous || first !== treeStore.currentTreeId) return;
    const selected = pane.querySelector<HTMLElement>('[aria-current="page"]');
    if (!selected) return;
    const row = selected.closest<HTMLElement>('[id^="branch-row-"]') ?? selected;
    const view = pane.getBoundingClientRect();
    const before = row.getBoundingClientRect();
    if (before.bottom <= view.top || before.top >= view.bottom) return;
    await nextTick();
    if (!pane.contains(row) || !selected.hasAttribute('aria-current')) return;
    const offset = row.getBoundingClientRect().top - pane.getBoundingClientRect().top;
    if (offset < 0) pane.scrollTop += offset;
  },
);
</script>

<template>
  <div class="shrink-0 px-2 text-sm">
    <BranchRow
      :node="blank?.root"
      :active="selectedNew"
      label="新会话"
      class="pl-2"
      @click="projects.current && emit('create-tree')"
      @rename="emit('rename', $event)"
      @delete="emit('delete', $event)"
    >
      <button
        type="button"
        aria-label="新会话"
        :aria-current="selectedNew ? 'page' : undefined"
        :disabled="!projects.current"
        class="flex h-full min-w-0 flex-1 items-center gap-2.5 text-left"
      >
        <SquarePen :size="18" :stroke-width="1.75" aria-hidden="true" />
        新会话
        <span
          v-if="
            branches.activeSession &&
            !branches.activeSession.error &&
            branches.activeSession.state !== 'merge'
          "
          aria-label="正在打开"
          class="size-2 shrink-0 rounded-full bg-[var(--text-muted)] motion-safe:animate-pulse"
        />
      </button>
    </BranchRow>
  </div>
  <!-- 支持纵横双向滚动，深层缩进绝不截断挤压 -->
  <div
    ref="viewport"
    class="branch-tree min-h-0 flex-1 overflow-auto px-2 py-2 text-sm"
    aria-label="对话列表"
  >
    <div class="space-y-0.5 pb-4">
      <BranchTreeNode
        v-for="tree in history"
        :key="tree.id"
        :node="treeStore.getBranchById(tree.root_branch_id) ?? tree.root"
        :depth="0"
        :active-branch-id="activeBranchId"
        @select="emit('select', $event)"
        @rename="emit('rename', $event)"
        @delete="emit('delete', $event)"
      />
    </div>
  </div>
</template>

<style scoped>
@media (hover: hover) {
  /* 仅隐藏滑块，避免鼠标进出侧栏时树区域高度变化。 */
  aside:not(:hover) .branch-tree::-webkit-scrollbar-thumb:horizontal,
  .branch-tree::-webkit-scrollbar-corner {
    background: transparent;
  }

  /* Firefox 的 scrollbar-color 同时作用于两个方向。 */
  @supports not selector(::-webkit-scrollbar-thumb) {
    aside:not(:hover) .branch-tree {
      scrollbar-color: transparent transparent;
    }
  }
}
</style>
