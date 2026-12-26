<script setup lang="ts">
import { computed } from 'vue';
import { classifyAttachmentCategory } from '@/engine/attachmentRules';
import { useSettingsStore } from '@/stores';
import AttachmentGlyph from './AttachmentGlyph.vue';

const props = defineProps<{ extension: string; size?: number; badge?: boolean }>();
const settingsStore = useSettingsStore();
const category = computed(() =>
  classifyAttachmentCategory(
    props.extension,
    settingsStore.filesCapability?.source_extensions ?? [],
  ),
);
</script>

<template>
  <AttachmentGlyph :category="category" :size="size" :badge="badge" />
</template>
