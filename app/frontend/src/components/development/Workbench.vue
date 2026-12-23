<script setup lang="ts">
import { defineAsyncComponent, ref } from 'vue';
import { FolderTree, Terminal, GitBranch, FolderOpen } from 'lucide-vue-next';
import Dialog from '@/components/ui/Dialog.vue';
import type { Project } from '@/types/api';
import { bindDirectory, problem } from '@/api/development';

const props = defineProps<{ project: Project }>();
const emit = defineEmits<{ close: []; directory: [] }>();
const panels = [
  {
    key: 'files',
    label: '文件',
    icon: FolderTree,
    component: defineAsyncComponent(() => import('./SourceEditor.vue')),
  },
  {
    key: 'terminal',
    label: '终端',
    icon: Terminal,
    component: defineAsyncComponent(() => import('./TerminalPanel.vue')),
  },
  {
    key: 'git',
    label: 'Git',
    icon: GitBranch,
    component: defineAsyncComponent(() => import('./GitPanel.vue')),
  },
];
const logsOnly = !props.project.development || props.project.state === 'archived';
const active = ref(logsOnly ? 'terminal' : 'files');
const dirty = ref(false),
  busy = ref(false),
  error = ref('');
function close() {
  if (!dirty.value || window.confirm('关闭后会丢失未保存的文件修改，确定关闭？')) emit('close');
}
async function worktree(path: string) {
  if (dirty.value || busy.value) return;
  busy.value = true;
  error.value = '';
  try {
    await bindDirectory(props.project, path);
    emit('close');
  } catch (e) {
    error.value = problem(e);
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
          :disabled="dirty"
          @click="emit('directory')"
        >
          <FolderOpen :size="14" /><span class="truncate">{{ project.development?.path }}</span>
        </button>
      </div>
    </template>
    <p v-if="error" role="alert" class="text-sm text-[var(--status-danger)]">{{ error }}</p>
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
