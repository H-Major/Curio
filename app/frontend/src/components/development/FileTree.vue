<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue';
import { Folder, FolderOpen, FileCode, ChevronRight } from 'lucide-vue-next';
import ContentSkeleton from '@/components/ui/ContentSkeleton.vue';
import PulseDots from '@/components/ui/PulseDots.vue';
import { useLatestRead } from '@/composables/useLatestRead';
import {
  resolveGitTreeEntry,
  type GitEntryDecoration,
  type GitTone,
  type GitTreeIndex,
} from '@/engine/gitPanel';
import { useDevelopment,problem, type Listing} from '@/lib/development';
const {files} = useDevelopment();
import type { Project } from '@/types/api';

const props = defineProps<{
  project: Project;
  path: string;
  current: string;
  version: number;
  gitTree?: GitTreeIndex;
  folders?: string[];
}>();
const emit = defineEmits<{ select: [path: string] }>();
const page = ref<Listing>();
const folders = props.folders ?? reactive<string[]>([]);
const expanded = computed(() => new Set(folders));
const error = ref('');
const { reading, read } = useLatestRead();
const toneClasses: Record<GitTone, string> = {
  danger: 'text-[var(--status-danger)]',
  warning: 'text-[var(--status-warning)]',
  accent: 'text-[var(--accent-primary)]',
  success: 'text-[var(--status-success)]',
  muted: 'text-[var(--text-muted)]',
};
async function list(refresh = false) {
  error.value = '';
  const offset = refresh ? 0 : (page.value?.next_offset ?? 0);
  try {
    const response = await read((signal) =>
      files<Listing>(props.project, 'list', { path: props.path, offset }, signal),
    );
    if (!response) return;
    page.value =
      offset && page.value
        ? { ...response, entries: [...page.value.entries, ...response.entries] }
        : response;
  } catch (e) {
    error.value = problem(e).message;
  }
}
watch(
  () => props.version,
  () => list(true),
  { immediate: true },
);
function child(name: string) {
  return props.path ? props.path + '/' + name : name;
}
function statusOf(name: string, folder: boolean): GitEntryDecoration | undefined {
  return resolveGitTreeEntry(props.gitTree, child(name), folder);
}
function select(name: string, folder: boolean) {
  if (!folder) return emit('select', child(name));
  const path = child(name);
  const index = folders.indexOf(path);
  if (index >= 0) folders.splice(index, 1);
  else folders.push(path);
}
</script>

<template>
  <ul class="text-sm" :aria-busy="reading">
    <li v-for="{ name, folder } in page?.entries" :key="name">
      <button
        type="button"
        class="flex w-full cursor-pointer items-center gap-1.5 rounded-[var(--radius-sm)] px-1 py-1.5 text-left transition-colors hover:bg-[var(--bg-subtle)]"
        :title="statusOf(name, folder) ? `${name} · ${statusOf(name, folder)!.label}` : name"
        :aria-label="
          statusOf(name, folder) ? `${name}，${statusOf(name, folder)!.label}` : undefined
        "
        :aria-expanded="folder ? expanded.has(child(name)) : undefined"
        :class="[
          current === child(name) &&
            (statusOf(name, folder)
              ? 'bg-[var(--accent-primary-soft)] font-medium'
              : 'bg-[var(--accent-primary-soft)] text-[var(--accent-primary)]'),
          statusOf(name, folder)?.tone === 'muted' && 'text-[var(--text-muted)]',
        ]"
        @click="select(name, folder)"
      >
        <ChevronRight
          class="shrink-0 transition-transform duration-150 ease-[var(--ease-standard)]"
          :class="{ invisible: !folder, 'rotate-90': expanded.has(child(name)) }"
          :size="12"
          :stroke-width="1.75"
        />
        <component
          :is="folder ? (expanded.has(child(name)) ? FolderOpen : Folder) : FileCode"
          class="shrink-0"
          :size="15"
          :stroke-width="1.75"
        />
        <span
          class="min-w-0 flex-1 truncate"
          :class="
            statusOf(name, folder) && statusOf(name, folder)!.tone !== 'muted'
              ? toneClasses[statusOf(name, folder)!.tone]
              : undefined
          "
          >{{ name }}</span
        >
        <span
          v-if="!folder && statusOf(name, folder)?.code"
          class="shrink-0 font-mono text-[11px] font-semibold"
          :class="toneClasses[statusOf(name, folder)!.tone]"
          aria-hidden="true"
          >{{ statusOf(name, folder)!.code }}</span
        >
      </button>
      <FileTree
        v-if="folder && expanded.has(child(name))"
        :project="project"
        :path="child(name)"
        :folders="folders"
        :current="current"
        :version="version"
        :git-tree="gitTree"
        class="ml-2.5 border-l border-[var(--border-default)] pl-1"
        @select="emit('select', $event)"
      />
    </li>
    <li
      v-if="reading"
      role="status"
      aria-label="正在读取文件列表"
      class="p-2 text-[var(--text-secondary)]"
    >
      <PulseDots v-if="page" />
      <ContentSkeleton v-else />
    </li>
    <li v-else-if="error" class="p-1 text-xs text-[var(--status-danger)]">
      {{ error }} <button class="underline" @click="list()">重新打开</button>
    </li>
    <li v-else-if="page?.next_offset">
      <button class="p-2 text-xs" @click="list()">显示更多</button>
    </li>
    <li v-else-if="!page?.entries.length" class="p-2 text-xs text-[var(--text-secondary)]">
      空目录
    </li>
  </ul>
</template>
