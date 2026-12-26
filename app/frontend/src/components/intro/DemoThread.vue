<script setup lang="ts">
import { nextTick, ref, watch } from 'vue';
import { FileText, GitBranchPlus } from 'lucide-vue-next';
import DemoFileInfo from './DemoFileInfo.vue';
import type { TourSelection } from './previewTour';
import SourceQuote from '@/components/workspace/SourceQuote.vue';
import type { BranchNodeSummary } from '@/types/api';
import DemoAnswerActions from './DemoAnswerActions.vue';
import { demoHarness, harnessForModel } from './harnesses';
import { explanation, search, type ExampleThread } from './conversation';

const props = defineProps<{
  thread: ExampleThread;
  branches: BranchNodeSummary[];
  readonly?: boolean;
  streaming?: boolean;
  selection?: TourSelection;
  compact: boolean;
  mobile: boolean;
}>();
const emit = defineEmits<{
  branch: [quote: string];
  parent: [];
  openBranch: [id: string];
  openMaterials: [];
}>();
const messages = ref<HTMLElement>();

watch(
  () => (props.streaming ? props.thread.history.at(-1)?.answer : props.thread.history.length),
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

function switchLabel(fromId: string, model: string) {
  return `已从 ${demoHarness(fromId).display_name} 切换至 ${harnessForModel(model).display_name}`;
}
</script>

<template>
  <div
    ref="messages"
    class="min-h-0 flex-1 overflow-y-auto"
    :class="[compact ? 'px-3.5 py-4' : mobile ? 'px-4 py-5' : 'px-6 py-5', { mobile }]"
    :aria-live="streaming ? 'off' : 'polite'"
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
        <div
          v-if="turn.switchedFrom"
          role="separator"
          :aria-label="switchLabel(turn.switchedFrom, turn.model)"
          class="mb-5 clear-both flex items-center gap-2 text-center text-xs text-[var(--text-secondary)]"
        >
          <span aria-hidden="true" class="h-px flex-1 bg-[var(--border-default)]" />
          <span class="min-w-0 break-words">{{ switchLabel(turn.switchedFrom, turn.model) }}</span>
          <span aria-hidden="true" class="h-px flex-1 bg-[var(--border-default)]" />
        </div>
        <p class="question">{{ turn.prompt }}</p>
        <div v-if="turn.attachments?.length" class="-mt-4 mb-6 flex flex-wrap justify-end gap-2">
          <button
            v-for="file in turn.attachments"
            :key="file.name"
            type="button"
            class="file-card cursor-pointer hover:border-[var(--accent-primary)]"
            title="在右侧资料栏查看附件"
            @click="emit('openMaterials')"
          >
            <DemoFileInfo :file="file"> · 已附带</DemoFileInfo>
          </button>
        </div>
        <div class="curio-prose" @contextmenu="index === 0 && onContextMenu($event)">
          <p v-if="thread.node.id === search.id && index === 0 && !streaming">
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
              <span
                v-else
                :data-tour-quote="part.id"
                class="relative whitespace-nowrap"
                :class="{ selecting: selection?.id === part.id }"
                >{{ part.quote
                }}<span
                  v-if="selection?.id === part.id && selection.menu"
                  class="tour-create"
                  aria-hidden="true"
                  ><GitBranchPlus :size="15" />新建分支</span
                ></span
              >
            </template>
          </p>
          <p v-else :class="{ generating: streaming && index === thread.history.length - 1 }">
            {{ turn.answer }}
          </p>
          <div v-if="turn.code && !streaming" class="curio-code-block">
            <div class="curio-code-header">JavaScript</div>
            <pre><code>{{ turn.code }}</code></pre>
          </div>
        </div>
        <div v-if="turn.files?.length && !streaming" class="mt-3 flex flex-wrap gap-2">
          <button
            v-for="file in turn.files"
            :key="file.name + file.version"
            type="button"
            class="inline-flex cursor-pointer items-center gap-2 rounded-xl border border-[var(--border-default)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs text-[var(--text-primary)] hover:border-[var(--accent-primary)] hover:bg-[var(--bg-subtle)]"
            title="在右侧资料栏查看此文件版本"
            @click="emit('openMaterials')"
          >
            <FileText :size="14" class="shrink-0 text-[var(--accent-primary)]" aria-hidden="true" />
            <span class="font-medium">{{ file.name }}</span>
            <span class="text-[var(--text-muted)]">{{ file.version }} · {{ file.size }}</span>
          </button>
        </div>
        <DemoAnswerActions
          v-if="!readonly && (!streaming || index !== thread.history.length - 1)"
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
.selecting {
  background: linear-gradient(var(--accent-primary), var(--accent-primary)) left center / 100% 100%
    no-repeat;
  color: var(--accent-primary-foreground);
  animation: select-text 0.48s ease-in-out;
}
.tour-create {
  position: absolute;
  bottom: calc(100% + 9px);
  left: 50%;
  translate: -50%;
  display: inline-flex;
  align-items: center;
  gap: 0.375rem;
  border-radius: var(--radius-md);
  border: 4px solid var(--bg-surface);
  padding: 0.35rem 0.65rem;
  background: var(--accent-primary);
  color: var(--accent-primary-foreground);
  font-size: 0.8125rem;
  font-weight: 500;
  line-height: 1.3;
  box-shadow: var(--shadow-popover);
  animation: menu-in 0.18s var(--ease-standard);
}
.mobile .tour-create {
  /* Leave space for the popover when the quote wraps to the start of a line. */
  left: calc(50% + 1rem);
}
@keyframes select-text {
  from {
    background-size: 0 100%;
  }
}
@keyframes menu-in {
  from {
    opacity: 0;
    transform: translateY(4px);
  }
}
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
.generating::after {
  content: '';
  display: inline-block;
  width: 0.55em;
  height: 0.55em;
  margin-left: 0.25em;
  border-radius: 50%;
  background: currentColor;
}
</style>
