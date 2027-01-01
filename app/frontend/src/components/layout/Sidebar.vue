<script setup lang="ts">
import { useSidebarLayout } from '@/composables/useSidebarLayout';
import { useAuthStore } from '@/stores/auth';
import type { BranchNodeSummary } from '@/types/api';
import SidebarAccountMenu from './SidebarAccountMenu.vue';
import TreeSelector from './TreeSelector.vue';

const auth = useAuthStore();
const { isMobile } = useSidebarLayout();

defineProps<{
  activeBranchId: string | null;
}>();

const emit = defineEmits<{
  'create-tree': [projectId: string];
  'select-branch': [branchId: string];
  'rename-branch': [branch: BranchNodeSummary];
  'delete-branch': [branch: BranchNodeSummary, event: MouseEvent];
  'open-settings': [];
}>();
</script>

<template>
  <div class="workspace-sidebar flex min-h-0 flex-1 flex-col">
    <TreeSelector
      :active-branch-id="activeBranchId"
      @create-tree="emit('create-tree', $event)"
      @select="emit('select-branch', $event)"
      @rename="emit('rename-branch', $event)"
      @delete="(node, event) => emit('delete-branch', node, event)"
    />

    <div
      data-testid="sidebar-bottom-panel"
      class="sidebar-panel shrink-0 px-[var(--row-inset)] py-2"
    >
      <div data-testid="sidebar-settings-section" class="flex items-center pt-0.5">
        <SidebarAccountMenu
          v-if="auth.view?.state === 'authenticated'"
          :mobile="isMobile"
          @open-settings="emit('open-settings')"
        />
        <slot />
      </div>
    </div>
  </div>
</template>
