<script setup lang="ts">
import { useRowOwner } from '@/remote/deviceDirectory';
const owner = useRowOwner();
import { useControls } from '@/remote/controller';
import DeviceTitle from './DeviceTitle.vue';
const directory = useControls()?.directory;
import { computed, inject } from 'vue';
import { useNavigation } from '@/composables/workspaceNavigation';
import { useBranchStore } from '@/stores';

const props = defineProps<{
  draft: ReturnType<ReturnType<typeof useBranchStore>['childRows']>[number];
  treeId: string;
  parentId: string;
  index?: number;
  depth?: number;
  flat?: 'project' | 'chat';
}>();
const paddingLeft = computed(() => {
  if (props.flat) return props.flat === 'chat' ? 'var(--row-pad)' : 'var(--row-title)';
  // 8px 草稿标记比会话图标列窄 10px，补齐后保持各层标题缩进。
  return `calc(var(--row-pad) + var(--project-indent, 0px) + ${10 + (props.depth ?? 0) * 16}px)`;
});
const branches = useBranchStore(owner?.source.pinia);
const navigation = useNavigation();
const actions = inject<{
  openChild: (tree: string, parent: string, id: string) => void;
} | null>('workspaceActions', null);
</script>

<template>
  <button
    :id="'draft-row-' + (owner ? owner.source.generation + '-' : '') + draft.key"
    type="button"
    data-testid="child-draft-row"
    :aria-current="
      draft.active &&
      !branches.activeSession &&
      (!owner || directory?.current.value === owner.machine.id)
        ? 'page'
        : undefined
    "
    :title="draft.hint"
    :style="{ paddingLeft }"
    class="flex w-full min-w-max items-center gap-2 rounded-full py-2 pr-3"
    :class="
      draft.active &&
      !branches.activeSession &&
      (!owner || directory?.current.value === owner.machine.id)
        ? 'bg-[var(--bg-sidebar-selected)] font-medium text-[var(--text-primary)]'
        : 'text-[var(--sidebar-node-text)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]'
    "
    @click="actions?.openChild(treeId, parentId, draft.id)"
  >
    <span
      v-if="!flat"
      class="h-2 w-2 rounded-full border border-dashed"
      :class="
        draft.active &&
        !branches.activeSession &&
        (!owner || directory?.current.value === owner.machine.id)
          ? 'border-[var(--text-secondary)]'
          : 'border-[var(--control-outline)]'
      "
    />
    <span
      v-if="navigation?.opening.value?.draft === draft.id"
      aria-label="正在打开"
      class="size-2 rounded-full bg-[var(--text-muted)] motion-safe:animate-pulse"
    />
    <DeviceTitle v-if="owner && flat === 'chat'" title="新建分支" :machine="owner.machine" />
    <template v-else>新建分支{{ index ? ' ' + index : '' }}</template>
    <span
      v-if="draft.hasContent"
      class="rounded bg-[var(--bg-subtle)] px-1.5 text-[13px] text-[var(--text-muted)]"
      >草稿</span
    >
    <span v-if="draft.error" class="text-[var(--status-warning)]">未保存</span>
  </button>
</template>
