<script setup lang="ts">
import { computed, inject, nextTick, onBeforeUnmount, onMounted, ref } from 'vue';
import { LoaderCircle } from 'lucide-vue-next';
import SidebarTrigger from '@/components/layout/SidebarTrigger.vue';
import Button from '@/components/ui/Button.vue';
import { useWaitPhase } from '@/composables/useWaitPhase';
import type { OpeningSession } from '@/composables/useSessionOpening';
import { useBranchStore, useSettingsStore } from '@/stores';
import { copyToClipboard } from '@/lib/utils';
import { pushToast } from '@/lib/toast';
import ComposerWriting from './ComposerWriting.vue';
import FirstQuestionLayout from './FirstQuestionLayout.vue';

const props = defineProps<{ session: OpeningSession }>();
defineEmits<{ retry: [] }>();
const actions = inject<{
  isMobile: { value: boolean };
  isSidebarCollapsed: { value: boolean };
  openSidebar: () => void;
}>('workspaceActions');
const store = useBranchStore();
const settings = useSettingsStore();
const input = ref<InstanceType<typeof ComposerWriting>>();
const item = computed(() => props.session);
const text = computed({
  get: () => item.value.text,
  set: (value: string) => {
    item.value.text = value;
  },
});
const source = computed(() => item.value.branch && store.questionDraftsByBranch[item.value.branch]);
const comparing = computed(() => ['merge', 'appending'].includes(item.value.state));
const pending = computed(() =>
  ['opening', 'opened', 'checking', 'appending'].includes(item.value.state),
);
const phase = useWaitPhase(() => (pending.value ? item.value.started : undefined));
const status = computed(() => {
  if (item.value.error) return item.value.error;
  if (item.value.state === 'appending') return '正在追加到草稿…';
  if (comparing.value) return '刚才输入';
  if (phase.value === 'slow' || phase.value === 'long') {
    return item.value.branch ? '正在核对草稿…' : '正在等待新建会话确认…';
  }
  return '新建会话';
});

function keydown(event: KeyboardEvent) {
  if (event.isComposing || item.value.composing || event.keyCode === 229 || event.key !== 'Enter')
    return;
  if (
    settings.localPrefs.sendShortcut === 'enter'
      ? !event.shiftKey && !event.ctrlKey && !event.metaKey
      : event.ctrlKey || event.metaKey
  )
    event.preventDefault();
}
function paste(event: ClipboardEvent) {
  if (event.clipboardData?.files.length) event.preventDefault();
}
async function copy() {
  const success = await copyToClipboard(text.value).catch(() => false);
  pushToast(success ? '已复制' : '请选中文字后手动复制', {
    variant: success ? 'success' : 'warning',
  });
}
function remember() {
  const el = input.value?.el;
  if (el) item.value.selection = [el.selectionStart, el.selectionEnd];
}
function composed() {
  void nextTick(() => {
    remember();
    item.value.composing = false;
  });
}
function focus() {
  const el = input.value?.el;
  el?.focus({ preventScroll: true });
  if (item.value.selection) el?.setSelectionRange(...item.value.selection);
}
onMounted(focus);
onBeforeUnmount(remember);
defineExpose({ focus });
</script>

<template>
  <div
    data-testid="pending-session"
    class="absolute inset-0 z-30 flex min-h-0 flex-col bg-[var(--bg-canvas)]"
    @dragover.prevent
    @drop.prevent
    @paste="paste"
  >
    <header class="flex h-12 shrink-0 items-center px-3 sm:px-4">
      <SidebarTrigger
        v-if="actions?.isMobile.value || actions?.isSidebarCollapsed.value"
        :mobile="actions.isMobile.value"
        @click="actions.openSidebar()"
      />
    </header>
    <FirstQuestionLayout class="px-4 sm:px-6" @finish-editing="input?.el?.blur()">
      <div
        class="relative mx-auto grid w-full shrink-0 grid-cols-1 gap-2 pb-3 text-xs text-[var(--text-secondary)]"
        :class="{ 'sm:grid-cols-2': comparing }"
        style="max-width: var(--reading-max-width)"
      >
        <!-- 核对提示放在输入框下方，出现复制按钮时仍与正式输入框对齐。 -->
        <div
          class="flex flex-wrap items-center gap-2"
          :class="
            pending && !comparing ? 'absolute inset-x-0 top-full' : 'order-last col-span-full'
          "
        >
          <LoaderCircle
            v-if="item.state === 'appending'"
            :size="14"
            aria-hidden="true"
            class="motion-safe:animate-spin"
          />
          <span role="status" :class="{ 'text-[var(--status-warning)]': item.error }">{{
            status
          }}</span>
          <span class="text-[var(--text-muted)]">仅本页暂存，刷新可能丢失</span>
          <div class="ml-auto flex flex-wrap items-center gap-1">
            <Button
              v-if="comparing"
              size="xs"
              :disabled="!text || pending || item.composing"
              @click="store.appendSession()"
              >追加到草稿</Button
            >
            <Button
              v-if="item.state === 'failed'"
              variant="outline"
              size="xs"
              @click="$emit('retry')"
              >重试核对</Button
            >
            <Button v-if="text" variant="ghost" size="xs" @click="copy">复制</Button>
            <Button
              v-if="!pending"
              variant="ghost"
              size="xs"
              @click="store.forgetSession(item.project)"
              >放弃临时文字</Button
            >
          </div>
        </div>
        <div
          class="flex min-h-[50px] min-w-0 items-center gap-1.5 rounded-[24px] border border-[var(--accent-primary)]/35 bg-[var(--bg-surface)] p-2 shadow-[var(--shadow-popover)] focus-within:border-[var(--accent-primary)]"
          :class="{ 'px-5': !pending || comparing }"
        >
          <span v-if="pending && !comparing" class="grid size-8 shrink-0 place-items-center">
            <LoaderCircle :size="16" aria-hidden="true" class="motion-safe:animate-spin" />
          </span>
          <ComposerWriting
            ref="input"
            v-model="text"
            class="flex-1"
            :readonly="!!item.action || item.state === 'appending' || !!item.append"
            @keydown="keydown"
            @compositionstart="item.composing = true"
            @compositionend="composed"
            @input="remember"
            @select="remember"
            @keyup="remember"
            @pointerup="remember"
          />
        </div>
        <div
          v-if="source && comparing"
          class="min-w-0 space-y-1 rounded-[var(--radius-lg)] bg-[var(--bg-subtle)] p-3"
        >
          <p>
            已有草稿
            <span v-if="source.uploads.length"> · {{ source.uploads.length }} 个附件</span>
            <span v-if="source.focusAttachmentIds.length">
              · {{ source.focusAttachmentIds.length }} 个重点</span
            >
          </p>
          <p
            v-if="source.question"
            class="max-h-28 overflow-auto whitespace-pre-wrap break-all text-sm text-[var(--text-primary)]"
          >
            {{ source.question }}
          </p>
        </div>
      </div>
    </FirstQuestionLayout>
  </div>
</template>
