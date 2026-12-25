<script setup lang="ts" generic="T">
import { computed, ref, watch } from 'vue';
import { observeElementOffset, useVirtualizer } from '@tanstack/vue-virtual';

// 短列表自然展开。长差异折行后高度不一，行高只用于估算尚未挂载的行。
const props = defineProps<{ rows: T[]; height: number; variable?: boolean }>();
const viewport = ref<HTMLElement>();
const virtual = computed(() => props.rows.length > 80);
const list = useVirtualizer({
  get enabled() {
    return virtual.value;
  },
  get count() {
    return props.rows.length;
  },
  getScrollElement: () => viewport.value ?? null,
  estimateSize: () => props.height,
  overscan: 8,
  observeElementOffset(instance, update) {
    // 切到详情或其他选项卡后，滚动结束事件可能读到隐藏容器的 0。
    return observeElementOffset(instance, (offset, scrolling) => {
      const visible = instance.scrollElement?.clientHeight;
      update(visible ? offset : (instance.scrollOffset ?? 0), scrolling);
    });
  },
});
watch(
  () => props.rows,
  () => {
    if (props.variable) list.value.measure();
  },
);
const items = computed(() => list.value.getVirtualItems());
// KeepAlive 重新插入面板时可能清零 scrollTop，等对应列表再次可见再恢复。
watch(
  () => items.value.length > 0,
  (visible) => {
    if (visible && viewport.value) viewport.value.scrollTop = list.value.scrollOffset ?? 0;
  },
  { flush: 'post' },
);
// 换批时固定滚动区总高度，避免旧行卸载后浏览器提前截短滚动距离。
const layout = computed(() => ({
  height: list.value.getTotalSize() + 'px',
  paddingTop: (items.value[0]?.start ?? 0) + 'px',
}));
</script>

<template>
  <div ref="viewport" class="overflow-auto">
    <div v-if="virtual" class="[overflow-anchor:none]" :style="layout">
      <div
        v-for="item in items"
        :key="item.index"
        :ref="variable ? (el) => list.measureElement(el as Element | null) : undefined"
        :data-index="item.index"
      >
        <slot :row="rows[item.index]" />
      </div>
    </div>
    <template v-else>
      <slot v-for="(row, i) in rows" :key="i" :row="row" />
    </template>
  </div>
</template>
