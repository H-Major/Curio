<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';

import type { AnchorInput } from '@/types/api';
import SourceQuote from './SourceQuote.vue';

const tr = useDisplayText();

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
  <!-- 窄屏从底部开始排版，键盘压缩高度时优先露出输入区。 -->
  <div
    :data-testid="centered ? 'first-question-layout' : undefined"
    :data-sidebar-swipe="centered ? '' : undefined"
    :class="
      centered
        ? 'first-question-layout flex h-full min-h-0 flex-1 flex-col-reverse overflow-y-auto min-[960px]:flex-col min-[960px]:justify-center-safe min-[960px]:pb-[12dvh]'
        : 'contents'
    "
    @pointerdown.self="onPress"
    @click.self="centered && waitForTap && emit('finish-editing')"
  >
    <div
      v-if="centered"
      class="pointer-events-none my-auto shrink-0 max-[960px]:order-last min-[960px]:mt-0 min-[960px]:mb-8"
      :class="compact ? 'px-3.5' : 'px-4 sm:px-6'"
    >
      <div class="mx-auto w-full max-w-[var(--reading-max-width)]">
        <div class="relative">
          <h1
            class="first-question-heading text-center font-medium tracking-tight text-[var(--text-primary)]"
          >
            {{ tr('我们从哪里开始？') }}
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
/* 把水平方向留给侧栏，保留引文、输入区的原生纵滚和双指缩放。 */
[data-sidebar-swipe] {
  overflow-x: hidden;
  touch-action: pan-y pinch-zoom;
}
</style>
