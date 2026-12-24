<script setup lang="ts">
import { ref, watch } from 'vue';
import { Folder, FolderOpen, FileCode, ChevronDown, ChevronRight } from 'lucide-vue-next';
import ContentSkeleton from '@/components/ui/ContentSkeleton.vue';
import PulseDots from '@/components/ui/PulseDots.vue';
import { useLatestRead } from '@/composables/useLatestRead';
import { files, problem, type Listing } from '@/api/development';
import type { Project } from '@/types/api';

const props = defineProps<{ project: Project; path: string; current: string; version: number }>();
const emit = defineEmits<{ select: [path: string] }>();
const page = ref<Listing>();
const expanded = ref(new Set<string>());
const error = ref('');
const { reading, read } = useLatestRead();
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
function select(name: string, folder: boolean) {
  if (!folder) return emit('select', child(name));
  if (expanded.value.has(name)) expanded.value.delete(name);
  else expanded.value.add(name);
}
</script>

<template>
  <ul class="text-sm" :aria-busy="reading">
    <li v-for="{ name, folder } in page?.entries" :key="name">
      <button
        type="button"
        class="flex w-full items-center gap-1.5 rounded-md px-1 py-1.5 text-left hover:bg-[var(--bg-subtle)]"
        :title="name"
        :aria-expanded="folder ? expanded.has(name) : undefined"
        :class="{
          'bg-[var(--accent-primary-soft)] text-[var(--accent-primary)]': current === child(name),
        }"
        @click="select(name, folder)"
      >
        <component
          :is="expanded.has(name) ? ChevronDown : ChevronRight"
          class="shrink-0"
          :class="{ invisible: !folder }"
          :size="12"
        />
        <component
          :is="folder ? (expanded.has(name) ? FolderOpen : Folder) : FileCode"
          class="shrink-0"
          :size="15"
        />
        <span class="truncate">{{ name }}</span>
      </button>
      <FileTree
        v-if="expanded.has(name)"
        :project="project"
        :path="child(name)"
        :current="current"
        :version="version"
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
