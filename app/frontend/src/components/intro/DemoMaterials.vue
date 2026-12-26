<script setup lang="ts">
import type { DemoFile } from './conversation';
import DemoFileInfo from './DemoFileInfo.vue';

defineProps<{ files: DemoFile[] }>();
</script>

<template>
  <p class="mb-4 flex items-center text-xs text-[var(--text-secondary)]">
    <slot name="title" />
    {{ files.length }} 份可用
  </p>
  <ul v-if="files.length" class="space-y-2">
    <li v-for="file in files" :key="file.name + (file.version ?? '')" class="file-card">
      <DemoFileInfo :file="file" with-source />
      <slot :file="file" />
    </li>
  </ul>
  <p v-else class="py-6 text-center text-[var(--text-muted)]">
    发送后，上传的附件和回答生成的文件会按版本保存在这里。
  </p>
</template>
