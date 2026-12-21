<script setup lang="ts">
import { ref, watch } from 'vue';
import { MoreHorizontal } from 'lucide-vue-next';
import { vNodeMenu } from '@/composables/nodeMenu';
import type { BranchNodeSummary } from '@/types/api';
import NodeMenu from './NodeMenu.vue';

const props = defineProps<{
  node?: BranchNodeSummary;
  active: boolean;
  label?: string;
}>();
const emit = defineEmits<{
  rename: [branch: BranchNodeSummary];
  delete: [branch: BranchNodeSummary];
}>();

const contextMenuPos = ref<{ x: number; y: number } | null>(null);
function openContextMenu(event: MouseEvent) {
  if (!props.node) return;
  event.preventDefault();
  contextMenuPos.value = { x: event.clientX, y: event.clientY };
}
function closeContextMenu() {
  contextMenuPos.value = null;
}
watch(() => props.node?.id, closeContextMenu);
</script>

<template>
  <div
    v-node-menu
    class="group flex h-9 min-w-min cursor-pointer items-center gap-1 rounded-[var(--radius-md)] pr-2 transition-colors duration-150"
    :class="
      active
        ? 'bg-[var(--accent-primary-soft)] font-medium text-[var(--text-primary)]'
        : 'text-[var(--sidebar-node-text)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]'
    "
    @contextmenu="openContextMenu"
  >
    <slot />
    <button
      v-if="node"
      type="button"
      class="shrink-0 rounded px-1 py-1 text-[var(--text-muted)] opacity-0 hover:bg-[var(--bg-surface)] group-focus-within:opacity-100 group-hover:opacity-100 [@media(pointer:coarse)]:opacity-100"
      :aria-label="(label ?? node.title) + ' 的更多操作'"
      @click.stop="openContextMenu"
    >
      <MoreHorizontal :size="17" />
    </button>
    <Teleport to="body">
      <NodeMenu
        v-if="node && contextMenuPos"
        :key="contextMenuPos.x + '-' + contextMenuPos.y"
        data-sidebar-region
        v-bind="contextMenuPos"
        class="text-sm [&_svg]:size-4"
        :node="node"
        @close="closeContextMenu"
        @rename="emit('rename', $event)"
        @delete="emit('delete', $event)"
      />
    </Teleport>
  </div>
</template>
