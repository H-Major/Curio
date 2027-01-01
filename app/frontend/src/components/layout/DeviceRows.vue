<script setup lang="ts">
import { provide, computed } from 'vue';
import { useControls } from '@/remote/controller';
import { rowOwner, type Owner, type ChatRow } from '@/remote/deviceDirectory';
import { catalogActionsKey } from '@/composables/useCatalogActions';
import { navigationKey } from '@/composables/workspaceNavigation';
import type { BranchNodeSummary, Project } from '@/types/api';
import BranchTree from './BranchTree.vue';
import BranchTreeNode from './BranchTreeNode.vue';
import ChildDraftRow from './ChildDraftRow.vue';

const props = defineProps<{
  owner: Owner;
  project?: Project;
  chat?: ChatRow;
  activeBranchId: string | null;
}>();
const directory = useControls()!.directory!;
// Rows render in the visible sidebar, but all actions and reads belong to
// the source machine's Pinia and navigation context.
const { source } = props.owner;
const selected = computed(() => directory.current.value === props.owner.machine.id);
const act = (fn: (s: Owner['source']) => void) => directory.run(props.owner, fn);
provide(rowOwner, {
  source,
  key: props.owner.key,
  get machine() {
    return props.owner.machine;
  },
});
provide(navigationKey, source.navigation);
provide(catalogActionsKey, {
  move: (node) => act((s) => s.actions.move(node)),
  moveChat: (chat, to) => act((s) => s.actions.moveChat(chat, to)),
  project: (action, p, event) => act((s) => s.actions.project(action, p, event)),
});
provide('workspaceActions', {
  openChild: (tree: string, parent: string, id: string) =>
    act((s) => s.openChild(tree, parent, id)),
});
const events = {
  select: (id: string) => act((s) => s.select(id)),
  rename: (node: BranchNodeSummary) => act((s) => s.rename(node)),
  delete: (node: BranchNodeSummary, event: MouseEvent) => act((s) => s.remove(node, event)),
};
</script>
<template>
  <BranchTree
    v-if="project"
    :project="project"
    :active-branch-id="selected ? activeBranchId : null"
    v-on="events"
  />
  <BranchTreeNode
    v-else-if="chat && 'node' in chat"
    :depth="0"
    :flat="!directory.view.treeMode"
    :node="chat.node"
    :active-branch-id="selected ? activeBranchId : null"
    v-on="events"
  />
  <ChildDraftRow
    v-else-if="chat"
    flat="chat"
    :draft="chat.draft"
    :tree-id="chat.tree"
    :parent-id="chat.draft.parentId"
  />
</template>
