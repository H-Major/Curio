<script setup lang="ts">
import { computed } from 'vue';
import { Settings } from 'lucide-vue-next';
import { useRunStore } from '@/stores';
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

const runStore = useRunStore();

const wsStatusLabel = computed(() => {
  if (runStore.wsState === 'connected') return '在线';
  if (runStore.wsState === 'disconnected') return '离线';
  return '';
});
</script>

<template>
  <div class="flex min-h-0 flex-1 flex-col">
    <TreeSelector @create-tree="emit('create-tree')" />

    <BranchTree
      :active-branch-id="activeBranchId"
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
          <span
            v-if="wsStatusLabel"
            class="flex shrink-0 items-center gap-1.5 whitespace-nowrap text-[13px] text-[var(--text-muted)]"
          >
            <span
              class="inline-block h-2 w-2 rounded-full"
              :class="runStore.wsState === 'connected' ? 'bg-[var(--status-success)]' : 'bg-[var(--status-danger)]'"
            />
            <span>{{ wsStatusLabel }}</span>
          </span>
        </button>
        <slot />
      </div>
    </div>
  </div>
</template>
