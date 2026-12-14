<script setup lang="ts">
import { computed } from 'vue';
import {
  File,
  FileCode2,
  FileImage,
  FileJson,
  FileSpreadsheet,
  FileText,
  Presentation,
} from 'lucide-vue-next';
import { classifyAttachmentCategory } from '@/engine/attachmentRules';
import { useSettingsStore } from '@/stores';

const props = withDefaults(
  defineProps<{
    extension: string;
    size?: number;
  }>(),
  {
    size: 15,
  },
);

const settingsStore = useSettingsStore();

const category = computed(() =>
  classifyAttachmentCategory(props.extension, settingsStore.filesCapability?.source_extensions ?? []),
);

const iconComponent = computed(() => {
  switch (category.value) {
    case 'image':
      return FileImage;
    case 'sheet':
      return FileSpreadsheet;
    case 'slide':
      return Presentation;
    case 'code':
      return FileCode2;
    case 'data':
      return FileJson;
    case 'pdf':
    case 'doc':
    case 'text':
      return FileText;
    default:
      return File;
  }
});

const colorClass = computed(() => {
  switch (category.value) {
    case 'image':
    case 'pdf':
      return 'text-[var(--accent-primary)]';
    case 'sheet':
      return 'text-[var(--status-success)]';
    case 'slide':
      return 'text-[var(--status-warning)]';
    case 'code':
    case 'data':
      return 'text-[var(--text-primary)]';
    default:
      return 'text-[var(--text-secondary)]';
  }
});
</script>

<template>
  <component
    :is="iconComponent"
    :size="size"
    :stroke-width="1.75"
    class="shrink-0"
    :class="colorClass"
    aria-hidden="true"
  />
</template>
