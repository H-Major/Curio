<script setup lang="ts">
import { useRowOwner } from '@/remote/deviceDirectory';
const owner = useRowOwner();
import { nextTick, ref } from 'vue';
import { ChevronRight, FolderInput } from 'lucide-vue-next';
import { useCatalogActions } from '@/composables/useCatalogActions';
import { useProjectStore } from '@/stores';
import type { TreeSummary } from '@/types/api';
import ProjectFolder from './ProjectFolder.vue';
import SidebarTitle from './SidebarTitle.vue';

defineProps<{ chat: TreeSummary }>();
const projects = useProjectStore(owner?.source.pinia);
const actions = useCatalogActions();
const trigger = ref<HTMLButtonElement>();
const panel = ref<HTMLElement>();
const open = ref(false);

async function show(focus = false) {
  open.value = true;
  await nextTick();
  const el = panel.value;
  if (!el || !trigger.value) return;
  const row = trigger.value.getBoundingClientRect();
  const maxLeft = innerWidth - el.offsetWidth - 6;
  const maxTop = innerHeight - el.offsetHeight - 6;
  // Overlap the trigger edge slightly so the pointer never crosses a gap.
  const left = row.right <= maxLeft ? row.right - 1 : row.left - el.offsetWidth + 1;
  el.style.left = Math.max(6, Math.min(maxLeft, left)) + 'px';
  el.style.top = Math.max(6, Math.min(maxTop, row.top - 4)) + 'px';
  if (focus) el.querySelector('button')?.focus({ preventScroll: true });
}
function back() {
  open.value = false;
  trigger.value?.focus({ preventScroll: true });
}
function leave(event: PointerEvent) {
  // A tap synthesizes mouseleave immediately after click. Only a real
  // pointer leaving the hover menu should dismiss it.
  if (event.pointerType === 'mouse') open.value = false;
}
</script>

<template>
  <div @pointerleave="leave" @keydown.left.prevent="back">
    <button
      ref="trigger"
      type="button"
      role="menuitem"
      aria-haspopup="menu"
      :aria-expanded="open"
      @mouseenter="show()"
      @click.stop="show(true)"
      @keydown.right.prevent="show(true)"
    >
      <FolderInput :size="15" />移至项目<ChevronRight class="ml-auto" :size="14" />
    </button>
    <div
      v-if="open"
      ref="panel"
      role="menu"
      aria-label="移至项目"
      class="fixed z-10 max-h-[min(22rem,80vh)] w-48 max-w-[calc(100vw-12px)] overflow-y-auto rounded-[var(--radius-md)] border border-[var(--border-default)] bg-[var(--bg-surface)] p-1 shadow-[var(--shadow-popover)]"
    >
      <button
        v-for="project in projects.projects"
        :key="project.id"
        type="button"
        role="menuitem"
        :title="project.title"
        @click="actions?.moveChat(chat, project.id)"
      >
        <ProjectFolder :project="project" :size="15" /><SidebarTitle>{{
          project.title
        }}</SidebarTitle>
      </button>
    </div>
  </div>
</template>
