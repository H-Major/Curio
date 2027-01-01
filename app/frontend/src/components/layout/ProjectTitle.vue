<script setup lang="ts">
import { computed } from 'vue';
import { useBranchRows } from '@/composables/useBranchRows';
import type { ConnectionLight } from '@/remote/controller';
import { projectActivity, useWorkspaceActivity, type Owner } from '@/remote/deviceDirectory';
import StatusLight from '@/remote/StatusLight.vue';
import { useTreeStore } from '@/stores';
import type { BranchNodeSummary, Project } from '@/types/api';
import DeviceTitle from './DeviceTitle.vue';
import SidebarTitle from './SidebarTitle.vue';

const props = defineProps<{ project: Project; owner?: Owner; connection?: ConnectionLight }>();
const workspace = props.owner ? undefined : useWorkspaceActivity();
const trees = useTreeStore(props.owner?.source.pinia);
const { state, showFlat, flatRows, visibleRoots } = useBranchRows(props.project.id, props.owner);
// Match the rows in BranchTree, including the root fallback while a flat page loads.
const displayed = computed(() => {
  const nodes = new Map<string, BranchNodeSummary>();
  if (!state.value?.open) return nodes;
  if (showFlat.value) {
    for (const row of flatRows.value) {
      if ('node' in row) nodes.set(row.node.id, row.node);
    }
    return nodes;
  }
  const stack = visibleRoots.value.map((tree) => tree.root);
  while (stack.length) {
    const node = stack.pop()!;
    if (nodes.has(node.id)) continue;
    nodes.set(node.id, node);
    if (props.owner ? props.owner.source.expanded.has(node.id) : trees.isExpanded(node.id)) {
      for (const child of trees.childrenMap[node.id] ?? []) stack.push(child);
    }
  }
  return nodes;
});
const activity = computed(() =>
  projectActivity(props.project, props.owner?.machine.activity ?? workspace?.value, displayed),
);
</script>

<template>
  <DeviceTitle
    v-if="owner"
    :title="project.title"
    :machine="owner.machine"
    :activity="activity"
    muted-host
  />
  <template v-else>
    <SidebarTitle>{{ project.title }}</SidebarTitle>
    <StatusLight :state="connection" :activity="activity" />
  </template>
</template>
