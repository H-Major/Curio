<script setup lang="ts">
import { computed } from 'vue';

const props = defineProps<{ path: string; query: string }>();
const display = computed(() => {
  const name = props.path.replace(/\/$/, '');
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
  <span class="min-w-0 flex-1">
    <span class="block truncate"
      ><span v-for="(part, i) of display.name" :key="i" :class="{ 'font-bold': part.bold }">{{
        part.text
      }}</span></span
    >
    <small class="flex text-[var(--text-secondary)]" dir="ltr">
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
    </small>
  </span>
</template>
