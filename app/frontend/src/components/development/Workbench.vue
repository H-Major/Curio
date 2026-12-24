<script setup lang="ts">
import { defineAsyncComponent, ref } from 'vue';
import { FolderOpen } from 'lucide-vue-next';
import ContentSkeleton from '@/components/ui/ContentSkeleton.vue';
import type { Project } from '@/types/api';
import type { RightTab } from '@/composables/useRightSidebar';
import { useCatalogActions } from '@/composables/useCatalogActions';
import ActionNotice from './ActionNotice.vue';
import PulseDots from '@/components/ui/PulseDots.vue';
import { bindDirectory, problem, type Notice } from '@/lib/development';

const props = defineProps<{
  project: Project;
  active: Exclude<RightTab, 'materials'>;
  dirty: boolean;
}>();
const emit = defineEmits<{ rebound: [] }>();
// 每次绑定都有独立的工具实例，迟到的回执仍只核对原目录。
const project = { ...props.project };
const actions = useCatalogActions();
const loading = { loadingComponent: ContentSkeleton, delay: 180 };
const panels = {
  files: defineAsyncComponent({ ...loading, loader: () => import('./SourceEditor.vue') }),
  terminal: defineAsyncComponent({ ...loading, loader: () => import('./TerminalPanel.vue') }),
  git: defineAsyncComponent({ ...loading, loader: () => import('./GitPanel.vue') }),
};
const busy = ref(false);
const error = ref<Notice>();
async function worktree(path: string) {
  if (props.dirty || busy.value) return;
  busy.value = true;
  error.value = undefined;
  try {
    await bindDirectory(project, path);
    emit('rebound');
  } catch (e) {
    error.value = problem(e, '尚未确认切换结果，请核对项目的工作目录。');
  } finally {
    busy.value = false;
  }
}
</script>
<template>
  <div class="flex h-full min-h-0 flex-col gap-2 p-3">
    <button
      v-if="project.development && project.state === 'active'"
      class="flex w-full items-center gap-2 text-xs text-[var(--text-secondary)] enabled:hover:underline"
      :title="project.development.path"
      :disabled="dirty || busy"
      @click="actions?.project('directory', project)"
    >
      <PulseDots v-if="busy" /><FolderOpen v-else :size="14" class="shrink-0" />
      <span dir="rtl" class="truncate text-left"
        ><bdi dir="ltr">{{ project.development.path }}</bdi></span
      >
    </button>
    <ActionNotice :notice="error" />
    <div class="min-h-0 flex-1">
      <KeepAlive>
        <component :is="panels[active]" :project="project" :dirty="dirty" @worktree="worktree" />
      </KeepAlive>
    </div>
  </div>
</template>
