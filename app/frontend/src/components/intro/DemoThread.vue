<script setup lang="ts">
import { nextTick, ref, watch } from 'vue';
import SourceQuote from '@/components/workspace/SourceQuote.vue';
import type { BranchNodeSummary } from '@/types/api';
import DemoAnswerActions from './DemoAnswerActions.vue';
import { explanation, search, type ExampleThread } from './conversation';

const props = defineProps<{
  thread: ExampleThread;
  branches: BranchNodeSummary[];
  readonly?: boolean;
  compact: boolean;
  mobile: boolean;
}>();
const emit = defineEmits<{ branch: [quote: string]; parent: []; openBranch: [id: string] }>();
const messages = ref<HTMLElement>();

watch(
  () => props.thread.history.length,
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
  const answer = messages.value?.querySelector('.curio-prose');
  const quote =
    selection?.rangeCount && answer?.contains(selection.getRangeAt(0).commonAncestorContainer)
      ? selection.toString().trim()
      : '';
  emit('branch', quote || props.thread.history[0].answer);
}
</script>

<template>
  <div
    ref="messages"
    class="min-h-0 flex-1 overflow-y-auto"
    :class="[compact ? 'px-3.5 py-4' : mobile ? 'px-4 py-5' : 'px-6 py-5', { mobile }]"
    aria-live="polite"
  >
    <div class="mx-auto max-w-[var(--reading-max-width)]">
      <button
        v-if="thread.anchor"
        class="mb-2 block w-full cursor-pointer text-left hover:underline"
        title="返回原文"
        @click="emit('parent')"
      >
        <SourceQuote :anchor="thread.anchor" />
      </button>
      <div v-for="(turn, index) in thread.history" :key="index" :class="{ 'mt-5': index }">
        <p class="question">{{ turn.prompt }}</p>
        <div class="curio-prose" @contextmenu="index === 0 && onContextMenu($event)">
          <p v-if="thread.node.id === search.id && index === 0">
            <template v-for="(part, i) in explanation" :key="i">
              <template v-if="typeof part === 'string'">{{ part }}</template>
              <button
                v-else-if="branches.some((node) => node.id === part.id)"
                class="curio-anchor-mark"
                :title="'打开分支：' + part.title"
                @click="emit('openBranch', part.id)"
              >
                {{ part.quote }}
              </button>
              <template v-else>{{ part.quote }}</template>
            </template>
          </p>
          <p v-else>{{ turn.answer }}</p>
          <div v-if="turn.code" class="curio-code-block">
            <div class="curio-code-header">JavaScript</div>
            <pre><code>{{ turn.code }}</code></pre>
          </div>
        </div>
        <DemoAnswerActions
          v-if="!readonly"
          :model="turn.model"
          :text="[turn.answer, turn.code].filter(Boolean).join('\n\n')"
          :can-branch="!thread.anchor && index === 0"
          @branch="branch"
        />
      </div>
    </div>
  </div>
</template>

<style scoped>
.question {
  width: fit-content;
  max-width: 75%;
  margin-left: auto;
  margin-bottom: 1.5rem;
  background: var(--bg-user-bubble);
  padding: 0.625rem 1rem;
  border-radius: 22px;
}
.mobile .question {
  max-width: 85%;
}
</style>
