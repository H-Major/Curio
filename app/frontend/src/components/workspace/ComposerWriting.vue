<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';
const tr = useDisplayText();
import ContentSkeleton from '@/components/ui/ContentSkeleton.vue';
import { computed, ref, watch, nextTick } from 'vue';
import { usePathEditing } from '@/composables/usePathEditing';
import type { PathItem, PathSpan } from '@/lib/pathSpans';
import PathText from './PathText.vue';
import Textarea from '@/components/ui/Textarea.vue';
import { useSidebarLayout } from '@/composables/useSidebarLayout';

const draft = defineModel<string>({ required: true });
const props = defineProps<{
  scope?: string;
  spans?: PathSpan[];
  disabled?: boolean;
  readonly?: boolean;
  loading?: boolean;
  placeholder?: string;
  label?: string;
}>();
const emit = defineEmits<{
  keydown: [event: KeyboardEvent];
  edit: [text: string, spans: PathSpan[]];
}>();
const input = ref<InstanceType<typeof Textarea>>();
const focused = ref(false);
const { isMobile } = useSidebarLayout();
const mirror = ref<HTMLElement>();
const editor = usePathEditing(
  () => input.value?.el,
  () => props.scope,
  () => draft.value,
  () => props.spans ?? [],
  (value, spans) => {
    if (props.spans) emit('edit', value, spans);
    else draft.value = value;
  },
);
let insertion: ReturnType<typeof editor.selection> | undefined;
function syncScroll() {
  const field = input.value?.el;
  if (!mirror.value || !field) return;
  mirror.value.style.width = field.clientWidth + 'px';
  mirror.value.scrollTop = field.scrollTop;
}
watch(
  [draft, () => props.spans],
  () => {
    void nextTick(syncScroll);
  },
  { immediate: true },
);
watch([draft, () => props.scope], () => {
  insertion = undefined;
});
watch(mirror, (layer, _, cleanup) => {
  const field = input.value?.el;
  if (!layer || !field || typeof ResizeObserver === 'undefined') return;
  const observer = new ResizeObserver(syncScroll);
  observer.observe(field);
  cleanup(() => observer.disconnect());
});
defineExpose({
  remember: () => {
    insertion = editor.selection();
  },
  insert: (item: PathItem) => {
    if (insertion) editor.insert(item, insertion);
  },
  el: computed(() => input.value?.el),
  focus: () => input.value?.focus(),
});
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
    <div v-if="spans?.length" ref="mirror" class="mirror composer-text" aria-hidden="true">
      <PathText :text="draft" :spans="spans" />{{ '\u200b' }}
    </div>
    <Textarea
      ref="input"
      :model-value="draft"
      :aria-busy="loading"
      :rows="1"
      :enterkeyhint="isMobile ? 'enter' : undefined"
      :disabled="disabled"
      :readonly="readonly"
      :placeholder="!focused ? (placeholder ?? tr('输入你的问题…')) : ''"
      :aria-label="label ?? '输入问题'"
      class="composer-text min-w-0 overflow-y-auto rounded-none border-0 bg-transparent p-0 shadow-none focus:border-0"
      @update:model-value="editor.input"
      @scroll="syncScroll"
      @beforeinput="editor.beforeInput"
      @select="spans?.length && editor.selection()"
      @pointerup="spans?.length && editor.selection()"
      @focus="focused = true"
      @blur="focused = false"
      @keydown="
        editor.keydown($event);
        !isMobile && !$event.defaultPrevented && emit('keydown', $event);
      "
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

.mirror {
  position: absolute;
  inset: 0;
  overflow: hidden;
  pointer-events: none;
  color: transparent;
  word-break: normal;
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
  background-color: transparent;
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
