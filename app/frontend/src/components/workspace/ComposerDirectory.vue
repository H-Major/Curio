<script setup lang="ts">
import { useControls } from '@/remote/controller';
import { useRightSidebar } from '@/composables/useRightSidebar';
import ComposerDirectoryButton from './ComposerDirectoryButton.vue';

defineProps<{ disabled?: boolean }>();
const remote = useControls();
const sidebar = useRightSidebar();
</script>

<template>
  <div
    v-if="remote?.directory?.enabled.value || sidebar?.project.value?.development"
    class="flex w-full min-w-0 flex-wrap-reverse items-center gap-x-2 gap-y-1"
  >
    <ComposerDirectoryButton
      v-if="sidebar?.project.value?.development"
      :project-title="sidebar.project.value.title"
      :path="sidebar.project.value.development.path"
      :disabled="disabled"
      @click="sidebar.showProjectFiles()"
    />
    <span
      v-if="remote?.directory?.enabled.value"
      class="ml-auto max-w-full truncate px-1 text-xs text-[var(--text-secondary)]"
      :title="remote.name()"
      >{{ remote.name() }}</span
    >
  </div>
</template>
