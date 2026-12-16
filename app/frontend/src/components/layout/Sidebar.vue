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
  'select-tree': [treeId: string, rootBranchId: string];
  'create-tree': [];
  'rename-tree': [treeId: string, title: string];
  'export-tree': [treeId: string];
  'delete-tree': [treeId: string, title: string, branchCount: number];
  'select-branch': [branchId: string];
  'rename-branch': [branch: BranchNodeSummary];
  'delete-branch': [branch: BranchNodeSummary];
  'open-settings': [];
}>();

const runStore = useRunStore();

const wsStatusLabel = computed(() => {
  if (runStore.wsState === 'connected') return '实时连接正常';
  if (runStore.wsState === 'reconnecting' || runStore.wsState === 'connecting') return '正在重连…';
  return '离线';
});

</script>

<template>
  <div class="flex min-h-0 flex-1 flex-col">
    <TreeSelector
      @select-tree="(treeId, rootId) => emit('select-tree', treeId, rootId)"
      @create-tree="emit('create-tree')"
      @rename-tree="(treeId, title) => emit('rename-tree', treeId, title)"
      @export-tree="emit('export-tree', $event)"
      @delete-tree="(treeId, title, count) => emit('delete-tree', treeId, title, count)"
    />

    <BranchTree
      :active-branch-id="activeBranchId"
      @select="emit('select-branch', $event)"
      @rename="emit('rename-branch', $event)"
      @delete="emit('delete-branch', $event)"
    />

    <div
      data-testid="sidebar-bottom-panel"
      class="shrink-0 space-y-2 border-t border-[var(--border-default)]/80 px-2.5 pt-2.5 pb-2"
    >
      <!-- 3. 设置入口 -->
      <div data-testid="sidebar-settings-section" class="pt-0.5">
        <button
          type="button"
          class="flex w-full cursor-pointer items-center justify-between rounded-[var(--radius-md)] px-2 py-1.5 text-xs font-medium text-[var(--text-secondary)] transition-colors hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]"
          @click="emit('open-settings')"
        >
          <span class="flex shrink-0 items-center gap-2 whitespace-nowrap">
            <Settings :size="15" :stroke-width="1.75" />
            设置
          </span>
          <span
            class="flex shrink-0 items-center gap-1.5 whitespace-nowrap text-[11px] text-[var(--text-muted)]"
            :title="wsStatusLabel"
          >
            <span
              class="inline-block h-2 w-2 rounded-full"
              :class="{
                'bg-[var(--status-success)]': runStore.wsState === 'connected',
                'bg-[var(--status-warning)] curio-status-pulse':
                  runStore.wsState === 'connecting' || runStore.wsState === 'reconnecting',
                'bg-[var(--status-danger)]': runStore.wsState === 'disconnected',
              }"
            />
            <span>{{ runStore.wsState === 'connected' ? '在线' : wsStatusLabel }}</span>
          </span>
        </button>
      </div>
    </div>
  </div>
</template>
