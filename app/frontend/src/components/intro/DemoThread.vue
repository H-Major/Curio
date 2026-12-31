<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';

import { nextTick, ref, watch } from 'vue';
import {
  ChevronRight,
  CornerUpLeft,
  FileCode2,
  FileText,
  GitBranchPlus,
  Route,
  SquareTerminal,
} from 'lucide-vue-next';
import DemoFileInfo from './DemoFileInfo.vue';
import type { TourSelection } from './previewTour';
import SourceQuote from '@/components/workspace/SourceQuote.vue';
import type { BranchNodeSummary } from '@/types/api';
import DemoAnswerActions from './DemoAnswerActions.vue';
import { demoHarness, harnessForModel } from './harnesses';
import { explanation, search, type ExampleThread } from './conversation';

const tr = useDisplayText();

const props = defineProps<{
  thread: ExampleThread;
  branches: BranchNodeSummary[];
  readonly?: boolean;
  streaming?: boolean;
  selection?: TourSelection;
  compact: boolean;
  mobile: boolean;
  guidanceState?: 'queued' | 'guided' | 'withdrawn';
}>();
const emit = defineEmits<{
  branch: [quote: string];
  parent: [];
  openBranch: [id: string];
  openMaterials: [];
  openFile: [path: string];
  guidanceAction: [action: 'steer' | 'withdraw' | 'restore'];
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
  return `${tr('已从')} ${demoHarness(fromId).display_name} ${tr('切换至')} ${harnessForModel(model).display_name}`;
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
        :title="tr('返回原文')"
        @click="emit('parent')"
      >
        <SourceQuote :anchor="{ ...thread.anchor, exact_text: tr(thread.anchor.exact_text) }" />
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
        <p class="question">{{ tr(turn.prompt) }}</p>
        <div v-if="turn.attachments?.length" class="-mt-4 mb-6 flex flex-wrap justify-end gap-2">
          <button
            v-for="file in turn.attachments"
            :key="file.name"
            type="button"
            class="file-card cursor-pointer hover:border-[var(--accent-primary)]"
            :title="tr('在右侧资料栏查看附件')"
            @click="emit('openMaterials')"
          >
            <DemoFileInfo :file="file"> {{ tr('· 已附带') }}</DemoFileInfo>
          </button>
        </div>
        <div class="curio-prose" @contextmenu="index === 0 && onContextMenu($event)">
          <p v-if="thread.node.id === search.id && index === 0 && !streaming">
            <template v-for="(part, i) in explanation" :key="i">
              <template v-if="typeof part === 'string'">{{ tr(part) }}</template>
              <button
                v-else-if="branches.some((node) => node.id === part.id)"
                class="curio-anchor-mark"
                :title="tr('打开分支：') + tr(part.title)"
                @click="emit('openBranch', part.id)"
              >
                {{ tr(part.quote) }}
              </button>
              <span
                v-else
                :data-tour-quote="part.id"
                class="relative whitespace-nowrap"
                :class="{ selecting: selection?.id === part.id }"
                >{{ tr(part.quote)
                }}<span
                  v-if="selection?.id === part.id && selection.menu"
                  class="curio-selection-action tour-create"
                  aria-hidden="true"
                  ><GitBranchPlus :size="15" :stroke-width="1.75" />{{ tr('新建分支') }}</span
                ></span
              >
            </template>
          </p>
          <p v-else :class="{ generating: streaming && index === thread.history.length - 1 }">
            {{ tr(turn.answer) }}
          </p>
          <template v-if="turn.guidance && guidanceState === 'guided' && !streaming">
            <div data-non-selectable="true" data-guidance-slot class="my-4 ml-auto w-fit max-w-[85%] sm:max-w-3/4">
              <div class="rounded-[22px] bg-[var(--bg-user-bubble)] px-4 py-2.5 text-[var(--text-primary)]">
                <div class="mb-1 text-xs font-medium text-[var(--accent-primary)]">{{ tr('引导') }}</div>
                <div>{{ tr(turn.guidance.question) }}</div>
              </div>
            </div>
            <p>{{ tr(turn.guidance.continuation) }}</p>
          </template>
          <div v-if="turn.code && !streaming" class="curio-code-block">
            <div class="curio-code-header">JavaScript</div>
            <pre><code>{{ turn.code }}</code></pre>
          </div>
        </div>
        <div v-if="turn.changedFiles?.length && !streaming" class="mt-2.5 text-xs">
          <div class="flex items-center gap-1.5 py-1 whitespace-nowrap text-[var(--text-primary)]">
            <SquareTerminal
              :size="15"
              :stroke-width="1.75"
              aria-hidden="true"
              class="shrink-0 text-[var(--run-details-icon)]"
            />
            <span class="min-w-0 truncate">{{ tr('执行详情') }}</span>
            <span class="shrink-0 text-[11px] text-[var(--text-muted)]">· {{ tr('4 步') }} · 4.2s</span>
            <ChevronRight :size="14" aria-hidden="true" class="shrink-0 text-[var(--text-secondary)]" />
          </div>
          <p class="truncate pl-[21px] leading-4 text-[var(--text-muted)]">
            {{ tr('命令 pnpm test') }}
          </p>
          <div class="mt-1">
            <div class="inline-flex items-center gap-1.5 py-1 text-[var(--text-secondary)]">
              <FileCode2 :size="15" :stroke-width="1.75" aria-hidden="true" class="shrink-0" />
              <span>{{ tr('改动文件（') }}{{ turn.changedFiles.length }}{{ tr('）') }}</span>
              <span class="font-mono text-[11px] text-[var(--status-success)]">
                +{{ turn.changedFiles.reduce((sum, file) => sum + file.additions, 0) }}
              </span>
              <span class="font-mono text-[11px] text-[var(--status-danger)]">
                -{{ turn.changedFiles.reduce((sum, file) => sum + file.deletions, 0) }}
              </span>
            </div>
            <ul class="mt-1 flex flex-wrap gap-1.5">
              <li v-for="file in turn.changedFiles" :key="file.path">
                <button
                  type="button"
                  class="inline-flex max-w-full cursor-pointer items-center gap-1.5 rounded-md border border-[var(--border-default)] bg-[var(--bg-surface)] px-2 py-1 text-left font-mono text-[11px] transition-colors hover:border-[var(--accent-primary)]/50 hover:text-[var(--accent-primary)]"
                  :title="`${tr('在右侧栏打开')} ${file.path}`"
                  @click="emit('openFile', file.path)"
                >
                  <span class="min-w-0 truncate">{{ file.path }}</span>
                  <span v-if="file.additions > 0" class="shrink-0 text-[var(--status-success)]">+{{ file.additions }}</span>
                  <span v-if="file.deletions > 0" class="shrink-0 text-[var(--status-danger)]">-{{ file.deletions }}</span>
                </button>
              </li>
            </ul>
          </div>
        </div>
        <div
          v-if="turn.guidance && guidanceState && guidanceState !== 'guided' && !streaming"
          class="mt-4 ml-auto flex w-fit max-w-[85%] flex-col items-end gap-1 sm:max-w-3/4"
          data-demo-queue
        >
          <div
            class="rounded-[22px] bg-[var(--bg-user-bubble)] px-4 py-2.5 text-sm text-[var(--text-primary)]"
            :class="{ 'opacity-70': guidanceState === 'withdrawn' }"
          >
            {{ tr(turn.guidance.question) }}
          </div>
          <div class="flex flex-wrap items-center justify-end gap-2 text-xs text-[var(--text-muted)]">
            <template v-if="guidanceState === 'queued'">
              <span>{{ tr('排队中') }}</span>
              <button
                type="button"
                class="inline-flex cursor-pointer items-center gap-1 rounded-md px-1.5 py-0.5 text-[var(--text-secondary)] hover:bg-[var(--bg-user-bubble)] hover:text-[var(--accent-primary)]"
                @click="emit('guidanceAction', 'steer')"
              >
                <Route :size="13" aria-hidden="true" />{{ tr('引导') }}
              </button>
              <button
                type="button"
                class="inline-flex cursor-pointer items-center gap-1 rounded-md px-1.5 py-0.5 text-[var(--text-secondary)] hover:bg-[var(--bg-user-bubble)] hover:text-[var(--accent-primary)]"
                @click="emit('guidanceAction', 'withdraw')"
              >
                <CornerUpLeft :size="13" aria-hidden="true" />{{ tr('撤回') }}
              </button>
            </template>
            <template v-else>
              <span>{{ tr('已撤回') }}</span>
              <button
                type="button"
                class="inline-flex cursor-pointer items-center gap-1 rounded-md px-1.5 py-0.5 text-[var(--text-secondary)] hover:bg-[var(--bg-user-bubble)] hover:text-[var(--accent-primary)]"
                @click="emit('guidanceAction', 'restore')"
              >
                {{ tr('放回排队') }}
              </button>
            </template>
          </div>
        </div>
        <div v-if="turn.files?.length && !streaming" class="mt-3 flex flex-wrap gap-2">
          <button
            v-for="file in turn.files"
            :key="file.name + file.version"
            type="button"
            class="inline-flex cursor-pointer items-center gap-2 rounded-xl border border-[var(--border-default)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs text-[var(--text-primary)] hover:border-[var(--accent-primary)] hover:bg-[var(--bg-subtle)]"
            :title="tr('在右侧资料栏查看此文件版本')"
            @click="emit('openMaterials')"
          >
            <FileText :size="14" class="shrink-0 text-[var(--accent-primary)]" aria-hidden="true" />
            <span class="font-medium">{{ tr(file.name) }}</span>
            <span class="text-[var(--text-muted)]">{{ file.version }} · {{ file.size }}</span>
          </button>
        </div>
        <DemoAnswerActions
          v-if="!readonly && (!streaming || index !== thread.history.length - 1)"
          :model="turn.model"
          :text="[tr(turn.answer), turn.code].filter(Boolean).join('\n\n')"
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
