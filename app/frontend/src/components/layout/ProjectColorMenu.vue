<script setup lang="ts">
import { Check, ChevronLeft, Shuffle } from 'lucide-vue-next';
import { contrastRatio } from '@/lib/accentTheme';

defineProps<{ color: string }>();
const emit = defineEmits<{ back: []; select: [color: string] }>();
const swatches = [
  ['朱红', '#DF4444'],
  ['橘橙', '#EC7627'],
  ['琥珀', '#D99A12'],
  ['草绿', '#77A531'],
  ['松绿', '#229A68'],
  ['青碧', '#08949C'],
  ['湖蓝', '#179BD3'],
  ['宝蓝', '#4078E5'],
  ['靛紫', '#6761D8'],
  ['紫罗兰', '#A452CF'],
  ['玫红', '#D74A89'],
  ['陶棕', '#A47355'],
];

function custom(event: Event) {
  emit('select', (event.target as HTMLInputElement).value.toUpperCase());
}
</script>

<template>
  <div @click.stop @keydown.left.stop.prevent="emit('back')">
    <button type="button" role="menuitem" aria-label="返回项目菜单" @click="emit('back')">
      <ChevronLeft :size="16" />图标颜色
    </button>
    <div class="grid grid-cols-6 py-1">
      <button
        v-for="[name, hex] in swatches"
        :key="hex"
        type="button"
        role="menuitemradio"
        class="swatch justify-center"
        :aria-label="name"
        :title="name"
        :aria-checked="color === hex"
        @click="emit('select', hex)"
      >
        <span
          class="grid size-5 shrink-0 place-items-center rounded-full"
          :style="{
            backgroundColor: hex,
            color: contrastRatio(hex, '#FFFFFF') >= 3 ? 'white' : 'black',
          }"
        >
          <Check v-if="color === hex" :size="14" :stroke-width="3" />
        </span>
      </button>
    </div>
    <div class="my-1 h-px bg-[var(--border-default)]" />
    <label
      class="relative flex items-center gap-2 rounded-[var(--radius-sm)] px-2.5 py-2 hover:bg-[var(--bg-subtle)] focus-within:outline"
    >
      <span
        class="size-4 rounded-full border border-[var(--border-default)]"
        :style="{ backgroundColor: color }"
      />
      自定义颜色
      <input
        type="color"
        aria-label="自定义颜色"
        class="absolute inset-0 size-full cursor-pointer opacity-0"
        :value="color"
        @change="custom"
      />
    </label>
    <button type="button" role="menuitem" @click="emit('select', 'random')">
      <Shuffle :size="16" />随机换一个
    </button>
  </div>
</template>

<style scoped>
button.swatch {
  padding-inline: 0;
}
</style>
