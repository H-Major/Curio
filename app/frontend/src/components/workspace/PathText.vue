<script setup lang="ts">
import { computed } from 'vue';
import { offsets, type PathSpan } from '@/lib/pathSpans';

const props = defineProps<{ text: string; spans?: PathSpan[] }>();
const chunks = computed(() => {
  let from = 0;
  const parts = [];
  for (const { start, end } of offsets(props.text, props.spans)) {
    parts.push({ plain: props.text.slice(from, start), path: props.text.slice(start, end) });
    from = end;
  }
  return { parts, last: props.text.slice(from) };
});
</script>

<template>
  <template v-for="(part, i) of chunks.parts" :key="i"
    >{{ part.plain }}<span class="inline-path">{{ part.path }}</span></template
  >{{ chunks.last }}
</template>
<style scoped>
.inline-path {
  border-radius: 0.42em;
  background: rgb(128 128 128 / 19%);
  -webkit-box-decoration-break: clone;
  box-decoration-break: clone;
  overflow-wrap: anywhere;
}
.dark .inline-path {
  background: rgb(185 185 185 / 24%);
}
</style>
