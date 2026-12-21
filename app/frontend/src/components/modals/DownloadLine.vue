<script setup lang="ts">
import Select from '@/components/ui/Select.vue';
import type { DownloadSource } from '@/types/versions';
defineProps<{ name: string; source: DownloadSource; disabled: boolean }>();
const emit = defineEmits<{ change: [value: DownloadSource] }>();
const lines = [
  { value: 'auto', label: '自动选择' },
  { value: 'domestic_first', label: '国内镜像优先' },
  { value: 'official', label: '官方源' },
];
</script>

<template>
  <label class="flex items-center gap-1.5">
    下载线路
    <Select
      :model-value="source"
      :options="lines"
      :disabled="disabled"
      :aria-label="name + ' 下载线路'"
      @update:model-value="emit('change', $event as DownloadSource)"
    />
  </label>
</template>
