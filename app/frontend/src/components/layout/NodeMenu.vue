<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue';
import { Pencil, Trash2, FolderInput, ArrowUp, ArrowDown } from 'lucide-vue-next';
import type { BranchNodeSummary } from '@/types/api';
import { useTreeStore } from '@/stores';
import { useCatalogActions } from '@/composables/useCatalogActions';
import { cn } from '@/lib/utils';
import { useSort } from '@/composables/useSort';
const props = defineProps<{ node: BranchNodeSummary; x: number; y: number; class?: string }>();
const emit = defineEmits<{
  rename: [node: BranchNodeSummary];
  delete: [node: BranchNodeSummary];
  close: [];
}>();
const actions = useCatalogActions(),
  trees = useTreeStore(),
  sort = useSort('trees');
const menu = ref<HTMLElement>();
const root = computed(() => !props.node.parent_branch_id);
const index = computed(() => trees.trees.findIndex((t) => t.id === props.node.tree_id));
function outside(event: Event) {
  if (!menu.value?.contains(event.target as Node)) emit('close');
}
function escape(event: KeyboardEvent) {
  if (event.key === 'Escape') {
    event.stopImmediatePropagation();
    emit('close');
  }
}
onMounted(() => {
  document.addEventListener('pointerdown', outside, true);
  document.addEventListener('keydown', escape, true);
  const el = menu.value!;
  el.style.left = Math.max(6, Math.min(props.x, innerWidth - el.offsetWidth - 6)) + 'px';
  el.style.top = Math.max(6, Math.min(props.y, innerHeight - el.offsetHeight - 6)) + 'px';
  el.querySelector('button')?.focus({ preventScroll: true });
});
onBeforeUnmount(() => {
  document.removeEventListener('pointerdown', outside, true);
  document.removeEventListener('keydown', escape, true);
});
</script>
<template>
  <div
    ref="menu"
    :class="cn('text-xs', props.class)"
    data-testid="panorama-context-menu"
    role="menu"
    class="fixed z-[75] max-h-[90vh] w-48 overflow-auto rounded-[var(--radius-md)] border border-[var(--border-default)] bg-[var(--bg-surface)] p-1 text-[var(--text-primary)] shadow-[var(--shadow-popover)] [&_button]:flex [&_button]:w-full [&_button]:items-center [&_button]:gap-2 [&_button]:rounded [&_button]:px-2.5 [&_button]:py-2 [&_button:hover]:bg-[var(--bg-subtle)] [&_button:disabled]:opacity-40"
    @mousedown.stop
    @click.stop="emit('close')"
  >
    <button role="menuitem" data-testid="panorama-ctx-rename" @click="emit('rename', node)">
      <Pencil :size="14" />{{ root ? '重命名对话树' : '重命名分支' }}
    </button>
    <template v-if="root">
      <button role="menuitem" @click="actions?.move(node)">
        <FolderInput :size="14" />移动到项目
      </button>
      <div class="flex border-b border-[var(--border-default)] pb-1">
        <button role="menuitem" :disabled="index <= 0" @click="sort.step(node.tree_id, -1)">
          <ArrowUp :size="14" />上移
        </button>
        <button
          role="menuitem"
          :disabled="index < 0 || index >= trees.trees.length - 1"
          @click="sort.step(node.tree_id, 1)"
        >
          <ArrowDown :size="14" />下移
        </button>
      </div>
    </template>
    <button
      role="menuitem"
      class="text-[var(--status-danger)]"
      data-testid="panorama-ctx-delete"
      @click="emit('delete', node)"
    >
      <Trash2 :size="14" />{{ root ? '删除整棵对话树' : '删除分支' }}
    </button>
  </div>
</template>
