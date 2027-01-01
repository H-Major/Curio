<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, reactive, ref, watch } from 'vue';
import { CornerUpLeft, MessageSquareText } from 'lucide-vue-next';
import { useRightSidebar } from '@/composables/useRightSidebar';
import type { SidebarTab } from '@/composables/useSidebarTabs';
import { useBranchStore, useSettingsStore } from '@/stores';
import SideAnswer from './SideAnswer.vue';
import { DEFAULT_ERROR_MESSAGES } from '@/api/errors';
import type { ApiErrorCode } from '@/types/api';
import type { SideQuestion } from '@/types/sideChat';
import ComposerOptions from './ComposerOptions.vue';
import { useAuthStore } from '@/stores/auth';
import { useComposerQuota } from '@/composables/useComposerQuota';
import { useVoiceInput } from '@/composables/useVoiceInput';
import { buildAcceptAttribute } from '@/engine/attachmentRules';
import AttachmentChip from '@/components/attachments/AttachmentChip.vue';
import ComposerInput from './ComposerInput.vue';
import ComposerTools from './ComposerTools.vue';
import UsageBar from './UsageBar.vue';

const props = defineProps<{ tab: SidebarTab; mobile?: boolean }>();
const sidebar = useRightSidebar()!;
const chat = sidebar.side.get(props.tab);
const { state } = chat;
const { draft } = state;
const branches = useBranchStore();
const settings = useSettingsStore();
const auth = useAuthStore();
const list = ref<HTMLElement>();
const input = ref<InstanceType<typeof ComposerInput>>();
const options = ref<InstanceType<typeof ComposerOptions>>();
const toolsOpen = ref(false);
const composing = ref(false);
const mobileAnchor = computed(() => (props.mobile ? input.value?.box : undefined));
const verifying = computed(
  () => auth.masked || auth.client.endpoint?.available.value === false || !settings.isInitialized,
);
const filesDisabled = computed(() => state.sending || !state.view || verifying.value);
const files = computed(() => state.view?.files.filter((file) => !file.turn_id) ?? []);
const accept = computed(() =>
  buildAcceptAttribute(settings.harness(draft.harness_id)?.files?.extensions ?? []),
);
const model = computed(() =>
  settings.modelsFor(draft.harness_id).find((m) => m.id === draft.model),
);
const { hasQuota } = useComposerQuota(() => draft.harness_id, model, toolsOpen);
const question = computed({
  get: () => draft.question,
  set(value: string) {
    draft.question = value;
    chat.edit();
  },
});
const voice = reactive(
  useVoiceInput({
    draft: question,
    composing,
    send,
    target: () => props.tab.id,
    locked: () =>
      state.closed ||
      state.sending ||
      !state.view ||
      !settings.isInitialized ||
      !sidebar.open.value,
    field: () => input.value?.el ?? undefined,
    activate: () => {
      toolsOpen.value = false;
    },
  }),
);
const running = computed(() => {
  const row = state.view?.turns.at(-1);
  return row?.status === 'running' ? row : null;
});
const hasQuestion = computed(() => !!(draft.question.trim() || draft.quotes.length));
const sendDisabled = computed(
  () => filesDisabled.value || !!state.uploads || composing.value || !hasQuestion.value,
);
const sendButton = computed(() => {
  if (running.value || !(hasQuestion.value || files.value.length || state.uploads || state.sending))
    return;
  return { label: '发送侧聊问题', disabled: sendDisabled.value, busy: state.sending };
});
function send() {
  if (voice.active || running.value || sendDisabled.value) return;
  toolsOpen.value = false;
  if (!draft.model) return options.value?.openPicker(draft.harness_id ? 'model' : 'harness');
  void chat.submit();
}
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
function attach(incoming: File[]) {
  if (filesDisabled.value) return;
  for (const file of incoming) chat.upload(file);
  focus();
}
function focus() {
  if (!props.mobile) void nextTick(() => input.value?.el?.focus({ preventScroll: true }));
}
function removeQuote(index: number) {
  draft.quotes.splice(index, 1);
  chat.edit();
  focus();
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
  <section
    data-attachment-pane
    class="side-chat flex min-h-0 min-w-0 flex-1 flex-col text-sm"
    aria-label="侧边聊天"
  >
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
    <div class="max-h-[30dvh] overflow-y-auto px-3 empty:hidden">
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
    </div>
    <div class="shrink-0 px-3 pb-3">
      <ComposerInput
        ref="input"
        v-model="question"
        v-model:composing="composing"
        label="侧聊输入框"
        :voice="voice"
        :disabled="state.sending"
        :readonly="state.sending"
        :files-disabled="filesDisabled"
        drop-id="composer-drop-zone-side"
        :accept="accept"
        :quotes="draft.quotes"
        :has-chips="!!files.length || !!state.uploads"
        :stop="running ? { label: '停止侧聊回答', disabled: verifying, busy: false } : undefined"
        :send="sendButton"
        @focusout="chat.save"
        @files="attach"
        @remove-quote="removeQuote"
        @send="send"
        @stop="chat.control('stop')"
      >
        <template #chips>
          <AttachmentChip
            v-for="file in files"
            :key="file.id"
            mode="draft"
            compact
            remove-only
            :name="file.name"
            :disabled="filesDisabled"
            @remove="chat.detach(file)"
          />
          <small v-if="state.uploads" class="self-center" role="status">正在上传…</small>
        </template>
        <template #tools>
          <ComposerTools
            v-model:open="toolsOpen"
            v-model:verbosity="draft.verbosity"
            :mobile-anchor="mobileAnchor"
            :verbosity-disabled="state.sending || verifying"
            :disabled="filesDisabled"
            attach-hint="添加附件（支持多选、拖入或粘贴截图）"
            :show-quota="hasQuota"
            @update:verbosity="chat.edit"
            @attach="input?.pickFiles()"
          >
            <template #quota>
              <UsageBar mode="summary" :harness-id="draft.harness_id" :model-id="draft.model" />
            </template>
          </ComposerTools>
        </template>
        <template #options>
          <ComposerOptions
            ref="options"
            :harness-id="draft.harness_id"
            :can-change-harness="true"
            :model="draft.model || null"
            :effort="draft.effort"
            :disabled="state.sending"
            :verifying="verifying"
            :mobile="mobile"
            :mobile-anchor="mobileAnchor"
            :saving="false"
            @update:harness-id="selectHarness"
            @update:model="selectModel"
            @update:effort="
              draft.effort = $event;
              chat.edit();
            "
          />
        </template>
      </ComposerInput>
    </div>
  </section>
</template>

<style scoped>
.side-chat :deep(.curio-prose) {
  font-size: inherit;
}
.side-chat article {
  grid-template-columns: minmax(0, 1fr);
}
</style>
