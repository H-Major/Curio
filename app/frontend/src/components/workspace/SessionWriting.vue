<script setup lang="ts">
import RightSidebar from '@/components/workspace/RightSidebar.vue';
import WorkspaceSplit from '@/components/workspace/WorkspaceSplit.vue';
import { Mic } from 'lucide-vue-next';
import { computed, inject, nextTick, onBeforeUnmount, onMounted, ref } from 'vue';
import Button from '@/components/ui/Button.vue';
import type { OpeningSession } from '@/composables/useSessionOpening';
import { CHATS } from '@/engine/catalog';
import { useBranchStore, useSettingsStore, useProjectStore, useTreeStore } from '@/stores';
import { copyToClipboard } from '@/lib/utils';
import { pushToast } from '@/lib/toast';
import ComposerDirectory from './ComposerDirectory.vue';
import ComposerFirstUse from './ComposerFirstUse.vue';
import ComposerLayout from './ComposerLayout.vue';
import ComposerOptions from './ComposerOptions.vue';
import ComposerSendButton from './ComposerSendButton.vue';
import ComposerTools from './ComposerTools.vue';
import ComposerWriting from './ComposerWriting.vue';
import FirstQuestionLayout from './FirstQuestionLayout.vue';
import WorkspaceHeader from './WorkspaceHeader.vue';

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
const projects = useProjectStore();
const trees = useTreeStore();
const project = computed(() => projects.projects.find((p) => p.id === item.value.project));
const title = computed(() => (item.value.project === CHATS ? '新聊天' : project.value?.title));
const text = computed({
  get: () => item.value.text,
  set: (value: string) => {
    item.value.text = value;
  },
});
const source = computed(() => item.value.branch && store.questionDraftsByBranch[item.value.branch]);
const comparing = computed(() => ['merge', 'appending'].includes(item.value.state));
const sending = computed(() => !!item.value.action && !item.value.action.files);
const choice = computed(() => {
  const { action, tree, project, requestedHarnessId } = item.value;
  if (action) return action.choice;
  // 只读目标空根的已有选择。null 表示尚未选择，不能用新会话默认值代替。
  const id = tree ?? (project === CHATS ? projects.chatDraftId : undefined);
  const root = id ? trees.summaries[id]?.root : undefined;
  if (root && store.branchesById[root.id]) return store.combo(root.id);
  const harnessId = (root?.harness_id === undefined ? requestedHarnessId : root.harness_id) ?? '';
  return { harnessId, ...settings.newSessionCombo(harnessId, project) };
});
const pending = computed(() =>
  ['opening', 'opened', 'checking', 'appending'].includes(item.value.state),
);
const confirmationModel = computed(() => {
  if (
    !pending.value ||
    comparing.value ||
    project.value?.development ||
    !settings.isInitialized ||
    !settings.needsFirstUseConfirmation
  )
    return;
  const { harnessId, model } = choice.value;
  if (!model || !settings.askableHarnessIds.includes(harnessId)) return;
  return settings.modelsFor(harnessId).find((m) => m.id === model);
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
  if (!window.matchMedia?.('(pointer: fine)').matches) return;
  const el = input.value?.el;
  el?.focus({ preventScroll: true });
  if (item.value.selection) el?.setSelectionRange(...item.value.selection);
}
onMounted(focus);
onBeforeUnmount(() => {
  item.value.focused = document.activeElement === input.value?.el;
  remember();
});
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
    <WorkspaceSplit class="min-h-0 flex-1">
      <template #header>
        <WorkspaceHeader
          :title="title"
          :is-mobile="actions?.isMobile.value ?? false"
          :is-sidebar-collapsed="actions?.isSidebarCollapsed.value ?? false"
          :view-mode="settings.localPrefs.workspaceViewMode"
          @open-sidebar="actions?.openSidebar()"
          @update:view-mode="settings.setWorkspaceViewMode"
        />
      </template>
      <FirstQuestionLayout class="min-w-0" @finish-editing="input?.el?.blur()">
        <div class="shrink-0 px-4 sm:px-6">
          <div
            class="composer-spacing relative mx-auto grid w-full grid-cols-1 gap-2 text-xs text-[var(--text-secondary)]"
            :class="{ 'sm:grid-cols-2': comparing }"
            style="max-width: var(--reading-max-width)"
          >
            <!-- 首页发起的发送或添加附件正在交接，只有手动暂存或需处理的草稿显示操作栏。 -->
            <div
              v-if="(text && !item.action) || !pending || comparing"
              class="col-span-full flex flex-wrap items-center gap-2"
              :class="
                pending && !comparing
                  ? 'min-[960px]:absolute min-[960px]:inset-x-0 min-[960px]:top-full'
                  : 'min-[960px]:order-last'
              "
            >
              <span v-if="item.error" role="alert" class="text-[var(--status-warning)]">{{
                item.error
              }}</span>
              <span v-else-if="comparing">刚才输入</span>
              <span v-if="text" class="text-[var(--text-muted)]">暂未保存，刷新页面可能丢失</span>
              <div class="ml-auto flex flex-wrap items-center gap-1">
                <Button
                  v-if="comparing"
                  :aria-busy="item.state === 'appending'"
                  size="xs"
                  :disabled="!text || pending || item.composing"
                  @click="store.appendSession()"
                  >合并到草稿</Button
                >
                <Button
                  v-if="item.state === 'failed'"
                  variant="outline"
                  size="xs"
                  @click="$emit('retry')"
                  >重试</Button
                >
                <Button v-if="text" variant="ghost" size="xs" @click="copy">复制</Button>
                <Button
                  v-if="!pending"
                  variant="ghost"
                  size="xs"
                  @click="store.forgetSession(item.project)"
                  >放弃输入</Button
                >
              </div>
            </div>
            <ComposerDirectory disabled class="col-span-full justify-self-start" />
            <div class="composer-surface @container min-w-0 max-sm:order-last">
              <ComposerLayout :text="text">
                <ComposerWriting
                  ref="input"
                  v-model="text"
                  :readonly="!!item.action || item.state === 'appending' || !!item.append"
                  @keydown="keydown"
                  @compositionstart="item.composing = true"
                  @compositionend="composed"
                  @input="remember"
                  @select="remember"
                  @keyup="remember"
                  @pointerup="remember"
                />
                <ComposerFirstUse
                  v-if="confirmationModel"
                  :harness-id="choice.harnessId"
                  :model-label="confirmationModel.label"
                  :connection="confirmationModel.connection_label"
                  :effort="choice.effort"
                />
                <template #tools>
                  <ComposerTools trigger-disabled disabled attach-hint="等待会话就绪" />
                </template>
                <template #actions>
                  <ComposerOptions
                    v-bind="choice"
                    :verbosity="
                      item.action?.verbosity ?? settings.globalSettings.response_verbosity
                    "
                    :can-change-harness="false"
                    :saving="false"
                    disabled
                  />
                  <Button v-if="settings.voiceEnabled" variant="ghost" size="icon" class="size-9 rounded-full" disabled aria-label="开始语音输入">
                    <Mic :size="19" aria-hidden="true" />
                  </Button>
                  <ComposerSendButton v-if="text.trim() || item.action" :busy="sending" disabled />
                </template>
              </ComposerLayout>
            </div>
            <div
              v-if="source && comparing"
              class="min-w-0 space-y-1 rounded-[var(--radius-lg)] bg-[var(--bg-subtle)] p-3"
            >
              <p>
                已有草稿
                <span v-if="source.uploads.length"> · {{ source.uploads.length }} 个附件</span>
                <span v-if="source.focusAttachmentIds.length">
                  · {{ source.focusAttachmentIds.length }} 份重点参考</span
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
        </div>
      </FirstQuestionLayout>
      <template #sidebar>
        <RightSidebar :mobile="actions?.isMobile.value" />
      </template>
    </WorkspaceSplit>
  </div>
</template>
