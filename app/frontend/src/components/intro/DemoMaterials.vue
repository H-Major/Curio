<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';

import { computed } from 'vue';
import type { DemoFile } from './conversation';
import DemoFileInfo from './DemoFileInfo.vue';

const tr = useDisplayText();

const props = defineProps<{ files: DemoFile[] }>();
const groups = computed(() =>
  [
    { label: 'AI 生成', files: props.files.filter((file) => file.version) },
    { label: '本次添加', files: props.files.filter((file) => !file.version) },
  ].filter((group) => group.files.length),
);
</script>

<template>
  <p class="mb-4 flex items-center text-xs text-[var(--text-secondary)]">
    <slot name="title" />
    {{ files.length }} {{ tr('份可用') }}
  </p>
  <div v-if="files.length" class="space-y-4">
    <section v-for="group in groups" :key="group.label" class="space-y-1.5">
      <h3 class="text-[11px] font-semibold text-[var(--text-muted)]">
        {{ tr(group.label) }}（{{ group.files.length }}{{ tr('）') }}
      </h3>
      <ul class="space-y-1.5">
        <li v-for="file in group.files" :key="file.name + (file.version ?? '')" class="file-card">
          <DemoFileInfo :file="file" />
          <slot :file="file" />
        </li>
      </ul>
    </section>
  </div>
  <p v-else class="py-6 text-center text-[var(--text-muted)]">
    {{ tr('发送后，上传的附件和回答生成的文件会按版本保存在这里。') }}
  </p>
</template>
