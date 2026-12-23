<script setup lang="ts">
import { onMounted, ref } from 'vue';
import { Folder, FolderOpen, FileCode, ChevronDown, ChevronRight } from 'lucide-vue-next';
import { files, problem, type Listing } from '@/api/development';
import type { Project } from '@/types/api';

const props = defineProps<{ project: Project; path: string; current: string }>();
const emit = defineEmits<{ select: [path: string] }>();
const page = ref<Listing>();
const expanded = ref(new Set<string>());
const error = ref('');
const loading = ref(false);
async function list() {
  loading.value = true;
  error.value = '';
  try {
    const response = await files<Listing>(props.project, 'list', {
      path: props.path,
      offset: page.value?.next_offset ?? 0,
    });
    page.value = { ...response, entries: [...(page.value?.entries ?? []), ...response.entries] };
  } catch (e) {
    error.value = problem(e);
  } finally {
    loading.value = false;
  }
}
onMounted(list);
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
  <ul class="text-sm">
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
        class="ml-2.5 border-l border-[var(--border-default)] pl-1"
        @select="emit('select', $event)"
      />
    </li>
    <li v-if="loading" class="p-2 text-xs text-[var(--text-secondary)]">正在读取…</li>
    <li v-else-if="error" class="p-1 text-xs text-[var(--status-danger)]">
      {{ error }} <button class="underline" @click="list">重新打开</button>
    </li>
    <li v-else-if="page?.next_offset">
      <button class="p-2 text-xs" @click="list">显示更多</button>
    </li>
    <li v-else-if="!page?.entries.length" class="p-2 text-xs text-[var(--text-secondary)]">
      空目录
    </li>
  </ul>
</template>
