<script setup lang="ts">
import { nextTick, ref, watch } from 'vue';
import { useTreeStore } from '@/stores';
import type { BranchNodeSummary } from '@/types/api';
import BranchTreeNode from './BranchTreeNode.vue';

defineProps<{
  activeBranchId: string | null;
}>();

const emit = defineEmits<{
  select: [branchId: string];
  rename: [branch: BranchNodeSummary];
  delete: [branch: BranchNodeSummary];
}>();

const treeStore = useTreeStore();
const viewport = ref<HTMLElement>();

// 仅跟随置顶前仍在视口内的当前行，用户已滚去查看别处时不抢回位置。
watch(
  () => treeStore.trees[0]?.id,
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
  <!-- 支持纵横双向滚动，深层缩进绝不截断挤压 -->
  <div
    ref="viewport"
    class="branch-tree min-h-0 flex-1 overflow-auto px-2 py-2 text-sm"
    aria-label="分支树"
  >
    <div
      v-if="treeStore.trees.length === 0"
      class="px-2 py-4 text-center text-[var(--text-muted)]"
    >
      暂无对话树
    </div>
    <div v-else class="min-w-max space-y-0.5 pb-4">
      <BranchTreeNode
        v-for="tree in treeStore.trees"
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
