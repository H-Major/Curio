<script setup lang="ts">
import ContentSkeleton from '@/components/ui/ContentSkeleton.vue';
import { computed, ref } from 'vue';
import Textarea from '@/components/ui/Textarea.vue';
import { useSidebarLayout } from '@/composables/useSidebarLayout';

const draft = defineModel<string>({ required: true });
defineProps<{
  disabled?: boolean;
  readonly?: boolean;
  loading?: boolean;
  placeholder?: string;
  label?: string;
}>();
const emit = defineEmits<{ keydown: [event: KeyboardEvent] }>();
const input = ref<InstanceType<typeof Textarea>>();
const focused = ref(false);
const { isMobile } = useSidebarLayout();
defineExpose({ el: computed(() => input.value?.el), focus: () => input.value?.focus() });
</script>

<template>
  <div class="composer-text writing">
    <!-- WebKit 可能沿用 attr() 的旧值。直接排版草稿，零宽空格让末尾换行也占一行。 -->
    <span aria-hidden="true" class="invisible" v-text="draft + '\u200b'" />
    <ContentSkeleton
      v-if="loading && !draft"
      shape="line"
      class="absolute top-1/2 w-24 max-w-full -translate-y-1/2"
    />
    <Textarea
      ref="input"
      v-model="draft"
      :aria-busy="loading"
      :rows="1"
      :enterkeyhint="isMobile ? 'enter' : undefined"
      :disabled="disabled"
      :readonly="readonly"
      :placeholder="!focused ? (placeholder ?? '输入你的问题…') : ''"
      :aria-label="label ?? '输入问题'"
      class="composer-text min-w-0 overflow-y-auto rounded-none border-0 bg-transparent p-0 shadow-none focus:border-0"
      @focus="focused = true"
      @blur="focused = false"
      @keydown="!isMobile && emit('keydown', $event)"
    />
    <slot v-if="!draft && !focused && !disabled && !readonly" name="emptyTouch" />
  </div>
</template>

<style scoped>
.composer-text {
  font-size: var(--composer-font-size);
  line-height: 1.5;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.writing {
  position: relative;
  grid-area: 1 / 2;
  min-width: 0;
  min-height: 1lh;
  max-height: clamp(
    1lh,
    calc(var(--keyboard-viewport-height, 100dvh) * 0.36),
    var(--composer-text-limit, 6lh)
  );
  overflow: hidden;
}

.writing :deep(textarea) {
  position: absolute;
  inset: 0;
  height: 100%;
  overscroll-behavior: contain;
}

/* 触屏滚动不占文字宽度，避免换行时滚动条挤出额外一行。 */
@media (pointer: coarse) {
  .writing :deep(textarea) {
    scrollbar-width: none;
  }

  .writing :deep(textarea::-webkit-scrollbar) {
    display: none;
  }
}

.writing :deep(textarea)::placeholder {
  font-size: 16px;
  color: var(--text-muted);
  opacity: 1;
  white-space: nowrap;
  text-overflow: ellipsis;
}
</style>
