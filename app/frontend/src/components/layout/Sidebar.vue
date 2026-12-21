<script setup lang="ts">
import { Settings } from 'lucide-vue-next';
import type { BranchNodeSummary } from '@/types/api';
import BranchTree from './BranchTree.vue';
import TreeSelector from './TreeSelector.vue';

defineProps<{
  activeBranchId: string | null;
}>();

const emit = defineEmits<{
  'create-tree': [];
  'select-branch': [branchId: string];
  'rename-branch': [branch: BranchNodeSummary];
  'delete-branch': [branch: BranchNodeSummary];
  'open-settings': [];
}>();
</script>

<template>
  <div class="flex min-h-0 flex-1 flex-col">
    <TreeSelector />

    <BranchTree
      :active-branch-id="activeBranchId"
      @create-tree="emit('create-tree')"
      @select="emit('select-branch', $event)"
      @rename="emit('rename-branch', $event)"
      @delete="emit('delete-branch', $event)"
    />

    <div data-testid="sidebar-bottom-panel" class="shrink-0 p-2">
      <div data-testid="sidebar-settings-section" class="flex items-center pt-0.5">
        <button
          type="button"
          class="flex h-11 min-w-0 flex-1 cursor-pointer items-center justify-between rounded-[var(--radius-md)] px-2 text-sm font-medium text-[var(--text-primary)] transition-colors hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]"
          @click="emit('open-settings')"
        >
          <span class="flex shrink-0 items-center gap-2 whitespace-nowrap">
            <Settings :size="20" :stroke-width="1.75" />
            设置
          </span>
        </button>
        <slot />
      </div>
    </div>
  </div>
</template>
