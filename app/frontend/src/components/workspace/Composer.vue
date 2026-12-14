<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue';
import {
  AlertTriangle,
  Files,
  GitBranchPlus,
  Paperclip,
  RefreshCw,
  Send,
  Square,
  Trash2,
} from 'lucide-vue-next';
import AttachmentDropZone from '@/components/attachments/AttachmentDropZone.vue';
import DraftAttachmentsBar from '@/components/attachments/DraftAttachmentsBar.vue';
import Alert from '@/components/ui/Alert.vue';
import Button from '@/components/ui/Button.vue';
import DropdownMenu from '@/components/ui/DropdownMenu.vue';
import Textarea from '@/components/ui/Textarea.vue';
import ConfirmDialog from '@/components/modals/ConfirmDialog.vue';
import {
  buildAcceptAttribute,
  evaluateSendGate,
  generateClipboardImageName,
} from '@/engine/attachmentRules';
import { hasMissingAttachmentInMaterials } from '@/lib/attachmentHelpers';
import { formatErrorDisplay } from '@/lib/errorMessages';
import { pushToast } from '@/lib/toast';
import { useBranchStore, useRunStore, useSettingsStore } from '@/stores';
import type { Attachment, DraftRecord } from '@/types/api';
import ApprovalCard from './ApprovalCard.vue';
import ContextRemainingBadge from './ContextRemainingBadge.vue';

const props = withDefaults(
  defineProps<{
    branchId: string;
    compact?: boolean;
    paneRole?: 'primary' | 'parent';
  }>(),
  {
    compact: false,
    paneRole: 'primary',
  },
);

const emit = defineEmits<{
  'focus-model-picker': [];
  'open-materials': [];
  'activate-pane': [];
  'resume-child-draft': [draft: DraftRecord];
}>();

const settingsStore = useSettingsStore();
const branchStore = useBranchStore();
const runStore = useRunStore();

const isSubmitting = ref(false);
const isApproving = ref(false);
const confirmUseDefaultOpen = ref(false);
const isFocused = ref(false);
const isDragActive = ref(false);
const composerBoxRef = ref<HTMLElement | null>(null);
const textareaRef = ref<InstanceType<typeof Textarea> | null>(null);
const fileInputRef = ref<HTMLInputElement | null>(null);

const draftSlot = computed(() => branchStore.getQuestionDraft(props.branchId));

const draft = computed({
  get: () => branchStore.getDraft(props.branchId),
  set: (val: string) => branchStore.setDraft(props.branchId, val),
});

const savedChildDrafts = computed(() => branchStore.getChildDraftsForParent(props.branchId));

const currentMaterialsResp = computed(() => branchStore.getCachedMaterials(props.branchId));
const availableMaterialsCount = computed(() => currentMaterialsResp.value?.available_count ?? 0);
const inheritedMaterials = computed(() => currentMaterialsResp.value?.items ?? []);

const activeRun = computed(() => runStore.getActiveRunForBranch(props.branchId));
const pendingApproval = computed(() => activeRun.value?.pending_approval ?? null);
const branchError = computed(() => branchStore.branchActionError[props.branchId] ?? null);

const filesEnabled = computed(() => settingsStore.isFileUploadEnabled);
const acceptAttr = computed(() =>
  buildAcceptAttribute(settingsStore.filesCapability?.extensions ?? []),
);

const hasAttachmentsOrFocus = computed(
  () => draftSlot.value.uploads.length > 0 || draftSlot.value.focusAttachmentIds.length > 0,
);

// 未点击且无草稿/附件/拖入时收起为超紧凑单行，点击/聚焦、拖入或存在文本/附件/重点草稿时保持展开
const isExpanded = computed(
  () =>
    activeRun.value === null &&
    (isFocused.value ||
      isDragActive.value ||
      draft.value.trim().length > 0 ||
      hasAttachmentsOrFocus.value),
);

const showModelRecovery = computed(() => {
  if (settingsStore.isSelectedModelUnavailable) return true;
  const banner = branchStore.modelRecoveryBanner;
  return Boolean(banner && banner.branchId === props.branchId);
});

const hasFloatingBanner = computed(() =>
  Boolean(
    pendingApproval.value ||
      showModelRecovery.value ||
      branchError.value ||
      draftSlot.value.syncError,
  ),
);

const floatingWrapperStyle = computed(() => {
  if (isExpanded.value || hasFloatingBanner.value) {
    return { maxWidth: 'var(--reading-max-width)' };
  }
  return { maxWidth: props.compact ? '360px' : '430px' };
});

watch(
  () => props.branchId,
  (_nextId, prevId) => {
    if (prevId) {
      void branchStore.flushQuestionDraftSync(prevId);
    }
    isFocused.value = false;
    isDragActive.value = false;
  },
);

function expandAndFocus() {
  if (activeRun.value !== null) return;
  isFocused.value = true;
  emit('activate-pane');
  void nextTick(() => {
    textareaRef.value?.focus();
  });
}

function handleBoxFocusIn() {
  if (activeRun.value !== null) return;
  isFocused.value = true;
  emit('activate-pane');
}

function handleBoxFocusOut(event: FocusEvent) {
  const nextTarget = event.relatedTarget as Node | null;
  if (nextTarget && composerBoxRef.value?.contains(nextTarget)) {
    return;
  }
  isFocused.value = false;
  if (draftSlot.value.hasUnsyncedText) {
    void branchStore.flushQuestionDraftSync(props.branchId);
  }
}

const isModelBlocked = computed(
  () =>
    settingsStore.needsFirstUseConfirmation ||
    settingsStore.hasEffortMismatch ||
    settingsStore.isSelectedModelUnavailable,
);

const hasMissingFocus = computed(() =>
  hasMissingAttachmentInMaterials(
    draftSlot.value.focusAttachmentIds,
    draftSlot.value.uploads,
    inheritedMaterials.value,
  ),
);

const sendGate = computed(() =>
  evaluateSendGate({
    question: draft.value,
    uploads: draftSlot.value.uploads.map((u) => ({
      state: u.state,
      availability: u.attachment?.availability,
    })),
    hasMissingFocus: hasMissingFocus.value,
    isStale: draftSlot.value.isStale,
    isBranchBusy: activeRun.value !== null,
    isModelBlocked: isModelBlocked.value,
    isSubmitting: isSubmitting.value,
  }),
);

// 仅有附件但问题为空时，允许点击按钮触发明确提示「请输入问题后再发送」；其余阻断原因直接禁用
const isSendButtonDisabled = computed(() => {
  if (sendGate.value.allowed) return false;
  if (sendGate.value.reasonCode === 'EMPTY_QUESTION' && hasAttachmentsOrFocus.value) {
    return false;
  }
  return true;
});

const shortcutHint = computed(() =>
  settingsStore.localPrefs.sendShortcut === 'enter'
    ? 'Enter 发送 · Shift+Enter 换行'
    : 'Ctrl/Cmd+Enter 发送 · Enter 换行',
);

function handleIncomingFiles(files: readonly File[]) {
  if (!filesEnabled.value || activeRun.value !== null) {
    pushToast('当前未启用文件添加能力或分支正在生成中', { variant: 'warning' });
    return;
  }
  emit('activate-pane');
  isFocused.value = true;
  const { rejected } = branchStore.enqueueQuestionFiles(props.branchId, files);
  if (rejected.length > 0) {
    const first = rejected[0];
    const extra = rejected.length > 1 ? `（共 ${rejected.length} 份未添加）` : '';
    pushToast(`${first.message}${extra}`, { variant: 'warning', durationMs: 3600 });
  }
}

function handleOpenFilePicker() {
  if (!filesEnabled.value || activeRun.value !== null) return;
  emit('activate-pane');
  fileInputRef.value?.click();
}

function handleFileInputChange(event: Event) {
  const input = event.target as HTMLInputElement;
  const list = Array.from(input.files ?? []);
  input.value = '';
  if (list.length > 0) {
    handleIncomingFiles(list);
  }
}

function handlePaste(event: ClipboardEvent) {
  if (!filesEnabled.value || activeRun.value !== null) return;
  const dt = event.clipboardData;
  if (!dt) return;

  const collected: File[] = [];
  if (dt.files && dt.files.length > 0) {
    for (const file of Array.from(dt.files)) {
      const normalized =
        !file.name || file.name === 'image.png'
          ? new File([file], generateClipboardImageName(file.type || 'image/png'), {
              type: file.type || 'image/png',
            })
          : file;
      collected.push(normalized);
    }
  } else if (dt.items && dt.items.length > 0) {
    for (const item of Array.from(dt.items)) {
      if (item.kind === 'file') {
        const f = item.getAsFile();
        if (f) {
          const normalized =
            !f.name || f.name === 'image.png'
              ? new File([f], generateClipboardImageName(f.type || 'image/png'), {
                  type: f.type || 'image/png',
                })
              : f;
          collected.push(normalized);
        }
      }
    }
  }

  if (collected.length > 0) {
    event.preventDefault();
    handleIncomingFiles(collected);
  }
}

function handlePreviewDraftAttachment(payload: {
  attachment: Attachment;
  rect: { top: number; left: number; width: number; height: number };
  isDraftOwn: boolean;
}) {
  const contextQuery =
    payload.isDraftOwn && draftSlot.value.draftId
      ? { draft_id: draftSlot.value.draftId }
      : draftSlot.value.draftId
        ? { draft_id: draftSlot.value.draftId }
        : {};
  branchStore.openAttachmentPreview({
    branchId: props.branchId,
    attachment: payload.attachment,
    contextQuery,
    sourceLabel: payload.isDraftOwn ? '本轮新增（未提交草稿）' : '路径继承资料',
    canFocusInTarget: true,
    targetComposerBranchId: props.branchId,
    targetIsChildDrawer: false,
    isHistorical: false,
    anchorRect: payload.rect,
  });
}

async function handleSend() {
  if (!sendGate.value.allowed) {
    if (sendGate.value.reasonCode === 'EMPTY_QUESTION' && hasAttachmentsOrFocus.value) {
      pushToast('请输入问题后再发送', { variant: 'warning', durationMs: 2400 });
      expandAndFocus();
    } else if (sendGate.value.message) {
      pushToast(sendGate.value.message, { variant: 'warning', durationMs: 2400 });
    }
    return;
  }
  isSubmitting.value = true;
  try {
    await branchStore.submitQuestion(props.branchId);
    isFocused.value = false;
    textareaRef.value?.el?.blur();
  } catch (err) {
    const message = err instanceof Error ? err.message : '发送提问失败';
    pushToast(message, { variant: 'danger' });
  } finally {
    isSubmitting.value = false;
  }
}

async function handleCancelRun() {
  const run = activeRun.value;
  if (!run) return;
  try {
    await runStore.cancelRun(run.run_id);
    pushToast('已取消当前生成任务', { variant: 'warning' });
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '取消任务失败', { variant: 'danger' });
  }
}

async function handleApprovalReply(decision: 'allow_once' | 'deny') {
  const approval = pendingApproval.value;
  if (!approval) return;
  isApproving.value = true;
  try {
    await runStore.replyApproval(approval.approval_id, approval.run_id, decision);
    pushToast(decision === 'allow_once' ? '已授权本次工具调用' : '已拒绝该工具调用', {
      variant: decision === 'allow_once' ? 'success' : 'info',
    });
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '提交审批决定失败', { variant: 'danger' });
  } finally {
    isApproving.value = false;
  }
}

async function handleRetryConnection() {
  try {
    const res = await settingsStore.recheckConnection();
    if (res.connection_status === 'connected') {
      branchStore.clearModelRecoveryBanner();
      pushToast('连接检测正常', { variant: 'success' });
    } else {
      pushToast(res.connection_message || '仍无法连接 Codex', { variant: 'danger' });
    }
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '重试连接失败', { variant: 'danger' });
  }
}

function focusModelPicker() {
  emit('focus-model-picker');
}

async function confirmSwitchToHarnessDefault() {
  try {
    await settingsStore.useHarnessDefaultCombo();
    branchStore.clearModelRecoveryBanner();
    confirmUseDefaultOpen.value = false;
    pushToast('已切换为 Harness 默认组合', { variant: 'success' });
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '切换默认组合失败', { variant: 'danger' });
  }
}

async function handleDiscardSavedChildDraft(saved: DraftRecord) {
  try {
    await branchStore.discardSavedChildDraft(props.branchId, saved);
    pushToast('已丢弃该子分支草稿', { variant: 'info' });
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '清理子分支草稿失败', { variant: 'danger' });
  }
}

function handleTextareaKeydown(event: KeyboardEvent) {
  if (event.isComposing) return;
  if (event.key === 'Escape' && !draft.value.trim() && !hasAttachmentsOrFocus.value) {
    isFocused.value = false;
    textareaRef.value?.el?.blur();
    return;
  }
  const shortcut = settingsStore.localPrefs.sendShortcut;
  if (shortcut === 'enter') {
    if (event.key === 'Enter' && !event.shiftKey && !event.ctrlKey && !event.metaKey) {
      event.preventDefault();
      void handleSend();
    }
  } else if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) {
    event.preventDefault();
    void handleSend();
  }
}

defineExpose({
  focus: expandAndFocus,
});
</script>

<template>
  <section
    aria-label="对话输入区"
    data-testid="composer-section"
    :data-expanded="String(isExpanded)"
    :data-branch-id="branchId"
    class="pointer-events-none absolute inset-x-0 bottom-0 z-20"
    :class="compact ? 'px-3 pb-2.5' : 'px-4 pb-3 sm:px-6'"
  >
    <div
      class="mx-auto w-full transition-[max-width] duration-220 ease-[cubic-bezier(0.22,1,0.36,1)] motion-reduce:transition-none"
      :class="hasFloatingBanner ? 'space-y-2' : ''"
      :style="floatingWrapperStyle"
    >
      <!-- 1. 工具审批卡片 -->
      <div v-if="pendingApproval" class="pointer-events-auto">
        <ApprovalCard
          :approval="pendingApproval"
          :submitting="isApproving"
          @reply="handleApprovalReply"
        />
      </div>

      <!-- 2. 模型不可用 / 被 Harness 拒绝的三项恢复操作栏 -->
      <Alert
        v-if="showModelRecovery"
        variant="warning"
        class="pointer-events-auto flex-col items-stretch gap-2 shadow-[var(--shadow-popover)]"
      >
        <div class="flex items-start gap-2 text-xs">
          <AlertTriangle :size="16" :stroke-width="1.75" class="mt-0.5 shrink-0 text-[var(--status-warning)]" />
          <div class="min-w-0 flex-1">
            <p class="font-medium text-[var(--text-primary)]">
              当前所选模型组合不可用或被 Harness 拒绝（已保留您的草稿，未自动替换）
            </p>
            <p v-if="branchStore.modelRecoveryBanner?.message" class="mt-0.5 text-[var(--text-secondary)]">
              {{ branchStore.modelRecoveryBanner.message }}
            </p>
          </div>
        </div>
        <div class="flex flex-wrap items-center gap-2 pl-6">
          <Button variant="outline" size="xs" @click="focusModelPicker">
            重新选择模型
          </Button>
          <Button
            variant="outline"
            size="xs"
            :disabled="settingsStore.isCheckingConnection"
            @click="handleRetryConnection"
          >
            <RefreshCw :size="12" :stroke-width="1.75" />
            {{ settingsStore.isCheckingConnection ? '检测中…' : '重试连接' }}
          </Button>
          <Button variant="subtle" size="xs" @click="confirmUseDefaultOpen = true">
            改用 Harness 默认组合
          </Button>
        </div>
      </Alert>

      <!-- 3. 草稿同步冲突或错误提示 -->
      <Alert
        v-if="draftSlot.syncError"
        variant="warning"
        class="pointer-events-auto items-center text-xs shadow-[var(--shadow-popover)]"
      >
        <AlertTriangle :size="15" :stroke-width="1.75" class="shrink-0 text-[var(--status-warning)]" />
        <span class="min-w-0 flex-1">{{ draftSlot.syncError }}</span>
      </Alert>

      <!-- 4. 其他分支提交错误提示 -->
      <Alert
        v-if="branchError && !showModelRecovery"
        variant="danger"
        class="pointer-events-auto items-center text-xs shadow-[var(--shadow-popover)]"
      >
        <AlertTriangle :size="15" :stroke-width="1.75" class="shrink-0 text-[var(--status-danger)]" />
        <span class="min-w-0 flex-1">{{ formatErrorDisplay(branchError) }}</span>
      </Alert>

      <!-- 5. 悬浮输入胶囊 / 展开输入卡片（仅目标框响应拖放，禁止跨面板误投） -->
      <AttachmentDropZone
        :disabled="!filesEnabled || activeRun !== null"
        :test-id="`composer-drop-zone-${paneRole}`"
        class="pointer-events-auto"
        :class="isExpanded ? 'rounded-[16px]' : 'rounded-[20px]'"
        @drag-active="isDragActive = $event"
        @files-dropped="handleIncomingFiles"
      >
        <div
          ref="composerBoxRef"
          data-testid="composer-box"
          class="flex flex-col border border-[var(--accent-primary)]/35 ring-1 ring-[var(--accent-primary)]/12 backdrop-blur-md transition-[border-radius,padding,box-shadow,border-color,background-color] duration-220 ease-[cubic-bezier(0.22,1,0.36,1)] motion-reduce:transition-none hover:border-[var(--accent-primary)] hover:ring-[var(--accent-primary)]/30 focus-within:border-[var(--accent-primary)] focus-within:ring-[var(--accent-primary)]/35"
          :class="
            isExpanded
              ? 'rounded-[16px] bg-[var(--bg-surface)]/96 p-2.5 shadow-[var(--shadow-modal)]'
              : 'cursor-text rounded-[20px] bg-[var(--bg-surface)]/92 px-3 py-1 shadow-[var(--shadow-popover)]'
          "
          @click="!isExpanded && expandAndFocus()"
          @focusin="handleBoxFocusIn"
          @focusout="handleBoxFocusOut"
          @paste="handlePaste"
        >
          <!-- 隐藏的多文件选择器（按服务端开放后缀动态生成 accept） -->
          <input
            ref="fileInputRef"
            type="file"
            multiple
            :accept="acceptAttr || undefined"
            class="hidden"
            data-testid="composer-file-input"
            @change="handleFileInputChange"
          />

          <!-- 展开态内嵌附件与本轮重点芯片区 -->
          <div v-if="isExpanded && hasAttachmentsOrFocus" class="mb-2">
            <DraftAttachmentsBar
              :uploads="draftSlot.uploads"
              :focus-attachment-ids="draftSlot.focusAttachmentIds"
              :inherited-materials="inheritedMaterials"
              :disabled="activeRun !== null || isSubmitting"
              :compact="compact"
              @preview-attachment="handlePreviewDraftAttachment"
              @remove-upload="branchStore.removeQuestionUpload(branchId, $event)"
              @retry-upload="branchStore.retryQuestionUpload(branchId, $event)"
              @reselect-upload="
                branchStore.retryQuestionUpload(branchId, $event.uploadId, $event.file)
              "
              @toggle-focus="branchStore.toggleQuestionFocusAttachment(branchId, $event)"
            />
          </div>

          <!-- 顶行：输入框 +（收起态右侧的）可用资料与上下文徽章 -->
          <div class="flex items-center gap-2">
            <Textarea
              ref="textareaRef"
              v-model="draft"
              :rows="1"
              :disabled="activeRun !== null"
              :placeholder="
                activeRun
                  ? '正在生成回答…'
                  : isExpanded
                    ? '输入你的问题，继续沿当前分支深入学习…'
                    : '点击输入问题…'
              "
              class="min-w-0 flex-1 border-0 bg-transparent text-[13px] leading-5 shadow-none transition-[height,padding] duration-220 ease-[cubic-bezier(0.22,1,0.36,1)] motion-reduce:transition-none focus:border-0"
              :class="
                isExpanded
                  ? compact
                    ? 'h-[58px] overflow-y-auto px-1 py-1'
                    : 'h-[72px] overflow-y-auto px-1 py-1'
                  : 'h-[28px] overflow-hidden px-1 py-1'
              "
              @keydown="handleTextareaKeydown"
            />

            <div
              v-if="!isExpanded"
              class="flex shrink-0 items-center gap-1.5"
              @click.stop
            >
              <button
                v-if="availableMaterialsCount > 0 || filesEnabled"
                type="button"
                data-testid="composer-materials-trigger-collapsed"
                class="inline-flex h-6 cursor-pointer items-center gap-1 rounded-full border border-[var(--border-default)] bg-[var(--bg-subtle)]/75 px-2 text-[11px] font-medium text-[var(--text-secondary)] transition-colors hover:border-[var(--accent-primary)]/50 hover:text-[var(--accent-primary)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent-primary)]"
                :aria-label="`打开可用资料列表，共 ${availableMaterialsCount} 份`"
                @click="
                  emit('activate-pane');
                  emit('open-materials');
                "
              >
                <Files :size="11" :stroke-width="1.8" />
                <span class="tabular-nums">{{ availableMaterialsCount }}</span>
              </button>

              <ContextRemainingBadge :branch-id="branchId" />

              <Button
                v-if="activeRun"
                variant="destructiveOutline"
                size="xs"
                @click="handleCancelRun"
              >
                <Square :size="11" :stroke-width="1.75" />
                取消
              </Button>
            </div>
          </div>

          <!-- 底部操作栏：回形针多选 / 可用资料 N / 恢复子分支草稿 / 上下文剩余 / 发送 -->
          <div
            data-testid="composer-expanded-footer"
            :data-visible="String(isExpanded)"
            :aria-hidden="!isExpanded"
            class="grid transition-[grid-template-rows,opacity,margin-top] duration-220 ease-[cubic-bezier(0.22,1,0.36,1)] motion-reduce:transition-none"
            :class="
              isExpanded
                ? 'mt-2 grid-rows-[1fr] opacity-100'
                : 'pointer-events-none mt-0 grid-rows-[0fr] opacity-0'
            "
          >
            <div class="overflow-hidden">
              <div class="flex flex-wrap items-center justify-between gap-2 border-t border-[var(--border-default)]/70 pt-2">
                <div class="flex min-w-0 flex-wrap items-center gap-1.5">
                  <!-- 回形针多选添加附件（仅后端启用 files 能力时显示） -->
                  <button
                    v-if="filesEnabled"
                    type="button"
                    data-testid="composer-attach-button"
                    :disabled="activeRun !== null || isSubmitting"
                    :tabindex="isExpanded ? 0 : -1"
                    class="inline-flex h-7 w-7 cursor-pointer items-center justify-center rounded-[var(--radius-sm)] border border-[var(--border-default)] bg-[var(--bg-surface)] text-[var(--text-secondary)] transition-colors hover:border-[var(--accent-primary)]/60 hover:text-[var(--accent-primary)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent-primary)] disabled:cursor-not-allowed disabled:opacity-45"
                    title="添加资料（支持多选、拖放或粘贴截图）"
                    aria-label="添加资料附件"
                    @click="handleOpenFilePicker"
                  >
                    <Paperclip :size="14" :stroke-width="1.75" />
                  </button>

                  <!-- 输入框旁「可用资料 N」按钮 -->
                  <button
                    v-if="availableMaterialsCount > 0 || filesEnabled"
                    type="button"
                    data-testid="composer-materials-trigger"
                    :tabindex="isExpanded ? 0 : -1"
                    class="inline-flex h-7 cursor-pointer items-center gap-1 rounded-[var(--radius-sm)] border px-2 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent-primary)]"
                    :class="
                      availableMaterialsCount > 0
                        ? 'border-[var(--border-default)] bg-[var(--bg-surface)] text-[var(--text-primary)] hover:border-[var(--accent-primary)]/60 hover:text-[var(--accent-primary)]'
                        : 'border-transparent bg-transparent text-[var(--text-muted)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text-secondary)]'
                    "
                    :aria-label="`查看当前路径可用资料，共 ${availableMaterialsCount} 份`"
                    @click="
                      emit('activate-pane');
                      emit('open-materials');
                    "
                  >
                    <Files :size="13" :stroke-width="1.75" />
                    <span>可用资料 {{ availableMaterialsCount }}</span>
                  </button>

                  <!-- 恢复子分支草稿入口（按最近更新倒序列出） -->
                  <DropdownMenu
                    v-if="savedChildDrafts.length > 0"
                    side="top"
                    align="left"
                    class="w-72"
                  >
                    <template #trigger>
                      <button
                        type="button"
                        data-testid="resume-child-drafts-trigger"
                        :tabindex="isExpanded ? 0 : -1"
                        class="inline-flex h-7 cursor-pointer items-center gap-1 rounded-[var(--radius-sm)] border border-[var(--accent-primary)]/40 bg-[var(--accent-primary-soft)]/70 px-2 text-xs font-medium text-[var(--accent-primary)] transition-colors hover:bg-[var(--accent-primary-soft)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent-primary)]"
                        aria-label="恢复子分支草稿"
                      >
                        <GitBranchPlus :size="13" :stroke-width="1.75" />
                        <span>恢复子分支草稿 ({{ savedChildDrafts.length }})</span>
                      </button>
                    </template>
                    <template #default="{ close }">
                      <div class="px-2 py-1 text-[11px] font-medium text-[var(--text-muted)]">
                        未提交的子分支草稿
                      </div>
                      <div class="max-h-56 space-y-1 overflow-y-auto">
                        <div
                          v-for="cd in savedChildDrafts"
                          :key="cd.draft_id"
                          data-testid="saved-child-draft-item"
                          class="flex items-start justify-between gap-1.5 rounded-[var(--radius-sm)] px-2 py-1.5 transition-colors hover:bg-[var(--bg-subtle)]"
                        >
                          <button
                            type="button"
                            class="min-w-0 flex-1 text-left focus-visible:outline-none"
                            @click="
                              emit('resume-child-draft', cd);
                              close();
                            "
                          >
                            <div class="flex items-center gap-1.5 text-xs font-medium text-[var(--text-primary)]">
                              <span class="truncate">
                                “{{ cd.anchor?.exact_text || '划词选区' }}”
                              </span>
                              <span
                                v-if="cd.is_stale"
                                class="shrink-0 rounded bg-[var(--status-warning-soft)] px-1 py-0.5 text-[10px] text-[var(--status-warning)]"
                              >
                                来源失效
                              </span>
                              <span
                                v-else-if="cd.preparing_request_id"
                                class="shrink-0 rounded bg-[var(--accent-primary-soft)] px-1 py-0.5 text-[10px] text-[var(--accent-primary)]"
                              >
                                准备中
                              </span>
                            </div>
                            <p class="mt-0.5 truncate text-[11px] text-[var(--text-secondary)]">
                              {{ cd.question || '（尚未输入问题）' }}
                              <span v-if="cd.uploads.length > 0">
                                · {{ cd.uploads.length }} 份附件
                              </span>
                            </p>
                          </button>
                          <button
                            v-if="!cd.preparing_request_id"
                            type="button"
                            class="mt-0.5 inline-flex h-6 w-6 shrink-0 cursor-pointer items-center justify-center rounded-[var(--radius-sm)] text-[var(--text-muted)] hover:bg-[var(--status-danger-soft)] hover:text-[var(--status-danger)]"
                            title="丢弃此草稿"
                            aria-label="丢弃此子分支草稿"
                            @click.stop="handleDiscardSavedChildDraft(cd)"
                          >
                            <Trash2 :size="12" :stroke-width="1.75" />
                          </button>
                        </div>
                      </div>
                    </template>
                  </DropdownMenu>

                  <!-- 分支级上下文剩余 -->
                  <ContextRemainingBadge v-if="isExpanded" :branch-id="branchId" />

                  <span v-if="!compact" class="text-[11px] text-[var(--text-muted)]">
                    {{ shortcutHint }}
                  </span>
                </div>

                <div class="flex items-center gap-2">
                  <Button
                    v-if="activeRun"
                    variant="destructiveOutline"
                    size="sm"
                    :tabindex="isExpanded ? 0 : -1"
                    @click="handleCancelRun"
                  >
                    <Square :size="13" :stroke-width="1.75" />
                    取消生成
                  </Button>
                  <Button
                    v-else
                    size="sm"
                    data-testid="composer-send-button"
                    :disabled="isSendButtonDisabled"
                    :tabindex="isExpanded ? 0 : -1"
                    @click="handleSend"
                  >
                    <Send :size="14" :stroke-width="1.75" />
                    {{ isSubmitting ? '提交中…' : '发送' }}
                  </Button>
                </div>
              </div>
            </div>
          </div>
        </div>
      </AttachmentDropZone>
    </div>

    <!-- 显式确认改用 Harness 默认组合弹窗 -->
    <ConfirmDialog
      v-model:open="confirmUseDefaultOpen"
      title="确认改用 Harness 默认组合"
      description="确认后将把全局默认模型与思考强度切换为当前 Harness 报告的默认组合，您的草稿将继续保留，不会自动发送。"
      :detail="`目标默认组合：${settingsStore.capabilities?.default_model ?? 'Harness 默认'} · ${settingsStore.capabilities?.default_effort ?? '默认档位'}`"
      confirm-label="确认切换"
      :danger="false"
      @confirm="confirmSwitchToHarnessDefault"
    />
  </section>
</template>
