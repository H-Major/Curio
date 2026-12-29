<script setup lang="ts">
import { inject } from 'vue';
import { useNavigation } from '@/composables/workspaceNavigation';
import { useBranchStore } from '@/stores';

defineProps<{
  draft: ReturnType<ReturnType<typeof useBranchStore>['childRows']>[number];
  treeId: string;
  parentId: string;
  index?: number;
  indent: number;
  flat?: boolean;
}>();
const branches = useBranchStore();
const navigation = useNavigation();
const actions = inject<{
  openChild: (tree: string, parent: string, id: string) => void;
} | null>('workspaceActions', null);
</script>

<template>
  <button
    :id="'draft-row-' + draft.key"
    type="button"
    data-testid="child-draft-row"
    :aria-current="draft.active && !branches.activeSession ? 'page' : undefined"
    :title="draft.hint"
    :style="{ paddingLeft: indent + 'px' }"
    class="flex w-full min-w-max items-center gap-2 rounded-[var(--radius-md)] py-2 pr-2"
    :class="
      draft.active && !branches.activeSession
        ? 'bg-[var(--bg-sidebar-selected)] font-medium text-[var(--text-primary)]'
        : 'text-[var(--sidebar-node-text)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]'
    "
    @click="actions?.openChild(treeId, parentId, draft.id)"
  >
    <span
      v-if="!flat"
      class="h-2 w-2 rounded-full border border-dashed"
      :class="draft.active && !branches.activeSession ? 'border-[var(--text-secondary)]' : 'border-[var(--accent-primary)]'"
    />
    <span
      v-if="navigation?.opening.value?.draft === draft.id"
      aria-label="正在打开"
      class="size-2 rounded-full bg-[var(--text-muted)] motion-safe:animate-pulse"
    />
    新建分支{{ index ? ' ' + index : '' }}
    <span
      v-if="draft.hasContent"
      class="rounded bg-[var(--bg-subtle)] px-1.5 text-[13px] text-[var(--text-muted)]"
      >草稿</span
    >
    <span v-if="draft.error" class="text-[var(--status-warning)]">未保存</span>
  </button>
</template>
