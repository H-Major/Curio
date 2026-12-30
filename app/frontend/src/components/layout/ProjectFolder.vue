<script setup lang="ts">
import { computed } from 'vue';
import { Folder, FolderCode, FolderOpen } from 'lucide-vue-next';
import { folderColor } from '@/lib/accentTheme';
import type { Project } from '@/types/api';

const props = defineProps<{ project: Project; open?: boolean; size?: number }>();
const colors = computed(() => folderColor(props.project.icon_color));
</script>

<template>
  <component
    :is="project.development ? FolderCode : open ? FolderOpen : Folder"
    :size="size ?? 18"
    :stroke-width="1.7"
    :style="colors"
    class="project-folder shrink-0"
    aria-hidden="true"
  />
</template>

<style scoped>
.project-folder {
  color: var(--folder-light, currentColor);
}
.dark .project-folder {
  color: var(--folder-dark, currentColor);
}
</style>
