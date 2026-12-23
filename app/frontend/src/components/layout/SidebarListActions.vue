<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue';
import { pageSize, type SidebarList } from '@/engine/catalog';
import { useProjectStore } from '@/stores';
import type { Project } from '@/types/api';

const props = defineProps<{ project?: Project; state: SidebarList; count: number }>();
const projects = useProjectStore();
const more = ref<HTMLButtonElement>();
const less = ref<HTMLButtonElement>();
const showMore = computed(() => props.count > props.state.limit);
const showLess = computed(() => Math.min(props.count, props.state.limit) > pageSize);

watch([showMore, showLess], async () => {
  const active = document.activeElement;
  if (!active || (active !== more.value && active !== less.value)) return;
  await nextTick();
  if (active.isConnected) return;
  const headerId = props.project ? 'project-' + props.project.id : 'projects-heading';
  (more.value ?? less.value ?? document.getElementById(headerId))?.focus();
});
</script>

<template>
  <div
    v-if="showMore || showLess"
    class="flex h-9 items-center gap-4 pl-8 text-[13px] text-[var(--text-secondary)] [&_button]:h-full [&_button]:border-0 [&_button]:bg-transparent [&_button:hover]:text-[var(--text-primary)] [&_button:focus-visible]:outline-2"
  >
    <button
      v-if="showMore"
      ref="more"
      type="button"
      :aria-label="project ? '展开' + project.title + '的更多会话' : '展开更多项目'"
      @click="projects.resizeList(true, project?.id)"
    >
      展开更多
    </button>
    <button
      v-if="showLess"
      ref="less"
      type="button"
      :aria-label="project ? '收起' + project.title + '的会话' : '收起项目'"
      @click="projects.resizeList(false, project?.id)"
    >
      收起
    </button>
  </div>
</template>
