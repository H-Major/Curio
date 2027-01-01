<script setup lang="ts">
import { useLayer } from '@/remote/controller';
const machineLayer=useLayer();
import { ref, watch } from 'vue';
import { MoreHorizontal } from 'lucide-vue-next';
import { vNodeMenu } from '@/composables/nodeMenu';
import type { BranchNodeSummary } from '@/types/api';
import NodeMenu from './NodeMenu.vue';

const props = defineProps<{
  node?: BranchNodeSummary;
  active: boolean;
  label?: string;
  todo?: boolean;
  savingTodo?: boolean;
}>();
const emit = defineEmits<{
  rename: [branch: BranchNodeSummary];
  delete: [branch: BranchNodeSummary, event: MouseEvent];
  setTodo: [todo: boolean];
}>();

const contextMenuPos = ref<{ x: number; y: number } | null>(null);
function openContextMenu(event: MouseEvent) {
  if (!props.node) return;
  event.preventDefault();
  const rect = (event.currentTarget as HTMLElement).getBoundingClientRect();
  contextMenuPos.value = { x: event.clientX || rect.left, y: event.clientY || rect.bottom };
}
function closeContextMenu() {
  contextMenuPos.value = null;
}
watch(() => props.node?.id, closeContextMenu);
</script>

<template>
  <div
    v-node-menu
    class="sidebar-row group flex h-9 min-w-min cursor-pointer items-center gap-1 rounded-full pr-1 transition-colors duration-150"
    :class="
      active
        ? 'bg-[var(--bg-sidebar-selected)] font-medium text-[var(--text-primary)]'
        : 'text-[var(--sidebar-node-text)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]'
    "
    @contextmenu="openContextMenu"
  >
    <slot />
    <button
      v-if="node"
      type="button"
      class="sidebar-action"
      :aria-label="(label ?? node.title) + ' 的更多操作'"
      aria-haspopup="menu"
      :aria-expanded="!!contextMenuPos"
      @click.stop="openContextMenu"
    >
      <MoreHorizontal :size="17" />
    </button>
    <Teleport :to="machineLayer">
      <NodeMenu
        v-if="node && contextMenuPos"
        :key="contextMenuPos.x + '-' + contextMenuPos.y"
        data-sidebar-region
        v-bind="contextMenuPos"
        class="text-sm [&_svg]:size-4"
        :node="node"
        :todo="todo"
        :saving-todo="savingTodo"
        @set-todo="emit('setTodo', $event)"
        @close="closeContextMenu"
        @rename="emit('rename', $event)"
        @delete="(node, event) => emit('delete', node, event)"
      />
    </Teleport>
  </div>
</template>
