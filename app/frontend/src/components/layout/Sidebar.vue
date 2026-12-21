<script setup lang="ts">
import { useAuthStore } from '@/stores/auth';
import type { BranchNodeSummary } from '@/types/api';
import BranchTree from './BranchTree.vue';
import SidebarAccountMenu from './SidebarAccountMenu.vue';
import TreeSelector from './TreeSelector.vue';

const auth = useAuthStore();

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
        <SidebarAccountMenu
          v-if="auth.view?.state === 'authenticated'"
          :email="auth.view.user.email"
          @open-settings="emit('open-settings')"
        />
        <slot />
      </div>
    </div>
  </div>
</template>
