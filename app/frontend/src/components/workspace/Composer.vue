<script setup lang="ts">
import { computed, inject, nextTick, ref, watch } from 'vue';
import {
  AlertTriangle,
  Files,
  Paperclip,
  RefreshCw,
  Send,
  Square,
} from 'lucide-vue-next';
import AttachmentDropZone from '@/components/attachments/AttachmentDropZone.vue';
import DraftAttachmentsBar from '@/components/attachments/DraftAttachmentsBar.vue';
import Alert from '@/components/ui/Alert.vue';
import Button from '@/components/ui/Button.vue';
import Textarea from '@/components/ui/Textarea.vue';
import ConfirmDialog from '@/components/modals/ConfirmDialog.vue';
import {
  buildAcceptAttribute,
  evaluateSendGate,
  generateClipboardImageName,
} from '@/engine/attachmentRules';
import { attachmentAccess, hasMissingAttachmentInMaterials } from '@/lib/attachmentHelpers';
import { FREE_WARNING, GO_WARNING } from '@/lib/opencode';
import { localClient, openConnectionKey } from '@/composables/useConnectionSettings';
import { harnessLabel } from '@/lib/harnessLabel';
import { formatErrorDisplay } from '@/lib/errorMessages';
import ModelEffortPicker from './ModelEffortPicker.vue';
import HarnessPicker from './HarnessPicker.vue';
import CompressionProgress from './CompressionProgress.vue';
import UsageBar from './UsageBar.vue';
import { pushToast } from '@/lib/toast';
import { useBranchStore, useRunStore, useSettingsStore } from '@/stores';
import { needsModelRecovery } from '@/stores/branch';
import type { ChildSession } from '@/composables/useChildDrafts';
import BranchSummarySettings from '@/components/modals/BranchSummarySettings.vue';
import type { Attachment } from '@/types/api';
import ApprovalCard from './ApprovalCard.vue';
import ContextRemainingBadge from './ContextRemainingBadge.vue';
import VerbosityPicker from './VerbosityPicker.vue';

const props = withDefaults(
  defineProps<{
    branchId: string;
    child?: ChildSession;
    compact?: boolean;
    paneRole?: 'primary' | 'parent';
  }>(),
  {
    child: undefined,
    compact: false,
    paneRole: 'primary',
  },
);

const emit = defineEmits<{
  submitting: [branchId: string, pending: boolean];
  'open-materials': [];
  'activate-pane': [];
}>();

const settingsStore = useSettingsStore();
const branchStore = useBranchStore();
const runStore = useRunStore();

const isSubmitting = ref(false);
const isApproving = ref(false);
const confirmUseDefaultOpen = ref(false);
const expansion = ref<'auto' | 'editing' | 'collapsed'>('auto');
const isDragActive = ref(false);
const composerBoxRef = ref<HTMLElement | null>(null);
const textareaRef = ref<InstanceType<typeof Textarea> | null>(null);
const fileInputRef = ref<HTMLInputElement | null>(null);

const draftSlot = computed(() => props.child ?? branchStore.getQuestionDraft(props.branchId));
const frozen = computed(
  () =>
    !!props.child &&
    (props.child.status === 'preparing' ||
      props.child.status === 'discarding' ||
      props.child.isStale ||
      !!props.child.requestId),
);
const verbosity = computed({
  get: () => props.child?.responseVerbosity ?? branchStore.getQuestionVerbosity(props.branchId),
  set: (v) =>
    props.child
      ? branchStore.setChildVerbosity(v)
      : branchStore.setQuestionVerbosity(props.branchId, v),
});

const draft = computed({
  get: () => props.child?.question ?? branchStore.getDraft(props.branchId),
  set: (val: string) =>
    props.child
      ? branchStore.updateChild({ question: val })
      : branchStore.setDraft(props.branchId, val),
});

const currentMaterialsResp = computed(() => {
  if (!props.child) return branchStore.getCachedMaterials(props.branchId);
  return (
    branchStore.getCachedMaterials(props.branchId, branchStore.childMaterialsQuery) ??
    branchStore.getCachedMaterials(props.branchId, {
      fork_version_id: props.child.anchor.message_version_id,
    })
  );
});
const availableMaterialsCount = computed(() => currentMaterialsResp.value?.available_count ?? 0);
const inheritedMaterials = computed(() => currentMaterialsResp.value?.items ?? []);

const activeRun = computed(() =>
  props.child ? null : runStore.getActiveRunForBranch(props.branchId),
);
const pendingApproval = computed(() => activeRun.value?.pending_approval ?? null);
const branchError = computed(() =>
  props.child ? props.child.error : (branchStore.branchActionError[props.branchId] ?? null),
);

const saved = computed(() => props.child ?? branchStore.combo(props.branchId));
const firstQuestion = computed(() => !!props.child || branchStore.canChooseHarness(props.branchId));
const openConnection = inject(openConnectionKey, null);
const local = localClient();
const showSetup = computed(() => settingsStore.isInitialized && firstQuestion.value &&
  !settingsStore.askableHarnessIds.length && settingsStore.activeHarnessId !== 'fake');
const repairTarget = computed(() => {
  const id = saved.value.harnessId;
  return !firstQuestion.value && settingsStore.isInitialized && !activeRun.value &&
    (id === 'codex' || id === 'opencode') && !settingsStore.askableHarnessIds.includes(id)
    ? id : null;
});
watch(
  () => firstQuestion.value && props.branchId,
  (id) => {
    if (id && window.matchMedia?.('(pointer: fine)').matches) {
      void nextTick(() => textareaRef.value?.focus());
    }
  },
  { immediate: true },
);
const pendingModel = ref<string | null>(null);
const saving = ref(false);
watch(
  () => props.branchId,
  () => {
    pendingModel.value = null;
  },
);
const selected = computed(() =>
  pendingModel.value ? { ...saved.value, model: pendingModel.value, effort: null } : saved.value,
);
const caps = computed(() => settingsStore.harness(saved.value.harnessId));
const currentCap = computed(() =>
  settingsStore.modelsFor(saved.value.harnessId).find((m) => m.id === selected.value.model),
);
const needsConfirmation = computed(() => saved.value.harnessId !== 'opencode' && settingsStore.needsFirstUseConfirmation);
const recovery = computed(() => saved.value.harnessId === 'opencode'
  ? settingsStore.defaultsFor('opencode')
  : { model: caps.value?.default_model ?? null, effort: caps.value?.default_effort ?? null });
const recoveryModel = computed(() =>
  settingsStore.modelsFor(saved.value.harnessId).find((m) => m.id === recovery.value.model && m.available),
);
const unavailable = computed(() => !!selected.value.model && !currentCap.value?.available);
const mismatch = computed(
  () =>
    !!currentCap.value?.supports_effort &&
    !currentCap.value.efforts.some((e) => e.value === selected.value.effort),
);
async function selectHarness(id: string) {
  if (id === saved.value.harnessId || saving.value || isSubmitting.value) return;
  const { model, effort } = settingsStore.defaultsFor(id);
  if (!model) {
    pushToast('请先在设置中选择该 Harness 的默认模型。', { variant: 'warning' });
    return;
  }
  const branchId = props.branchId;
  saving.value = true;
  try {
    if (props.child) branchStore.setChildHarness(id);
    else await branchStore.saveCombo(branchId, model, effort, id);
    if (branchId === props.branchId) pendingModel.value = null;
  } catch (err) {
    await branchStore.refreshBranchIfLoaded(branchId);
    pushToast(err instanceof Error ? err.message : '切换 Harness 失败', { variant: 'danger' });
  } finally {
    saving.value = false;
  }
}
async function selectCombo(model: string | null, effort: string | null) {
  if (!model) return false;
  const cap = settingsStore.modelsFor(saved.value.harnessId).find((m) => m.id === model);
  if (!cap?.available) return false;
  if (cap.supports_effort && !cap.efforts.some((e) => e.value === effort)) {
    pendingModel.value = model;
    return false;
  }
  saving.value = true;
  try {
    if (props.child)
      branchStore.updateChild({ model, effort: cap.supports_effort ? effort : null });
    else await branchStore.saveCombo(props.branchId, model, cap.supports_effort ? effort : null);
    pendingModel.value = null;
    if (needsConfirmation.value)
      await settingsStore.patchGlobalSettings({ first_use_confirmed: true });
    return true;
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '保存模型失败', { variant: 'danger' });
    return false;
  } finally {
    saving.value = false;
  }
}
const access = computed(() =>
  attachmentAccess(
    caps.value,
    currentCap.value,
    draftSlot.value,
    inheritedMaterials.value,
    settingsStore.globalSettings.search_enabled,
  ),
);
const filesEnabled = computed(() => access.value.enabled);
const acceptAttr = computed(() => buildAcceptAttribute(access.value.extensions));

const hasAttachmentsOrFocus = computed(
  () => draftSlot.value.uploads.length > 0 || draftSlot.value.focusAttachmentIds.length > 0,
);

// 普通失焦时草稿保持展开。主动回到底部只收起输入区，重新编辑时恢复草稿。
const isExpanded = computed(() => {
  if (activeRun.value) return false;
  if (isDragActive.value || expansion.value === 'editing') return true;
  if (expansion.value === 'collapsed') return false;
  return firstQuestion.value || draft.value.trim().length > 0 || hasAttachmentsOrFocus.value;
});

const showModelRecovery = computed(() => {
  if (showSetup.value || repairTarget.value) return false;
  if (unavailable.value) return true;
  if (props.child) return !!props.child.error && needsModelRecovery(props.child.error.code);
  const banner = branchStore.modelRecoveryBanner;
  return Boolean(banner && banner.branchId === props.branchId);
});

const hasFloatingBanner = computed(() =>
  Boolean(
    pendingApproval.value ||
      showSetup.value ||
      repairTarget.value ||
      showModelRecovery.value ||
      branchError.value ||
      draftSlot.value.syncError,
  ),
);

const floatingWrapperStyle = computed(() => {
  if (isExpanded.value || hasFloatingBanner.value) {
    return { maxWidth: 'var(--reading-max-width)' };
  }
  return { maxWidth: props.compact ? '432px' : '516px' };
});

watch(
  () => props.branchId,
  (_nextId, prevId) => {
    if (prevId) {
      void branchStore.flushQuestionDraftSync(prevId);
    }
    expansion.value = 'auto';
    isDragActive.value = false;
  },
);

function expandAndFocus() {
  if (activeRun.value !== null) return;
  expansion.value = 'editing';
  emit('activate-pane');
  void nextTick(() => {
    textareaRef.value?.focus();
  });
}

function handleBoxFocusIn() {
  if (activeRun.value !== null) return;
  expansion.value = 'editing';
  emit('activate-pane');
}

function handleBoxFocusOut(event: FocusEvent) {
  const nextTarget = event.relatedTarget as Node | null;
  if (nextTarget && composerBoxRef.value?.contains(nextTarget)) {
    return;
  }
  expansion.value = 'auto';
  if (!isSubmitting.value && draftSlot.value.hasUnsyncedText) {
    if (props.child) void branchStore.flushChildDraftSync(props.child);
    else void branchStore.flushQuestionDraftSync(props.branchId);
  }
}

function collapse() {
  if (!isExpanded.value) return;
  const focused = document.activeElement;
  if (focused instanceof HTMLElement && composerBoxRef.value?.contains(focused)) {
    focused.blur();
  }
  expansion.value = 'collapsed';
}

const isModelBlocked = computed(
  () =>
    showSetup.value ||
    !!repairTarget.value ||
    needsConfirmation.value ||
    mismatch.value ||
    saving.value ||
    unavailable.value ||
    !selected.value.model,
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
    isBranchBusy: props.child
      ? !!props.child.conflict
      : activeRun.value !== null || !!branchStore.retryingByBranch[props.branchId],
    isPreparing: frozen.value,
    filesBlockedMessage: access.value.blocked,
    isModelBlocked: isModelBlocked.value,
    isSubmitting: isSubmitting.value,
  }),
);

// 仅有附件但问题为空时，允许点击按钮触发明确提示「请输入问题后再发送」；其余阻断原因直接禁用
const isSendButtonDisabled = computed(() => {
  if (frozen.value || props.child?.conflict) return true;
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
  if (frozen.value || !filesEnabled.value || activeRun.value !== null) {
    pushToast('当前未启用文件添加能力或分支正在生成中', { variant: 'warning' });
    return;
  }
  emit('activate-pane');
  expansion.value = 'editing';
  const { rejected } = props.child
    ? branchStore.enqueueChildFiles(files)
    : branchStore.enqueueQuestionFiles(props.branchId, files);
  if (rejected.length > 0) {
    const first = rejected[0];
    const extra = rejected.length > 1 ? `（共 ${rejected.length} 份未添加）` : '';
    pushToast(`${first.message}${extra}`, { variant: 'warning', durationMs: 3600 });
  }
}

function handleOpenFilePicker() {
  if (frozen.value || !filesEnabled.value || activeRun.value !== null) return;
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
  if (frozen.value || !filesEnabled.value || activeRun.value !== null) return;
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
  const contextQuery = draftSlot.value.draftId
    ? { draft_id: draftSlot.value.draftId }
    : props.child
      ? branchStore.childMaterialsQuery
      : {};
  branchStore.openAttachmentPreview({
    branchId: props.branchId,
    attachment: payload.attachment,
    contextQuery,
    sourceLabel: payload.isDraftOwn ? '本轮新增（未提交草稿）' : '路径继承资料',
    canFocusInTarget: !frozen.value,
    targetComposerBranchId: props.branchId,
    targetChildKey: props.child?.key,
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
  const branchId = props.branchId;
  if (props.child) {
    await branchStore.submitChild();
    return;
  }
  emit('submitting', branchId, true);
  isSubmitting.value = true;
  try {
    await branchStore.submitQuestion(branchId);
    expansion.value = 'auto';
    textareaRef.value?.el?.blur();
  } catch (err) {
    const message = err instanceof Error ? err.message : '发送提问失败';
    pushToast(message, { variant: 'danger' });
  } finally {
    isSubmitting.value = false;
    emit('submitting', branchId, false);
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
    await settingsStore.recheckConnection(saved.value.harnessId);
    const res = caps.value;
    if (res?.connection_status === 'connected' && !unavailable.value) {
      branchStore.clearModelRecoveryBanner();
      pushToast('连接检测正常', { variant: 'success' });
    } else {
      pushToast(res?.connection_message || '所选模型仍不可用，请检查 Harness 设置', { variant: 'danger' });
    }
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '重试连接失败', { variant: 'danger' });
  }
}

async function focusModelPicker() {
  expandAndFocus();
  await nextTick();
  const trigger = composerBoxRef.value?.querySelector<HTMLButtonElement>(
    '[data-testid="model-picker-trigger"]',
  );
  trigger?.focus();
  trigger?.click();
}

async function confirmSwitchToHarnessDefault() {
  try {
    if (!(await selectCombo(recovery.value.model, recovery.value.effort)))
      return;
    branchStore.clearModelRecoveryBanner();
    confirmUseDefaultOpen.value = false;
    pushToast('已切换为 Harness 默认组合', { variant: 'success' });
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '切换默认组合失败', { variant: 'danger' });
  }
}

function handleTextareaKeydown(event: KeyboardEvent) {
  if (event.isComposing) return;
  if (event.key === 'Escape' && !draft.value.trim() && !hasAttachmentsOrFocus.value) {
    expansion.value = 'auto';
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
  collapse,
});
</script>

<template>
  <section
    aria-label="对话输入区"
    data-testid="composer-section"
    :data-expanded="String(isExpanded)"
    :data-branch-id="branchId"
    class="pointer-events-none relative"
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

      <div
        v-if="showSetup || repairTarget"
        data-testid="harness-setup"
        class="pointer-events-auto flex flex-wrap items-center justify-between gap-2 rounded-[var(--radius-lg)] border border-[var(--border-default)] bg-[var(--bg-surface)] px-3 py-2.5 text-xs text-[var(--text-secondary)] shadow-[var(--shadow-popover)]"
      >
        <span v-if="!local">请在运行 CurioTree 的电脑上配置{{ repairTarget ? ' ' + harnessLabel(repairTarget) : '问答服务' }}。</span>
        <template v-else-if="repairTarget">
          <span>当前会话的 {{ harnessLabel(repairTarget) }} 暂不可用。</span>
          <Button variant="subtle" size="xs" @click="openConnection?.(repairTarget)">
            配置 {{ harnessLabel(repairTarget) }}
          </Button>
        </template>
        <template v-else>
          <span>配置一个问答服务即可发送，草稿会保留。</span>
          <div class="flex flex-wrap gap-2">
            <Button variant="subtle" size="xs" @click="openConnection?.('codex')">配置 Codex</Button>
            <Button variant="subtle" size="xs" @click="openConnection?.('opencode')">配置 OpenCode</Button>
          </div>
        </template>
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
            <p
              v-if="!child && branchStore.modelRecoveryBanner?.message"
              class="mt-0.5 text-[var(--text-secondary)]"
            >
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
          <Button
            v-if="recoveryModel"
            variant="subtle"
            size="xs"
            @click="confirmUseDefaultOpen = true"
          >
            改用 Harness 默认组合
          </Button>
        </div>
      </Alert>

      <Alert
        v-if="child?.isStale"
        variant="warning"
        data-testid="child-draft-stale-banner"
        class="pointer-events-auto text-xs"
      >
        来源回答已离开当前路径，这份首问仅可查看或丢弃。
      </Alert>
      <Alert
        v-if="child?.status === 'preparing' && !child.compression"
        variant="info"
        class="pointer-events-auto text-xs"
        role="status"
      >
        {{ child.stageMessage }}
      </Alert>
      <!-- 3. 草稿同步冲突或错误提示 -->
      <Alert
        v-if="draftSlot.syncError"
        variant="warning"
        class="pointer-events-auto items-center text-xs shadow-[var(--shadow-popover)]"
      >
        <AlertTriangle :size="15" :stroke-width="1.75" class="shrink-0 text-[var(--status-warning)]" />
        <span class="min-w-0 flex-1">{{ draftSlot.syncError }}</span>
        <Button v-if="child?.conflict" size="xs" @click="branchStore.reloadChild()"
          >载入最新草稿</Button
        >
        <Button
          v-else-if="child && !child.isStale && child.hasUnsyncedText"
          size="xs"
          @click="branchStore.flushChildDraftSync(child)"
          >重试保存</Button
        >
      </Alert>

      <!-- 4. 其他分支提交错误提示 -->
      <Alert
        v-if="branchError && !showModelRecovery"
        variant="danger"
        class="pointer-events-auto items-center text-xs shadow-[var(--shadow-popover)]"
      >
        <AlertTriangle
          :size="15"
          :stroke-width="1.75"
          class="shrink-0 text-[var(--status-danger)]"
        />
        <div class="min-w-0 flex-1">
          {{ formatErrorDisplay(branchError) }}
          <details
            v-if="child && branchError.code.startsWith('SUMMARY_')"
            class="max-h-64 overflow-auto"
          >
            <summary class="cursor-pointer">设置分支摘要</summary>
            <BranchSummarySettings />
          </details>
        </div>
        <Button v-if="child?.requestId" size="xs" @click="branchStore.submitChild()"
          >继续查询</Button
        >
      </Alert>

      <!-- 5. 悬浮输入胶囊 / 展开输入卡片（仅目标框响应拖放，禁止跨面板误投） -->
      <AttachmentDropZone
        :disabled="frozen || !filesEnabled || activeRun !== null"
        :test-id="`composer-drop-zone-${paneRole}`"
        class="pointer-events-auto"
        :class="isExpanded ? 'rounded-[16px]' : 'rounded-[22px]'"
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
              : 'cursor-text rounded-[22px] bg-[var(--bg-surface)]/92 px-3 py-1.5 shadow-[var(--shadow-popover)]'
          "
          @click="!isExpanded && expandAndFocus()"
          @focusin="handleBoxFocusIn"
          @focusout="handleBoxFocusOut"
          @paste="handlePaste"
        >
          <div
            v-if="isExpanded"
            class="flex flex-wrap items-center gap-x-1.5 gap-y-1 px-1 py-1 text-xs"
            @mousedown.prevent
            @click.stop
          >
            <HarnessPicker
              v-if="firstQuestion"
              :model-value="saved.harnessId"
              :disabled="frozen || saving || isSubmitting"
              @update:model-value="selectHarness"
            />
            <span v-else class="text-[var(--text-muted)]" data-testid="composer-harness">
              {{ harnessLabel(saved.harnessId) }}
            </span>
            <span v-if="!firstQuestion" class="text-[var(--text-muted)]" aria-hidden="true">·</span>
            <div class="inline-flex min-w-0 items-center gap-1.5">
              <ModelEffortPicker
                :harness-id="saved.harnessId"
                :model="selected.model"
                :effort="selected.effort"
                compact
                light-text
                menu-side="top"
                :disabled="frozen || saving || isSubmitting"
                @update:model="selectCombo($event, selected.effort)"
                @update:effort="selectCombo(selected.model, $event)"
              />
              <span class="text-[var(--text-muted)]" aria-hidden="true">·</span>
              <VerbosityPicker
                v-model="verbosity"
                :disabled="frozen || isSubmitting"
                compact
                composer
                align="auto"
                menu-side="top"
              />
            </div>
            <Button
              v-if="needsConfirmation && selected.model && !showSetup && !repairTarget"
              size="xs"
              :disabled="frozen || saving || unavailable || mismatch"
              @click="selectCombo(selected.model, selected.effort)"
              >确认当前组合</Button
            >
          </div>
          <p v-if="isExpanded && sendGate.reasonCode === 'FILES_UNSUPPORTED'" role="alert" class="px-1 pb-1 text-xs leading-relaxed text-[var(--status-warning)]">
            {{ sendGate.message }}
          </p>
          <p v-else-if="isExpanded && access.hint" class="px-1 pb-1 text-xs text-[var(--text-muted)]">
            {{ access.hint }}
          </p>
          <p v-if="isExpanded && (currentCap?.source === 'go' || currentCap?.source === 'free')" class="px-1 pb-1 text-xs leading-relaxed text-[var(--status-warning)]">
            {{ currentCap.source === 'go' ? GO_WARNING : FREE_WARNING }}
          </p>
          <CompressionProgress
            v-if="child?.status === 'preparing' && child.compression"
            :state="child.compression"
            @cancel="branchStore.cancelPreparation()"
          />
          <CompressionProgress
            v-if="activeRun?.compression"
            :state="activeRun.compression"
            @cancel="handleCancelRun"
          />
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
              :disabled="frozen || activeRun !== null || isSubmitting"
              :compact="compact"
              @preview-attachment="handlePreviewDraftAttachment"
              @remove-upload="
                child
                  ? branchStore.removeChildUpload($event)
                  : branchStore.removeQuestionUpload(branchId, $event)
              "
              @retry-upload="
                child
                  ? branchStore.retryChildUpload($event)
                  : branchStore.retryQuestionUpload(branchId, $event)
              "
              @reselect-upload="
                child
                  ? branchStore.retryChildUpload($event.uploadId, $event.file)
                  : branchStore.retryQuestionUpload(branchId, $event.uploadId, $event.file)
              "
              @toggle-focus="
                child
                  ? branchStore.toggleChildFocusAttachment($event)
                  : branchStore.toggleQuestionFocusAttachment(branchId, $event)
              "
            />
          </div>

          <!-- 顶行：收起时显示当前节点的 Harness 与额度条 -->
          <div class="flex items-center gap-2">
            <Textarea
              ref="textareaRef"
              v-model="draft"
              :rows="1"
              :disabled="frozen || activeRun !== null"
              :placeholder="
                activeRun
                  ? '正在生成回答…'
                  : isExpanded
                    ? firstQuestion
                      ? '输入你的第一个问题…'
                      : '输入你的问题，继续沿当前分支深入探索…'
                    : '点击输入问题…'
              "
              class="min-w-0 flex-1 border-0 bg-transparent p-1 shadow-none transition-[height,padding] duration-220 ease-[cubic-bezier(0.22,1,0.36,1)] motion-reduce:transition-none focus:border-0"
              :class="
                isExpanded
                  ? (compact ? 'h-[58px]' : 'h-[72px]') + ' overflow-y-auto text-[13px] leading-5'
                  : 'h-[30px] truncate text-[15px] leading-[22px]'
              "
              @keydown="handleTextareaKeydown"
            />

            <div v-if="!isExpanded" class="flex shrink-0 items-center gap-1.5">
              <span
                class="max-w-20 truncate text-[13px] text-[var(--text-muted)]"
                data-testid="composer-harness"
              >
                {{ harnessLabel(saved.harnessId) }}
              </span>
              <UsageBar :branch-id="branchId" :harness-id="saved.harnessId" :model-id="selected.model" mode="collapsed" />

              <Button
                v-if="activeRun"
                variant="destructiveOutline"
                size="xs"
                class="text-sm"
                @click="handleCancelRun"
              >
                <Square :size="11" :stroke-width="1.75" />
                取消
              </Button>
            </div>
          </div>

          <!-- 底部操作栏：回形针多选 / 可用资料 N / 额度 / 上下文 / 发送 -->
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
            <div :class="isExpanded ? 'overflow-visible' : 'overflow-hidden'">
              <div class="flex flex-wrap items-center justify-between gap-2 border-t border-[var(--border-default)]/70 pt-2">
                <div class="flex min-w-0 flex-wrap items-center gap-1.5">
                  <!-- 回形针多选添加附件（仅后端启用 files 能力时显示） -->
                  <button
                    v-if="filesEnabled"
                    type="button"
                    data-testid="composer-attach-button"
                    :disabled="frozen || activeRun !== null || isSubmitting"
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

                  <span v-if="!compact" class="text-[11px] text-[var(--text-muted)]">
                    {{ shortcutHint }}
                  </span>
                </div>

                <div
                  data-testid="composer-right-actions"
                  class="ml-auto flex max-w-full flex-wrap items-center justify-end gap-2"
                >
                  <template v-if="isExpanded">
                    <UsageBar
                      data-testid="composer-quota"
                      :branch-id="
                        child && child.harnessId !== branchStore.combo(branchId).harnessId
                          ? null
                          : branchId
                      "
                      :harness-id="saved.harnessId"
                      :model-id="selected.model"
                      mode="expanded"
                    />
                    <ContextRemainingBadge :branch-id="child ? null : branchId" />
                  </template>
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
                    {{
                      child?.status === 'preparing' ? '准备中…' : isSubmitting ? '提交中…' : '发送'
                    }}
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
      description="确认后将把本节点的模型与思考强度切换为当前 Harness 报告的默认组合，您的草稿将继续保留，不会自动发送。"
      :detail="`目标默认组合：${recoveryModel?.label ?? 'Harness 默认'} · ${recovery.effort ?? '默认档位'}`"
      confirm-label="确认切换"
      :danger="false"
      @confirm="confirmSwitchToHarnessDefault"
    />
  </section>
</template>
