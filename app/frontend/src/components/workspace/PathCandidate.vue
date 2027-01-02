<script setup lang="ts">
import { computed } from 'vue';
import type { PathItem } from '@/lib/pathSpans';

const props = defineProps<{ item: PathItem; query: string }>();
const display = computed(() => {
  const name = props.item.path.replace(/\/$/, '');
  const split = name.lastIndexOf('/') + 1;
  const chars = Array.from(name);
  const start = Array.from(name.slice(0, split)).length;
  const query = Array.from(props.query.toLowerCase().replaceAll('\\', '/'));
  const matches = new Set<number>();
  function match(from: number) {
    matches.clear();
    let j = 0;
    for (let i = from; i < chars.length && j < query.length; i++) {
      if (chars[i].toLowerCase() === query[j]) {
        matches.add(i);
        j++;
      }
    }
    return j === query.length;
  }
  if (!match(start)) match(0);
  function parts(from: number, to: number) {
    const chunks: { text: string; bold: boolean }[] = [];
    for (let i = from; i < to; i++) {
      const last = chunks.at(-1);
      const bold = matches.has(i);
      if (last?.bold === bold) last.text += chars[i];
      else chunks.push({ text: chars[i], bold });
    }
    return chunks;
  }
  const middle = Math.ceil(start / 2);
  return { name: parts(start, chars.length), parent: parts(0, middle), tail: parts(middle, start) };
});
</script>

<template>
  <span class="flex min-w-0 flex-1 items-baseline" dir="ltr">
    <span class="flex min-w-0 overflow-hidden text-[var(--text-secondary)]">
      <template v-if="!display.parent.length">./</template>
      <span class="truncate"
        ><span v-for="(part, i) of display.parent" :key="i" :class="{ 'font-bold': part.bold }">{{
          part.text
        }}</span></span
      >
      <span class="truncate" dir="rtl"
        ><bdi dir="ltr"
          ><span v-for="(part, i) of display.tail" :key="i" :class="{ 'font-bold': part.bold }">{{
            part.text
          }}</span></bdi
        ></span
      >
    </span>
    <span class="flex min-w-0 max-w-full shrink-0 text-[var(--text-primary)]">
      <span class="truncate"
        ><span v-for="(part, i) of display.name" :key="i" :class="{ 'font-bold': part.bold }">{{
          part.text
        }}</span></span
      >
      <span v-if="item.kind === 'directory'" class="shrink-0">/</span>
    </span>
  </span>
</template>
