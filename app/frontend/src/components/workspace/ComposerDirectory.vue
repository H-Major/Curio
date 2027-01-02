<script setup lang="ts">
import { computed } from 'vue';
import { useControls } from '@/remote/controller';
import { useRightSidebar } from '@/composables/useRightSidebar';
import ComposerContext from './ComposerContext.vue';
import ComposerDirectoryButton from './ComposerDirectoryButton.vue';

defineProps<{ disabled?: boolean }>();
const remote = useControls();
const sidebar = useRightSidebar();
const boundProject = computed(() => sidebar?.boundProject.value);
</script>

<template>
  <ComposerContext
    v-if="remote?.directory?.enabled.value || boundProject?.development"
    :device-name="remote?.directory?.enabled.value ? remote.name() : undefined"
  >
    <ComposerDirectoryButton
      v-if="boundProject?.development"
      :project-title="boundProject.title"
      :path="boundProject.development.path"
      :disabled="disabled"
      @click="sidebar?.showProjectFiles()"
    />
  </ComposerContext>
</template>
