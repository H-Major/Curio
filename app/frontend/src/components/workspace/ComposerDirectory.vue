<script setup lang="ts">
import { useRightSidebar } from '@/composables/useRightSidebar';
import ComposerDirectoryButton from './ComposerDirectoryButton.vue';

defineProps<{ disabled?: boolean }>();
const sidebar = useRightSidebar();
</script>

<template>
  <ComposerDirectoryButton
    v-if="sidebar?.project.value?.development"
    :project-title="sidebar.project.value.title"
    :path="sidebar.project.value.development.path"
    :disabled="disabled"
    @click="sidebar.showProjectFiles()"
  />
</template>
