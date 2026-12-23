<script setup lang="ts">
import { computed } from 'vue';
import { Archive, Pencil, Trash2, FolderInput } from 'lucide-vue-next';
import { CHATS, ARCHIVED_CHATS } from '@/engine/catalog';
import { useProjectStore, useTreeStore } from '@/stores';
import type { BranchNodeSummary } from '@/types/api';
import { useCatalogActions } from '@/composables/useCatalogActions';
import SidebarMenu from './SidebarMenu.vue';
import ChatProjectMenu from './ChatProjectMenu.vue';
const props = defineProps<{ node: BranchNodeSummary; x: number; y: number; class?: string }>();
const emit = defineEmits<{
  rename: [node: BranchNodeSummary];
  delete: [node: BranchNodeSummary];
  close: [];
}>();
const actions = useCatalogActions();
const root = computed(() => !props.node.parent_branch_id);
const trees = useTreeStore();
const projects = useProjectStore();
const chat = computed(() => {
  const tree = trees.summaries[props.node.tree_id];
  return root.value && tree?.project_id === CHATS ? tree : null;
});
</script>
<template>
  <SidebarMenu
    :x="x"
    :y="y"
    :class="props.class"
    data-testid="panorama-context-menu"
    @close="emit('close')"
  >
    <template v-if="chat">
      <button role="menuitem" data-testid="panorama-ctx-rename" @click="emit('rename', node)">
        <Pencil :size="15" />重命名
      </button>
      <template v-if="chat.id !== projects.chatDraftId">
        <button role="menuitem" @click="actions?.moveChat(chat, ARCHIVED_CHATS)">
          <Archive :size="15" />归档
        </button>
        <ChatProjectMenu :chat="chat" />
      </template>
    </template>
    <template v-else>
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
    </template>
  </SidebarMenu>
</template>
