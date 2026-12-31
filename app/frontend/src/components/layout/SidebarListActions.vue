<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue';
import { CHATS, pageSize, type SidebarList } from '@/engine/catalog';
import { useProjectStore } from '@/stores';
import type { Project } from '@/types/api';

const props = defineProps<{
  project?: Project;
  chats?: boolean;
  state: SidebarList;
  count: number;
  headerId?: string;
  resize?: (more: boolean) => void;
}>();
const projects = useProjectStore();
const group = computed(() => (props.chats ? CHATS : props.project?.id));
const more = ref<HTMLButtonElement>();
const less = ref<HTMLButtonElement>();
const showMore = computed(() => props.count > props.state.limit);
const showLess = computed(() => Math.min(props.count, props.state.limit) > pageSize(group.value));

watch([showMore, showLess], async () => {
  const active = document.activeElement;
  if (!active || (active !== more.value && active !== less.value)) return;
  await nextTick();
  if (active.isConnected) return;
  const headerId = props.chats
    ? 'chats-heading'
    : props.project
      ? 'project-' + props.project.id
      : 'projects-heading';
  (more.value ?? less.value ?? document.getElementById(props.headerId ?? headerId))?.focus();
});
</script>

<template>
  <div
    v-if="showMore || showLess"
    class="sidebar-list-actions flex h-9 items-center gap-4 text-[13px] text-[var(--text-secondary)] [&_button]:h-full [&_button]:border-0 [&_button]:bg-transparent [&_button:hover]:text-[var(--text-primary)] [&_button:focus-visible]:outline-2"
    :class="chats ? 'pl-[var(--row-pad)]' : 'pl-[var(--row-title)]'"
  >
    <button
      v-if="showMore"
      ref="more"
      type="button"
      :aria-label="
        chats ? '展开更多聊天' : project ? '展开' + project.title + '的更多会话' : '展开更多项目'
      "
      @click="resize ? resize(true) : projects.resizeList(true, group)"
    >
      展开更多
    </button>
    <button
      v-if="showLess"
      ref="less"
      type="button"
      :aria-label="chats ? '收起聊天' : project ? '收起' + project.title + '的会话' : '收起项目'"
      @click="resize ? resize(false) : projects.resizeList(false, group)"
    >
      收起
    </button>
  </div>
</template>
