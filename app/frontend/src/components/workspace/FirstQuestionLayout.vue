<script setup lang="ts">
import type { AnchorInput } from '@/types/api';
import SourceQuote from './SourceQuote.vue';

const props = withDefaults(
  defineProps<{
    centered?: boolean;
    compact?: boolean;
    anchor?: AnchorInput;
  }>(),
  { centered: true, compact: false, anchor: undefined },
);
const emit = defineEmits<{ 'finish-editing': [] }>();
let waitForTap = false;
function onPress(event: PointerEvent) {
  // 触屏按下时仍可能开始侧滑或滚动，等浏览器确认点按后再收起输入区。
  waitForTap = event.pointerType === 'touch';
  if (props.centered && !waitForTap) emit('finish-editing');
}
</script>

<template>
  <!-- 发送前后保留同一份输入区，避免打断焦点和输入法。 -->
  <div
    :data-testid="centered ? 'first-question-layout' : undefined"
    :data-sidebar-swipe="centered ? '' : undefined"
    :class="
      centered
        ? 'flex h-full min-h-0 flex-1 flex-col justify-center-safe overflow-y-auto pb-[12dvh]'
        : 'contents'
    "
    @pointerdown.self="onPress"
    @click.self="centered && waitForTap && emit('finish-editing')"
  >
    <div
      v-if="centered"
      class="pointer-events-none mb-8 shrink-0"
      :class="compact ? 'px-3.5' : 'px-4 sm:px-6'"
    >
      <div class="mx-auto w-full max-w-[var(--reading-max-width)]">
        <div class="relative">
          <h1
            class="text-center text-2xl font-medium tracking-tight text-[var(--text-primary)] sm:text-[28px] sm:leading-9"
          >
            想聊点什么？
          </h1>
          <div
            v-if="$slots.action"
            class="pointer-events-auto absolute top-1/2 right-0 -translate-y-1/2"
          >
            <slot name="action" />
          </div>
        </div>
        <SourceQuote
          v-if="anchor"
          :anchor="anchor"
          class="pointer-events-auto mt-4 max-h-[18dvh] overflow-y-auto"
        />
      </div>
    </div>
    <slot />
  </div>
</template>

<style scoped>
/* 首问留白只需纵向滚动。触摸开始前就把水平方向留给侧栏。 */
[data-sidebar-swipe] {
  overflow-x: hidden;
  touch-action: pan-y pinch-zoom;
}
</style>
