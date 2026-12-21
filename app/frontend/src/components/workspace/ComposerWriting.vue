<script setup lang="ts">
import ContentSkeleton from '@/components/ui/ContentSkeleton.vue';
import { computed, ref } from 'vue';
import Textarea from '@/components/ui/Textarea.vue';
const draft = defineModel<string>({ required: true });
defineProps<{
  expanded?: boolean;
  disabled?: boolean;
  readonly?: boolean;
  loading?: boolean;
  placeholder?: string;
}>();
const emit = defineEmits<{ keydown: [event: KeyboardEvent] }>();
const input = ref<InstanceType<typeof Textarea>>();
const focused = ref(false);
defineExpose({ el: computed(() => input.value?.el), focus: () => input.value?.focus() });
</script>

<template>
  <div class="composer-text writing" :data-value="draft">
    <ContentSkeleton
      v-if="loading && !draft"
      shape="line"
      class="absolute top-1/2 w-24 max-w-full -translate-y-1/2"
    />
    <Textarea
      ref="input"
      :aria-busy="loading"
      v-model="draft"
      :rows="1"
      :disabled="disabled"
      :readonly="readonly"
      :placeholder="!focused && !expanded ? (placeholder ?? '输入你的问题…') : ''"
      aria-label="输入问题"
      class="composer-text min-w-0 overflow-y-auto rounded-none border-0 bg-transparent p-0 shadow-none focus:border-0"
      @focus="focused = true"
      @blur="focused = false"
      @keydown="emit('keydown', $event)"
    />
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
  max-height: clamp(1lh, 36dvh, 6lh);
  overflow: hidden;
}

/* 镜像按真实字体、字宽与换行撑高，末尾换行也占一行。保留原生文字区的光标和滚动。 */
.writing::after {
  content: attr(data-value) '\200b';
  visibility: hidden;
}

.writing :deep(textarea) {
  position: absolute;
  inset: 0;
  height: 100%;
  overscroll-behavior: contain;
}

.writing :deep(textarea)::placeholder {
  font-size: 16px;
  color: var(--text-muted);
  opacity: 1;
  white-space: nowrap;
  text-overflow: ellipsis;
}
</style>
