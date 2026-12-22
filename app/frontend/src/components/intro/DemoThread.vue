<script setup lang="ts">
import { nextTick, ref, watch } from 'vue';
import SourceQuote from '@/components/workspace/SourceQuote.vue';
import DemoAnswerActions from './DemoAnswerActions.vue';
import { debounceAnchor, search, type ExampleThread } from './conversation';

const [beforeAnchor, afterAnchor] = search.answer.split(debounceAnchor);

const props = defineProps<{ thread: ExampleThread; readonly?: boolean }>();
const emit = defineEmits<{ branch: [quote: string]; parent: []; openDebounce: [] }>();
const messages = ref<HTMLElement>();
const answer = ref<HTMLElement>();

watch(
  () => props.thread.followUpModel,
  async () => {
    await nextTick();
    if (messages.value) messages.value.scrollTop = messages.value.scrollHeight;
  },
  { immediate: true },
);

function onContextMenu(event: MouseEvent) {
  if (props.readonly || props.thread.anchor) return;
  event.preventDefault();
  branch();
}

function branch() {
  const selection = window.getSelection();
  const quote =
    selection?.rangeCount && answer.value?.contains(selection.getRangeAt(0).commonAncestorContainer)
      ? selection.toString().trim()
      : '';
  emit('branch', quote || props.thread.content.answer);
}
</script>

<template>
  <div ref="messages" class="min-h-0 flex-1 overflow-y-auto px-4" aria-live="polite">
    <div class="mx-auto max-w-[var(--reading-max-width)] py-5 leading-[1.7]">
      <button
        v-if="thread.anchor"
        class="mb-3 block w-full cursor-pointer text-left hover:underline"
        title="返回原文"
        @click="emit('parent')"
      >
        <SourceQuote :anchor="thread.anchor" />
      </button>
      <p class="question">{{ thread.content.prompt }}</p>
      <div ref="answer" @contextmenu="onContextMenu">
        <p v-if="thread.node.id === 'search'">
          {{ beforeAnchor
          }}<button
            class="curio-anchor-mark"
            title="打开分支：防抖与节流"
            @click="emit('openDebounce')"
          >
            {{ debounceAnchor }}</button
          >{{ afterAnchor }}
        </p>
        <p v-else>{{ thread.content.answer }}</p>
        <div
          v-if="thread.content.code"
          class="mt-3 overflow-hidden rounded-[10px] border border-[var(--border-default)] bg-[var(--bg-subtle)]"
        >
          <div
            class="border-b border-[var(--border-default)] bg-[var(--bg-sidebar)] px-4 py-1.5 text-xs text-[var(--text-muted)]"
          >
            JavaScript
          </div>
          <pre
            class="overflow-x-auto px-4 py-3 text-sm leading-[1.5]"
          ><code>{{ thread.content.code }}</code></pre>
        </div>
      </div>
      <DemoAnswerActions
        v-if="!readonly"
        :model="thread.model"
        :text="[thread.content.answer, thread.content.code].filter(Boolean).join('\n\n')"
        :can-branch="!thread.anchor"
        @branch="branch"
      />
      <template v-if="thread.followUpModel">
        <p class="question mt-6">{{ thread.content.next.prompt }}</p>
        <p>{{ thread.content.next.answer }}</p>
        <DemoAnswerActions
          v-if="!readonly"
          :model="thread.followUpModel"
          :text="thread.content.next.answer"
        />
      </template>
    </div>
  </div>
</template>

<style scoped>
.question {
  width: fit-content;
  max-width: 85%;
  margin-left: auto;
  margin-bottom: 1.5rem;
  background: var(--bg-user-bubble);
  padding: 0.625rem 1rem;
  border-radius: 22px;
}
</style>
