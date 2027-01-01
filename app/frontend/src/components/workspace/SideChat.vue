<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue';
import { ArrowUp, CornerUpLeft, MessageSquareText, Paperclip, Square, X } from 'lucide-vue-next';
import { useRightSidebar } from '@/composables/useRightSidebar';
import type { SidebarTab } from '@/composables/useSidebarTabs';
import { useBranchStore, useSettingsStore } from '@/stores';
import SideAnswer from './SideAnswer.vue';
import { DEFAULT_ERROR_MESSAGES } from '@/api/errors';
import type { ApiErrorCode } from '@/types/api';
import type { SideQuestion } from '@/types/sideChat';
import ComposerOptions from './ComposerOptions.vue';
import VerbosityPicker from './VerbosityPicker.vue';

const props = defineProps<{ tab: SidebarTab; mobile?: boolean }>();
const sidebar = useRightSidebar()!;
const chat = sidebar.side.get(props.tab);
const { state } = chat;
const { draft } = state;
const branches = useBranchStore();
const settings = useSettingsStore();
const box = ref<HTMLElement>();
const list = ref<HTMLElement>();
const input = ref<HTMLTextAreaElement>();
const upload = ref<HTMLInputElement>();
const running = computed(() => {
  const row = state.view?.turns.at(-1);
  return row?.status === 'running' ? row : null;
});
const ready = computed(
  () =>
    !!state.view &&
    !state.sending &&
    !state.uploads &&
    !!draft.model &&
    !!(draft.question.trim() || draft.quotes.length),
);
const origin = computed(() => state.view?.origin);
const answers = ref<Record<string, Record<string, string | string[]>>>({});
watch(
  () => state.questions,
  (qs) => {
    for (const q of qs)
      answers.value[q.id] ??= Object.fromEntries(
        fields(q)
          .filter((f) => f.kind === 'multiple')
          .map((f) => [f.id, []]),
      );
  },
  { immediate: true },
);
function fields(q: SideQuestion) {
  return (
    q.fields ?? [
      {
        id: 'value',
        kind: q.text ? 'text' : 'single',
        required: true,
        label: q.title,
        choices: q.options,
      },
    ]
  );
}
function selectHarness(id: string) {
  if (id === draft.harness_id) return;
  const choice = settings.newSessionCombo(id);
  Object.assign(draft, { harness_id: id, model: choice.model ?? '', effort: choice.effort });
  chat.edit();
}
function selectModel(id: string) {
  if (id === draft.model) return;
  draft.model = id;
  draft.effort =
    settings.modelsFor(draft.harness_id).find((m) => m.id === id)?.default_effort ?? null;
  chat.edit();
}
function attach(files?: FileList | null) {
  if (!files || state.sending) return;
  for (const file of Array.from(files)) chat.upload(file);
  if (upload.value) upload.value.value = '';
}
function focus() {
  if (!props.mobile) void nextTick(() => input.value?.focus({ preventScroll: true }));
}
function key(event: KeyboardEvent) {
  if (event.repeat || event.isComposing || event.shiftKey || event.altKey || props.mobile) return;
  const modified = event.ctrlKey || event.metaKey;
  if ((settings.localPrefs.sendShortcut === 'ctrl_enter') !== modified) return;
  event.preventDefault();
  if (ready.value && !running.value) void chat.submit();
}
async function locate(branchId: string, version: string) {
  if (!version) return;
  sidebar.change(false);
  try {
    await branches.openVersionView(
      version,
      { kind: 'answer', message_version_id: version },
      { branchId },
    );
  } catch {
    state.issue = '原文暂时无法定位，选文仍保留在侧聊中。';
    sidebar.change(true);
  }
}
watch(
  () => [draft.harness_id, draft.model],
  () => {
    void settings.resolveModels(draft.harness_id, draft.model);
  },
  { immediate: true },
);
watch(
  () => running.value?.id,
  (id, _, cleanup) => {
    if (!id) return;
    const ctrl = new AbortController();
    cleanup(() => ctrl.abort());
    void chat.monitor(id, ctrl.signal);
  },
  { immediate: true },
);
function remember() {
  const el = list.value;
  if (!el) return;
  state.scroll = el.scrollTop;
  state.follow = el.scrollHeight - el.clientHeight - el.scrollTop < 30;
}
watch(
  () => [state.view?.turns.length, running.value?.answer, running.value?.steps.length, list.value],
  () => {
    const el = list.value;
    if (el && state.follow) el.scrollTop = el.scrollHeight;
  },
  { flush: 'post' },
);
watch(
  [() => state.focus, () => state.loading],
  () => {
    if (!state.loading) focus();
  },
  { immediate: true },
);
watch(list, (el, _, cleanup) => {
  if (!el || typeof ResizeObserver === 'undefined') return;
  const observer = new ResizeObserver(() => {
    if (state.follow) el.scrollTop = el.scrollHeight;
  });
  const observe = () => {
    for (const node of el.children) observer.observe(node);
  };
  const changes = new MutationObserver(observe);
  observe();
  changes.observe(el, { childList: true });
  cleanup(() => {
    changes.disconnect();
    observer.disconnect();
  });
});
void nextTick(() => {
  if (list.value && !state.follow) list.value.scrollTop = state.scroll;
});
onBeforeUnmount(() => chat.save());
</script>

<template>
  <section class="side-chat flex min-h-0 min-w-0 flex-1 flex-col text-sm" aria-label="侧边聊天">
    <div
      ref="list"
      class="min-h-0 flex-1 overflow-y-auto overscroll-contain px-3 pb-4"
      @scroll="remember"
    >
      <button
        v-if="origin"
        class="my-3 flex cursor-pointer items-center gap-1 text-xs text-[var(--text-muted)] hover:underline"
        @click="locate(state.view!.branch_id, origin.version)"
      >
        <CornerUpLeft :size="14" />来自主聊第 {{ origin.number }} 轮{{
          origin.running ? ' · 回答中发起' : ''
        }}
      </button>
      <div
        v-if="!state.view?.turns.length"
        class="flex h-full flex-col items-center justify-center gap-2 text-center"
      >
        <MessageSquareText :size="24" :stroke-width="1.5" class="text-[var(--text-secondary)]" />
        <strong class="font-medium">侧边聊天</strong>
        <p class="text-xs leading-5 text-[var(--text-muted)]">
          首次发送时带入主聊进度<br />关闭此标签后删除
        </p>
      </div>
      <article v-for="row in state.view?.turns" :key="row.id" class="mb-5 grid min-w-0 gap-3">
        <div
          class="ml-auto grid max-w-[94%] gap-1 rounded-2xl bg-[var(--bg-sidebar-selected)] px-3 py-2 [overflow-wrap:anywhere]"
        >
          <button
            v-for="(q, i) in row.input.quotes"
            :key="i"
            class="line-clamp-3 cursor-pointer border-l-2 border-current pl-2 text-left text-xs text-[var(--text-secondary)]"
            @click="locate(q.branch_id, q.version)"
          >
            {{ q.text }}
          </button>
          <small
            v-for="file in state.view?.files.filter((f) => f.turn_id === row.id)"
            :key="file.id"
            >{{ file.name }}</small
          >
          <span class="whitespace-pre-wrap">{{ row.input.question }}</span>
        </div>
        <details v-if="row.steps.length" class="text-xs text-[var(--text-secondary)]">
          <summary class="cursor-pointer">执行步骤 · {{ row.steps.length }}</summary>
          <p v-for="(s, i) in row.steps" :key="i" class="mt-1 break-all">{{ s }}</p>
        </details>
        <SideAnswer v-if="row.answer" :answer="row.answer" :streaming="row.status === 'running'" />
        <span
          v-if="row.status === 'running'"
          role="status"
          class="animate-pulse text-xs text-[var(--text-muted)]"
          >正在回答…</span
        >
        <p v-else-if="row.status !== 'completed'" class="text-xs text-[var(--text-secondary)]">
          {{
            row.status === 'cancelled'
              ? '已停止'
              : row.status === 'interrupted'
                ? '回答已中断'
                : DEFAULT_ERROR_MESSAGES[row.error as ApiErrorCode] || '回答失败'
          }}
          <button
            v-if="!draft.question && !draft.quotes.length"
            class="ml-2 cursor-pointer underline"
            @click="
              Object.assign(draft, JSON.parse(JSON.stringify(row.input)));
              chat.edit();
              focus();
            "
          >
            填回问题
          </button>
        </p>
      </article>
    </div>
    <div class="mx-2 mb-2 max-h-[65%] overflow-auto">
      <form
        v-for="q in state.questions"
        :key="q.id"
        class="mb-2 grid gap-2 text-xs"
        @submit.prevent="chat.control('answers/' + q.id, { answers: answers[q.id] })"
      >
        <strong>{{ q.title }}</strong>
        <pre class="whitespace-pre-wrap">{{
          [q.detail, q.command, q.warning].filter(Boolean).join('\n')
        }}</pre>
        <fieldset v-for="f in fields(q)" :key="f.id" class="grid gap-1">
          <legend v-if="f.label !== q.title">{{ f.label }}</legend>
          <textarea
            v-if="f.kind === 'text'"
            v-model="answers[q.id][f.id]"
            :required="f.required"
            :aria-label="f.label"
            class="rounded border p-2"
          />
          <label v-for="option in f.choices" :key="option.id"
            ><input
              v-model="answers[q.id][f.id]"
              :name="q.id + f.id"
              :type="f.kind === 'single' ? 'radio' : 'checkbox'"
              :value="option.id"
            />{{ option.label }}</label
          >
        </fieldset>
        <button type="submit" class="cursor-pointer rounded-lg bg-[var(--bg-sidebar-selected)] p-2">
          提交
        </button>
      </form>
      <div v-if="state.issue" role="alert" class="mb-2 text-xs">
        {{ state.issue }}
        <button v-if="!state.view" class="underline" @click="chat.load">重试</button>
      </div>
      <div
        ref="box"
        class="rounded-2xl border border-[var(--border-default)] bg-[var(--bg-surface)] p-2 shadow-sm focus-within:border-[var(--text-muted)]"
        @dragover.prevent
        @drop.stop.prevent="attach($event.dataTransfer?.files)"
      >
        <div
          v-for="(q, i) in draft.quotes"
          :key="i"
          class="mb-1 flex min-w-0 items-center justify-between rounded-lg bg-[var(--bg-sidebar-selected)] px-2 py-1 text-xs"
        >
          <span class="truncate" :title="q.text">{{ q.text }}</span>
          <button
            :disabled="state.sending"
            aria-label="移除引用"
            class="cursor-pointer p-1"
            @click="
              draft.quotes.splice(i, 1);
              chat.edit();
            "
          >
            <X :size="14" />
          </button>
        </div>
        <div
          v-for="file in state.view?.files.filter((f) => !f.turn_id)"
          :key="file.id"
          class="flex items-center justify-between gap-1 text-xs"
        >
          <span class="truncate">{{ file.name }}</span>
          <button
            :disabled="state.sending"
            aria-label="移除附件"
            class="cursor-pointer p-1"
            @click="chat.detach(file)"
          >
            <X :size="14" />
          </button>
        </div>
        <small v-if="state.uploads">正在上传…</small>
        <textarea
          ref="input"
          v-model="draft.question"
          rows="2"
          class="block max-h-36 w-full resize-none px-1 py-2 outline-none [field-sizing:content]"
          :disabled="state.sending"
          aria-label="侧聊输入框"
          :placeholder="running ? '可以先写下一个问题' : '在侧聊中提问'"
          @input="chat.edit"
          @blur="chat.save"
          @keydown.enter="key"
          @paste="$event.clipboardData?.files.length && attach($event.clipboardData.files)"
        />
        <div class="flex flex-wrap items-center gap-1">
          <input ref="upload" type="file" multiple hidden @change="attach(upload?.files)" />
          <button
            aria-label="添加附件"
            title="添加附件"
            :disabled="state.sending || !state.view"
            class="cursor-pointer rounded-full p-1.5 hover:bg-[var(--bg-subtle)]"
            @click="upload?.click()"
          >
            <Paperclip :size="16" />
          </button>
          <VerbosityPicker
            v-model="draft.verbosity"
            compact
            :disabled="state.sending"
            @update:model-value="chat.edit"
          />
          <ComposerOptions
            :harness-id="draft.harness_id"
            :can-change-harness="true"
            :model="draft.model || null"
            :effort="draft.effort"
            :disabled="state.sending"
            :mobile="mobile"
            :mobile-anchor="mobile ? box : undefined"
            :saving="false"
            @update:harness-id="selectHarness"
            @update:model="selectModel"
            @update:effort="
              draft.effort = $event;
              chat.edit();
            "
          />
          <button
            v-if="running"
            class="send"
            aria-label="停止侧聊回答"
            @click="chat.control('stop')"
          >
            <Square :size="12" fill="currentColor" />
          </button>
          <button
            v-else
            class="send"
            aria-label="发送侧聊问题"
            :disabled="!ready"
            @click="chat.submit"
          >
            <ArrowUp :size="17" />
          </button>
        </div>
      </div>
    </div>
  </section>
</template>

<style scoped>
.send {
  margin-left: auto;
  display: grid;
  place-items: center;
  border-radius: 50%;
  width: 30px;
  height: 30px;
  cursor: pointer;
  background: var(--text-primary);
  color: var(--bg-surface);
}
.send:disabled {
  opacity: 0.35;
  cursor: default;
}
.side-chat :deep(.curio-prose) {
  font-size: inherit;
}
.side-chat article {
  grid-template-columns: minmax(0, 1fr);
}
</style>
