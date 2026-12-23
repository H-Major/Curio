<script setup lang="ts">
import { computed } from 'vue';
import { Pencil, Trash2, FolderInput } from 'lucide-vue-next';
import type { BranchNodeSummary } from '@/types/api';
import { useCatalogActions } from '@/composables/useCatalogActions';
import SidebarMenu from './SidebarMenu.vue';
const props = defineProps<{ node: BranchNodeSummary; x: number; y: number; class?: string }>();
const emit = defineEmits<{
  rename: [node: BranchNodeSummary];
  delete: [node: BranchNodeSummary];
  close: [];
}>();
const actions = useCatalogActions();
const root = computed(() => !props.node.parent_branch_id);
</script>
<template>
  <SidebarMenu
    :x="x"
    :y="y"
    :class="props.class"
    data-testid="panorama-context-menu"
    @close="emit('close')"
  >
    <button role="menuitem" data-testid="panorama-ctx-rename" @click="emit('rename', node)">
      <Pencil :size="14" />{{ root ? '重命名对话' : '重命名分支' }}
    </button>
    <button v-if="root" role="menuitem" @click="actions?.move(node)">
      <FolderInput :size="14" />移动到项目
    </button>
    <button
      role="menuitem"
      class="text-[var(--status-danger)]"
      data-testid="panorama-ctx-delete"
      @click="emit('delete', node)"
    >
      <Trash2 :size="14" />{{ root ? '删除对话' : '删除分支' }}
    </button>
  </SidebarMenu>
</template>
