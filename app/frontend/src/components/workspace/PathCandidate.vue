<script setup lang="ts">
import { computed } from 'vue';
import type { PathItem } from '@/lib/pathSpans';

const props = defineProps<{ item: PathItem }>();
const display = computed(() => {
  const path = props.item.path.replace(/\/$/, '');
  const split = path.lastIndexOf('/') + 1;
  const parent = Array.from(path.slice(0, split) || './');
  const middle = Math.ceil(parent.length / 2);
  return {
    parent: parent.slice(0, middle).join(''),
    tail: parent.slice(middle).join(''),
    name: path.slice(split),
  };
});
</script>

<template>
  <span class="flex min-w-0 flex-1 items-baseline font-normal text-[var(--text-primary)]" dir="ltr">
    <span class="flex min-w-0 overflow-hidden opacity-80">
      <span class="truncate">{{ display.parent }}</span>
      <span class="truncate" dir="rtl"><bdi dir="ltr">{{ display.tail }}</bdi></span>
    </span>
    <span class="flex min-w-0 max-w-full shrink-0">
      <span class="truncate">{{ display.name }}</span>
      <span v-if="item.kind === 'directory'" class="shrink-0">/</span>
    </span>
  </span>
</template>
