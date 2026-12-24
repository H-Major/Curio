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
  'delete-branch': [branch: BranchNodeSummary];
  'open-settings': [];
}>();
</script>

<template>
  <div class="flex min-h-0 flex-1 flex-col [--row-inset:13.5px]">
    <TreeSelector
      :active-branch-id="activeBranchId"
      @create-tree="emit('create-tree', $event)"
      @select="emit('select-branch', $event)"
      @rename="emit('rename-branch', $event)"
      @delete="emit('delete-branch', $event)"
    />

    <div
      data-testid="sidebar-bottom-panel"
      class="shrink-0 py-2"
      :class="isMobile ? 'px-[var(--row-inset)]' : 'pr-2 pl-4'"
    >
      <div data-testid="sidebar-settings-section" class="flex items-center pt-0.5">
        <SidebarAccountMenu
          v-if="auth.view?.state === 'authenticated'"
          :mobile="isMobile"
          :email="auth.view.user.role === 'demo' ? '体验用户' : auth.view.user.email"
          @open-settings="emit('open-settings')"
        />
        <slot />
      </div>
    </div>
  </div>
</template>
