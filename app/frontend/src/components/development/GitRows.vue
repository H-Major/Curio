<script setup lang="ts" generic="T">
import { computed, ref, watch } from 'vue';

// 短列表按内容自然展开，长列表只保留可见行及上下缓冲区。
const props = defineProps<{ rows: T[]; height: number }>();
const viewport = ref<HTMLElement>();
const top = ref(0);
const visible = ref(480);
const virtual = computed(() => props.rows.length > 80);
const start = computed(() =>
  virtual.value
    ? Math.max(0, Math.min(Math.floor(top.value / props.height), props.rows.length - 1) - 8)
    : 0,
);
const end = computed(() =>
  virtual.value
    ? Math.min(props.rows.length, start.value + Math.ceil(visible.value / props.height) + 17)
    : props.rows.length,
);
watch([viewport, virtual], ([el, long], _, cleanup) => {
  if (!el || !long || typeof ResizeObserver === 'undefined') return;
  const observer = new ResizeObserver(() => {
    if (el.clientHeight) visible.value = el.clientHeight;
  });
  observer.observe(el);
  cleanup(() => observer.disconnect());
});
</script>

<template>
  <div ref="viewport" class="overflow-auto" @scroll="top = viewport!.scrollTop">
    <div
      :style="{
        paddingTop: start * height + 'px',
        paddingBottom: (rows.length - end) * height + 'px',
      }"
    >
      <slot v-for="(row, i) in rows.slice(start, end)" :key="start + i" :row="row" />
    </div>
  </div>
</template>
