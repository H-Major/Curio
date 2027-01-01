<script setup lang="ts">
import { useRowOwner } from '@/remote/deviceDirectory';
const owner = useRowOwner();
import { computed, onMounted, ref } from 'vue';
import { Archive, Pencil, Trash2, FolderInput, Flag } from 'lucide-vue-next';
import { CHATS, ARCHIVED_CHATS } from '@/engine/catalog';
import { useProjectStore, useTreeStore } from '@/stores';
import type { BranchNodeSummary } from '@/types/api';
import { useCatalogActions } from '@/composables/useCatalogActions';
import SidebarMenu from './SidebarMenu.vue';
import ChatProjectMenu from './ChatProjectMenu.vue';
const props = withDefaults(
  defineProps<{
    node: BranchNodeSummary;
    x: number;
    y: number;
    class?: string;
    todo?: boolean;
    savingTodo?: boolean;
  }>(),
  { todo: undefined },
);
const emit = defineEmits<{
  rename: [node: BranchNodeSummary];
  delete: [node: BranchNodeSummary, event: MouseEvent];
  close: [];
  setTodo: [todo: boolean];
}>();
const actions = useCatalogActions();
const root = computed(() => !props.node.parent_branch_id);
const trees = useTreeStore(owner?.source.pinia);
const projects = useProjectStore(owner?.source.pinia);
const chat = computed(() => {
  const tree = trees.summaries[props.node.tree_id];
  return root.value && tree?.project_id === CHATS ? tree : null;
});
const isChatDraft = computed(() => !!chat.value && chat.value.id === projects.chatDraftId);
const showSource = computed(
  () => !root.value && !(projects.aggregate?.treeMode ?? projects.treeMode),
);
const source = computed(() =>
  trees
    .getAncestorPath(props.node.id)
    .map((n) => n.title)
    .join(' → '),
);
const failed = ref(false);
const ready = computed(() => {
  const id = props.node.tree_id;
  const detail = trees.treeDetailsById[id];
  return (
    root.value ||
    !!(detail && detail.revision >= trees.summaries[id]?.revision && trees.hasBranch(props.node.id))
  );
});
async function loadSource() {
  if (ready.value) return;
  try {
    await trees.loadTree(props.node.tree_id);
    failed.value = !ready.value;
  } catch {
    failed.value = true;
  }
}
onMounted(loadSource);
</script>
<template>
  <SidebarMenu
    :x="x"
    :y="y"
    :class="props.class"
    data-testid="panorama-context-menu"
    @close="emit('close')"
  >
    <button
      v-if="todo !== undefined"
      role="menuitem"
      :disabled="savingTodo"
      @click="emit('setTodo', !todo)"
    >
      <Flag :size="15" :stroke-width="1.75" :class="{ 'text-[var(--status-danger)]': todo }" />
      {{ todo ? '取消待办' : '设为待办' }}
    </button>
    <div
      v-if="showSource"
      class="max-h-32 overflow-auto break-words px-2 py-1.5 text-xs text-[var(--text-secondary)]"
    >
      <span v-if="ready">{{ source }}</span>
      <button v-else-if="failed" role="menuitem" @click.stop="loadSource">
        来源加载失败，重试
      </button>
      <span v-else>正在读取来源…</span>
    </div>
    <template v-if="chat">
      <button role="menuitem" data-testid="panorama-ctx-rename" @click="emit('rename', node)">
        <Pencil :size="15" :stroke-width="1.75" />重命名
      </button>
      <template v-if="!isChatDraft">
        <button role="menuitem" @click="actions?.moveChat(chat, ARCHIVED_CHATS)">
          <Archive :size="15" :stroke-width="1.75" />归档
        </button>
        <ChatProjectMenu :chat="chat" />
      </template>
    </template>
    <template v-else>
      <button role="menuitem" data-testid="panorama-ctx-rename" @click="emit('rename', node)">
        <Pencil :size="15" :stroke-width="1.75" />{{ root ? '重命名对话' : '重命名分支' }}
      </button>
      <button v-if="root" role="menuitem" @click="actions?.move(node)">
        <FolderInput :size="15" :stroke-width="1.75" />移动到项目
      </button>
    </template>
    <button
      v-if="!isChatDraft"
      role="menuitem"
      class="text-[var(--status-danger)]"
      :disabled="!ready"
      data-testid="panorama-ctx-delete"
      @click="emit('delete', node, $event)"
    >
      <Trash2 :size="15" :stroke-width="1.75" />{{ root ? '删除对话' : '删除分支' }}
    </button>
  </SidebarMenu>
</template>
