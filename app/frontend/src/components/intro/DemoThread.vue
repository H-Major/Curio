<script setup lang="ts">
import { nextTick, ref, watch } from 'vue';
import { Check, Copy, GitBranchPlus, Info } from 'lucide-vue-next';
import SourceQuote from '@/components/workspace/SourceQuote.vue';
import { copyToClipboard } from '@/lib/utils';
import { debounceAnchor, search, type ExampleThread } from './conversation';

const [beforeAnchor, afterAnchor] = search.answer.split(debounceAnchor);

const props = defineProps<{ thread: ExampleThread; readonly?: boolean }>();
const emit = defineEmits<{ branch: [quote: string]; parent: []; openDebounce: [] }>();
const messages = ref<HTMLElement>();
const answer = ref<HTMLElement>();
const feedback = ref('');
const showInfo = ref(false);

watch(
  () => props.thread.followUpModel,
  async () => {
    await nextTick();
    if (messages.value) messages.value.scrollTop = messages.value.scrollHeight;
  },
  { immediate: true },
);

async function copy() {
  const { answer, code } = props.thread.content;
  const text = code ? answer + '\n\n' + code : answer;
  feedback.value = (await copyToClipboard(text).catch(() => false)) ? '已复制' : '请手动复制';
}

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
      <div
        v-if="!readonly"
        class="actions mt-2 flex flex-wrap items-center gap-1 text-sm text-[var(--text-secondary)]"
      >
        <button aria-label="复制回答" title="复制回答" @click="copy">
          <Check v-if="feedback === '已复制'" :size="16" /><Copy v-else :size="16" />
          <span v-if="feedback" role="status">{{ feedback }}</span>
        </button>
        <button
          aria-label="回答信息"
          title="回答信息"
          :aria-expanded="showInfo"
          @click="showInfo = !showInfo"
        >
          <Info :size="16" />
        </button>
        <button
          v-if="!thread.anchor"
          class="text-[var(--accent-primary)]"
          @mousedown.prevent
          @click="branch"
        >
          <GitBranchPlus :size="16" />新建分支
        </button>
        <span v-if="showInfo" class="text-xs">{{ thread.model }}</span>
      </div>
      <template v-if="thread.followUpModel">
        <p class="question mt-6">{{ thread.content.next.prompt }}</p>
        <p>{{ thread.content.next.answer }}</p>
        <p class="mt-2 text-xs text-[var(--text-muted)]">{{ thread.followUpModel }}</p>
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
.actions button {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 0 8px;
  min-height: 36px;
  border-radius: 10px;
  cursor: pointer;
}
.actions button:hover {
  background: var(--bg-subtle);
}
</style>
