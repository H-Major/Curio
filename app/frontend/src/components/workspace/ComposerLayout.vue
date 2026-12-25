<script setup lang="ts">
import { computed, ref, watch } from 'vue';

const props = defineProps<{ text: string }>();
const lineProbe = ref<HTMLElement>();
const wraps = ref(false);
const stacked = computed(() => props.text.includes('\n') || wraps.value);

// 按两侧按钮之间的宽度测量，切到通栏后仍沿用同一标准。
watch(lineProbe, (el, _, cleanup) => {
  if (!el || typeof ResizeObserver === 'undefined') return;
  const observer = new ResizeObserver(() => {
    wraps.value = el.offsetHeight > parseFloat(getComputedStyle(el).lineHeight) + 1;
  });
  observer.observe(el);
  cleanup(() => observer.disconnect());
});
</script>

<template>
  <div class="composer-layout" :class="{ stacked: $slots.recording ? !!text : stacked }">
    <span
      ref="lineProbe"
      aria-hidden="true"
      class="composer-text line-probe"
      v-text="text.includes('\n') ? '' : text"
    />
    <slot />
    <div class="composer-footer">
      <div class="composer-left">
        <slot name="tools" />
      </div>
      <div v-if="$slots.recording" class="composer-recording pointer-events-none min-w-0 flex-1">
        <slot name="recording" />
      </div>
      <div
        data-testid="composer-right-actions"
        class="composer-right flex min-w-0 items-center justify-end gap-2"
      >
        <slot name="actions" />
      </div>
    </div>
  </div>
</template>

<style scoped>
.composer-layout {
  position: relative;
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  align-items: center;
  gap: 0.5rem;
}

.composer-text {
  font-size: var(--composer-font-size);
  line-height: 1.5;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.line-probe {
  position: absolute;
  inset: 0 0 auto;
  grid-column: 2 / 3;
  max-height: 2lh;
  overflow: hidden;
  visibility: hidden;
  pointer-events: none;
}

.stacked :slotted(.writing) {
  grid-column: 1 / -1;
  margin: 0.25rem 0.5rem 0;
}

.composer-footer {
  display: contents;
  /* 只放大输入区内的共用控件，保持设置页和重新生成菜单的字号。 */
  --text-xs: 13px;
  --text-xs--line-height: 1.4;
}

.composer-left {
  grid-column: 1;
}

.composer-recording {
  grid-column: 2;
}

.composer-right {
  grid-column: 3;
}

.composer-layout:not(.stacked) :is(.composer-left, .composer-recording, .composer-right) {
  grid-row: 1;
}

.composer-layout :slotted(.first-use) {
  grid-row: 1;
}

.composer-layout:has(.first-use) :slotted(.writing),
.composer-layout:not(.stacked):has(.first-use) :is(.composer-left, .composer-right) {
  grid-row: 2;
}

/* 侧栏加宽且分栏拖到极限时，优先保留完整的文字编辑行。 */
@container (width < 15rem) {
  .composer-layout {
    display: flex;
    flex-wrap: wrap;
  }

  .composer-layout :slotted(.writing) {
    order: -1;
    flex-basis: 100%;
    margin: 0.25rem 0.5rem 0;
  }

  .composer-layout :slotted(.first-use) {
    order: -2;
  }

  .composer-right {
    flex-wrap: wrap;
    margin-left: auto;
  }
}
</style>
