<script setup lang="ts">
import { computed } from 'vue';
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
const roots = computed(() => treeStore.childrenMap['__root__'] ?? []);
</script>

<template>
  <!-- 支持纵横双向滚动，深层缩进绝不截断挤压 -->
  <div class="min-h-0 flex-1 overflow-auto px-2 py-2" aria-label="分支树">
    <div v-if="roots.length === 0" class="px-2 py-4 text-center text-xs text-[var(--text-muted)]">
      当前暂无分支
    </div>
    <div v-else class="min-w-max space-y-0.5 pb-4">
      <BranchTreeNode
        v-for="root in roots"
        :key="root.id"
        :node="root"
        :depth="0"
        :active-branch-id="activeBranchId"
        @select="emit('select', $event)"
        @rename="emit('rename', $event)"
        @delete="emit('delete', $event)"
      />
    </div>
  </div>
</template>
