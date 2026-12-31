<script setup lang="ts">
import { useControls } from '@/remote/controller';
import { useRightSidebar } from '@/composables/useRightSidebar';
import ComposerContext from './ComposerContext.vue';
import ComposerDirectoryButton from './ComposerDirectoryButton.vue';

defineProps<{ disabled?: boolean }>();
const remote = useControls();
const sidebar = useRightSidebar();
</script>

<template>
  <ComposerContext
    v-if="remote?.directory?.enabled.value || sidebar?.project.value?.development"
    :device-name="remote?.directory?.enabled.value ? remote.name() : undefined"
  >
    <ComposerDirectoryButton
      v-if="sidebar?.project.value?.development"
      :project-title="sidebar.project.value.title"
      :path="sidebar.project.value.development.path"
      :disabled="disabled"
      @click="sidebar.showProjectFiles()"
    />
  </ComposerContext>
</template>
