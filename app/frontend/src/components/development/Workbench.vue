<script setup lang="ts">
import { defineAsyncComponent, ref } from 'vue';
import { FolderTree, Terminal, GitBranch, FolderOpen } from 'lucide-vue-next';
import Dialog from '@/components/ui/Dialog.vue';
import ContentSkeleton from '@/components/ui/ContentSkeleton.vue';
import type { Project } from '@/types/api';
import ActionNotice from './ActionNotice.vue';
import PulseDots from '@/components/ui/PulseDots.vue';
import { bindDirectory, problem, type Notice } from '@/lib/development';

const props = defineProps<{ project: Project }>();
const emit = defineEmits<{ close: []; directory: [] }>();
const loading = { loadingComponent: ContentSkeleton, delay: 180 };
const panels = [
  {
    key: 'files',
    label: '文件',
    icon: FolderTree,
    component: defineAsyncComponent({ ...loading, loader: () => import('./SourceEditor.vue') }),
  },
  {
    key: 'terminal',
    label: '终端',
    icon: Terminal,
    component: defineAsyncComponent({ ...loading, loader: () => import('./TerminalPanel.vue') }),
  },
  {
    key: 'git',
    label: 'Git',
    icon: GitBranch,
    component: defineAsyncComponent({ ...loading, loader: () => import('./GitPanel.vue') }),
  },
];
const logsOnly = !props.project.development || props.project.state === 'archived';
const active = ref(logsOnly ? 'terminal' : 'files');
const dirty = ref(false),
  busy = ref(false),
  error = ref<Notice>();
function close() {
  if (!dirty.value || window.confirm('关闭后会丢失未保存的文件修改，确定关闭？')) emit('close');
}
async function worktree(path: string) {
  if (dirty.value || busy.value) return;
  busy.value = true;
  error.value = undefined;
  try {
    await bindDirectory(props.project, path);
    emit('close');
  } catch (e) {
    error.value = problem(e, '尚未确认切换结果，请核对项目的工作目录。');
  } finally {
    busy.value = false;
  }
}
</script>
<template>
  <Dialog
    open
    title="开发工具"
    max-width-class="max-w-6xl"
    class="max-sm:fixed max-sm:inset-0 max-sm:max-h-dvh max-sm:rounded-none"
    :prevent-close="busy"
    @close="close"
  >
    <template #header>
      <div class="min-w-0 flex-1">
        <div class="flex flex-wrap items-center gap-3">
          <h2 class="max-w-48 truncate font-semibold">{{ project.title }}</h2>
          <div class="flex gap-1 rounded-lg bg-[var(--bg-canvas)] p-0.5">
            <button
              v-for="item in panels.filter((p) => !logsOnly || p.key === 'terminal')"
              :key="item.key"
              class="flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-xs"
              :class="
                active === item.key
                  ? 'bg-[var(--bg-surface)] text-[var(--accent-primary)] shadow-sm'
                  : 'text-[var(--text-secondary)]'
              "
              :aria-pressed="active === item.key"
              @click="active = item.key"
            >
              <component :is="item.icon" :size="15" />{{ item.label }}
            </button>
          </div>
        </div>
        <button
          v-if="!logsOnly"
          class="mt-2 flex max-w-full items-center gap-2 text-xs text-[var(--text-secondary)] hover:underline"
          :title="project.development?.path"
          :disabled="dirty || busy"
          @click="emit('directory')"
        >
          <PulseDots v-if="busy" /><FolderOpen v-else :size="14" /><span class="truncate">{{
            project.development?.path
          }}</span>
        </button>
      </div>
    </template>
    <ActionNotice :notice="error" />
    <div class="h-[min(70dvh,50rem)] max-sm:h-[calc(100dvh-9rem)]">
      <KeepAlive>
        <component
          :is="panels.find((p) => p.key === active)?.component"
          :key="active"
          :project="project"
          :dirty="dirty"
          @dirty="dirty = $event"
          @worktree="worktree"
        />
      </KeepAlive>
    </div>
  </Dialog>
</template>
