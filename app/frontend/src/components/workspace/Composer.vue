<script setup lang="ts">
import { computed, inject, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { ApiError } from '@/api/errors';
import CommandFeedback from './CommandFeedback.vue';
import {
  AlertTriangle,
  LoaderCircle,
  ArrowUp,
  Square,
} from 'lucide-vue-next';
import AttachmentDropZone from '@/components/attachments/AttachmentDropZone.vue';
import DraftAttachmentsBar from '@/components/attachments/DraftAttachmentsBar.vue';
import Alert from '@/components/ui/Alert.vue';
import Button from '@/components/ui/Button.vue';
import PulseDots from '@/components/ui/PulseDots.vue';
import { useComposerQuota } from '@/composables/useComposerQuota';
import { useWaitPhase } from '@/composables/useWaitPhase';
import ComposerWriting from './ComposerWriting.vue';
import ConfirmDialog from '@/components/modals/ConfirmDialog.vue';
import {
  buildAcceptAttribute,
  evaluateSendGate,
  generateClipboardImageName,
} from '@/engine/attachmentRules';
import {
  attachmentAccess,
  createEmptyQuestionDraftSlot,
  hasMissingAttachmentInMaterials,
} from '@/lib/attachmentHelpers';
import {
  openConnectionKey,
} from '@/composables/useConnectionSettings';
import { useAuthStore } from '@/stores/auth';
import { harnessLabel } from '@/lib/harnessLabel';
import { formatErrorDisplay } from '@/lib/errorMessages';
import ComposerOptions from './ComposerOptions.vue';
import ModelRecovery from './ModelRecovery.vue';
import CompressionProgress from './CompressionProgress.vue';
import { pushToast } from '@/lib/toast';
import { useBranchStore, useProjectStore, useRunStore, useSettingsStore } from '@/stores';
import { needsModelRecovery } from '@/stores/branch';
import type { ChildSession } from '@/composables/useChildDrafts';
import type { HomeDraft } from '@/composables/useSessionOpening';
import BranchSummarySettings from '@/components/modals/BranchSummarySettings.vue';
import type { Attachment } from '@/types/api';
import ApprovalCard from './ApprovalCard.vue';
import ContextRemainingBadge from './ContextRemainingBadge.vue';
import ComposerTools from './ComposerTools.vue';
import UsageBar from './UsageBar.vue';

const props = withDefaults(
  defineProps<{
    branchId?: string;
    homeProjectId?: string;
    child?: ChildSession;
    compact?: boolean;
    paneRole?: 'primary' | 'parent';
  }>(),
  {
    branchId: '',
    homeProjectId: undefined,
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
const home = computed<HomeDraft | undefined>(() =>
  props.homeProjectId ? (branchStore.homeDrafts[props.homeProjectId] ?? { text: '' }) : undefined,
);
function updateHome(patch: Partial<HomeDraft>) {
  if (props.homeProjectId && home.value)
    branchStore.homeDrafts[props.homeProjectId] = { ...home.value, ...patch };
}

const submission = computed(() =>
  props.child ? undefined : branchStore.submittingByBranch[props.branchId],
);
const command = computed(() => (props.child ? undefined : branchStore.commands[props.branchId]));
const preparingChild = computed(() => props.child?.status === 'preparing');
const isSubmitting = computed(() => submission.value === 'sending');
const composing = ref(false);
const identity = useAuthStore();
const waitingForSettings = computed(() => !settingsStore.isInitialized);
const blocked = computed(() => identity.masked || waitingForSettings.value);
const isApproving = ref(false);
const confirmUseDefaultOpen = ref(false);
const toolsOpen = ref(false);
const lineProbe = ref<HTMLElement | null>(null);
const wraps = ref(false);
const composerBoxRef = ref<HTMLElement | null>(null);
const textareaRef = ref<InstanceType<typeof ComposerWriting> | null>(null);
const fileInputRef = ref<HTMLInputElement | null>(null);
watch(submission, (stage) => {
  if (stage === 'accepted') toolsOpen.value = false;
});

// Reading the composer during teardown must not recreate a cleared library's drafts.
const question = computed(() =>
  props.child ? undefined : branchStore.questionDraftsByBranch[props.branchId],
);
const draftSlot = computed(
  () => props.child ?? question.value ?? createEmptyQuestionDraftSlot(props.branchId),
);
const reading = computed(() => (props.child ? undefined : branchStore.draftReads[props.branchId]));
const awaitingDraft = computed(() => !!reading.value && reading.value.status !== 'ready');
const readPhase = useWaitPhase(() =>
  reading.value?.status === 'loading' ? reading.value.started : undefined,
);
const frozen = computed(
  () =>
    !!props.child &&
    (props.child.status === 'preparing' ||
      props.child.status === 'discarding' ||
      props.child.isStale ||
      !!props.child.requestId),
);
const verbosity = computed({
  get: () =>
    home.value
      ? (home.value.verbosity ?? settingsStore.globalSettings.response_verbosity)
      : (props.child?.responseVerbosity ?? branchStore.getQuestionVerbosity(props.branchId)),
  set: (v) => {
    if (home.value) updateHome({ verbosity: v });
    else if (props.child) branchStore.setChildVerbosity(v);
    else branchStore.setQuestionVerbosity(props.branchId, v);
  },
});

const draft = computed({
  get: () =>
    isSubmitting.value
      ? ''
      : (home.value?.text ?? props.child?.question ?? branchStore.getDraft(props.branchId)),
  set: (val: string) => {
    if (home.value) updateHome({ text: val });
    else if (props.child) branchStore.updateChild({ question: val });
    else branchStore.setDraft(props.branchId, val);
  },
});

const currentMaterialsResp = computed(() => {
  if (home.value) return null;
  if (!props.child) return branchStore.getCachedMaterials(props.branchId);
  return (
    branchStore.getCachedMaterials(props.branchId, branchStore.childMaterialsQuery) ??
    branchStore.getCachedMaterials(props.branchId, {
      fork_version_id: props.child.anchor.message_version_id,
    })
  );
});
const inheritedMaterials = computed(() => currentMaterialsResp.value?.items ?? []);
// Normal reading needs only the files projected into each turn. Resolve the
// whole inherited collection when the menu or a focused attachment needs it.
watch(
  () => {
    if (home.value || props.child || (!toolsOpen.value && !draftSlot.value.focusAttachmentIds.length)) return;
    return branchStore.branchesById[props.branchId];
  },
  (detail) => {
    if (detail) void branchStore.loadBranchAttachments(detail.id);
  },
  { immediate: true },
);

const activeRun = computed(() =>
  props.child ? null : runStore.getActiveRunForBranch(props.branchId),
);
const stopId = computed(() => {
  if (props.child) return null;
  const pending = runStore.stoppingRun(props.branchId);
  if (pending) return pending;
  if (activeRun.value) return activeRun.value.run_id;
  const id = command.value?.receipt?.run_id;
  return id && !runStore.runsById[id] ? id : null;
});
const stop = computed(() => (stopId.value ? runStore.stopping[stopId.value] : undefined));
const stopPhase = useWaitPhase(() => stop.value?.started);
const pendingApproval = computed(() => activeRun.value?.pending_approval ?? null);
const branchError = computed(() =>
  props.child ? props.child.error : (branchStore.branchActionError[props.branchId] ?? null),
);

// A connection can be used before setting a global default. Commit only a complete choice.
const choosingHarness = ref<string>();
const original = computed(() => {
  if (!home.value) return props.child ?? branchStore.combo(props.branchId);
  const harnessId = settingsStore.newSessionHarnessId ?? '';
  return home.value.choice ?? { harnessId, ...settingsStore.newSessionCombo(harnessId) };
});
const saved = computed(() =>
  choosingHarness.value
    ? { harnessId: choosingHarness.value, model: null, effort: null }
    : original.value,
);
const firstQuestion = computed(
  () => !!home.value || !!props.child || branchStore.canChooseHarness(props.branchId),
);
const openConnection = inject(openConnectionKey, null);
const demo = computed(
  () => identity.view?.state === 'authenticated' && identity.view.user.role === 'demo',
);
const canStop = computed(() => !demo.value || activeRun.value?.can_cancel === true);
const canApprove = computed(() => !demo.value || pendingApproval.value?.can_approve === true);
const configurable = computed(() => {
  const viewer = identity.view;
  if (viewer?.state !== 'authenticated' || demo.value) return [];
  return (settingsStore.accountCapabilities?.harnesses ?? [])
    .filter((h) => h.global_enabled || viewer.permissions.includes('harness.manage'))
    .map((h) => h.harness_id);
});
const pendingCatalog = computed(() => {
  const id = saved.value.harnessId;
  const entries = id ? [settingsStore.registered.get(id)] : [...settingsStore.registered.values()];
  return entries.some(
    (entry) =>
      entry?.global_enabled &&
      entry.personal_enabled &&
      (entry.catalog_state === 'loading' || entry.catalog_state === 'refreshing'),
  );
});
const showSetup = computed(
  () =>
    settingsStore.isInitialized &&
    firstQuestion.value &&
    !pendingCatalog.value &&
    !settingsStore.askableHarnessIds.length,
);
const repairTarget = computed(() => {
  const id = saved.value.harnessId;
  return id &&
    settingsStore.isInitialized &&
    !activeRun.value &&
    !pendingCatalog.value &&
    !settingsStore.askableHarnessIds.includes(id)
    ? id
    : null;
});
watch(
  () => firstQuestion.value && (props.homeProjectId || props.branchId),
  (id) => {
    if (id && !branchStore.activeSession && window.matchMedia?.('(pointer: fine)').matches) {
      void nextTick(() => textareaRef.value?.focus());
    }
  },
  { immediate: true },
);
watch(
  () => branchStore.activeSession,
  (current, prior) => {
    if (
      current ||
      prior?.branch !== props.branchId ||
      branchStore.sessions[prior.project] ||
      props.child
    )
      return;
    const el = textareaRef.value?.el;
    if (!el || el.closest('[inert]:not([inert="false"])')) return;
    el.focus({ preventScroll: true });
    if (prior.text && prior.selection && el.value.endsWith(prior.text)) {
      const offset = el.value.length - prior.text.length;
      el.setSelectionRange(offset + prior.selection[0], offset + prior.selection[1]);
    }
  },
  { flush: 'post' },
);
const pendingModel = ref<string | null>(null);
const saving = ref(false);
let choiceScope = 0;
onBeforeUnmount(() => choiceScope++);
watch([() => props.branchId, () => props.child?.key, () => props.homeProjectId, firstQuestion], () => {
  choiceScope++;
  choosingHarness.value = undefined;
  pendingModel.value = null;
});
const selected = computed(() =>
  pendingModel.value ? { ...saved.value, model: pendingModel.value, effort: null } : saved.value,
);
const caps = computed(() => settingsStore.harness(saved.value.harnessId));
const currentCap = computed(() =>
  settingsStore.modelsFor(saved.value.harnessId).find((m) => m.id === selected.value.model),
);
useComposerQuota(() => saved.value.harnessId, currentCap, toolsOpen);
const needsConfirmation = computed(
  () =>
    settingsStore.needsFirstUseConfirmation,
);
function availableChoice(id: string, model: string | null, effort: string | null) {
  return settingsStore.modelsFor(id).find(
    (m) => m.id === model && (effort === null || m.efforts.some((e) => e.value === effort)),
  );
}
const recovery = computed(() => settingsStore.defaultsFor(saved.value.harnessId));
const recoveryModel = computed(() => {
  const { model, effort } = recovery.value;
  if (model === selected.value.model && effort === selected.value.effort) return;
  return availableChoice(saved.value.harnessId, model, effort);
});
const resolving = ref(false);
const lookupFailed = ref(false);
const connectionCheck = ref<symbol>();
function discardConnectionCheck() {
  connectionCheck.value = undefined;
}
onBeforeUnmount(discardConnectionCheck);
watch(
  [
    () => props.branchId,
    () => props.child?.key,
    () => props.homeProjectId,
    () => selected.value.harnessId,
    () => selected.value.model,
    () => selected.value.effort,
  ],
  discardConnectionCheck,
  { flush: 'sync' },
);
watch(
  [
    () => saved.value.harnessId,
    () => selected.value.model,
    () => caps.value?.catalog?.revision,
    connectionCheck,
  ],
  (_, __, cleanup) => {
    if (connectionCheck.value) return;
    let active = true;
    cleanup(() => {
      active = false;
    });
    const pending = settingsStore.resolveModels(saved.value.harnessId, selected.value.model);
    lookupFailed.value = false;
    resolving.value = !!pending;
    void pending?.then((ok) => {
      if (!active) return;
      lookupFailed.value = !ok;
      resolving.value = false;
    });
  },
  { immediate: true },
);
const unavailable = computed(() => !!selected.value.model && !currentCap.value?.available);
const connectionError = computed(() => {
  const model = currentCap.value;
  if (model?.catalog_state === 'failed' || model?.catalog_state === 'stale')
    return model.catalog_error ?? 'CATALOG_UNAVAILABLE';
  return undefined;
});
const mismatch = computed(() =>
  currentCap.value?.supports_effort
    ? selected.value.effort !== null &&
      !currentCap.value.efforts.some((e) => e.value === selected.value.effort)
    : !!currentCap.value && selected.value.effort !== null,
);
async function selectHarness(id: string) {
  if (id === saved.value.harnessId || saving.value || isSubmitting.value) return;
  if (choosingHarness.value && id === original.value.harnessId) {
    choosingHarness.value = undefined;
    pendingModel.value = null;
    return;
  }
  const branchId = props.branchId;
  const scope = choiceScope;
  saving.value = true;
  try {
    const pending = settingsStore.resolveModels(id, settingsStore.newSessionCombo(id).model);
    if (pending) {
      await pending;
      if (scope !== choiceScope || !firstQuestion.value || isSubmitting.value) return;
    }
    const { model, effort } = settingsStore.newSessionCombo(id);
    if (!model || !availableChoice(id, model, effort)) {
      const empty = { harnessId: id, model: null, effort: null };
      if (home.value) updateHome({ choice: empty });
      else if (props.child) branchStore.updateChild(empty);
      else choosingHarness.value = id;
      pendingModel.value = null;
      return;
    }
    if (home.value) updateHome({ choice: { harnessId: id, model, effort } });
    else if (props.child) branchStore.setChildHarness(id);
    else await branchStore.saveCombo(branchId, model, effort, id);
    if (scope === choiceScope) {
      choosingHarness.value = undefined;
      pendingModel.value = null;
    }
  } catch (err) {
    await branchStore.refreshBranchIfLoaded(branchId);
    pushToast(err instanceof Error ? err.message : '切换 Harness 失败', { variant: 'danger' });
  } finally {
    saving.value = false;
  }
}
async function selectCombo(model: string | null, effort: string | null) {
  if (!model) return false;
  if (saving.value) return false;
  const id = saved.value.harnessId;
  const cap = settingsStore.modelsFor(id).find((m) => m.id === model);
  if (!cap?.available) return false;
  if (cap.supports_effort && effort !== null && !cap.efforts.some((e) => e.value === effort)) {
    pendingModel.value = model;
    return false;
  }
  saving.value = true;
  try {
    const selection = { model, effort: cap.supports_effort ? effort : null };
    if (home.value) updateHome({ choice: { harnessId: saved.value.harnessId, ...selection } });
    else if (props.child) branchStore.updateChild(selection);
    else
      await branchStore.saveCombo(props.branchId, model, selection.effort, choosingHarness.value);
    choosingHarness.value = undefined;
    pendingModel.value = null;
    if (needsConfirmation.value)
      await settingsStore.confirmChoice(id, model, selection.effort);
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
const needsTarget = computed(() => firstQuestion.value &&
  (!saved.value.harnessId || !selected.value.model || mismatch.value || unavailable.value));
const filesEnabled = computed(() => !needsTarget.value && access.value.uploadExtensions.length > 0);
const repairReason = computed(() => {
  if (demo.value) return '请联系分享者检查开放的模型，或在其他可用的 Harness 中开始新对话。';
  const entry = repairTarget.value && settingsStore.registered.get(repairTarget.value);
  if (!entry) return '这个 Harness 未注册。';
  if (!entry.global_enabled) return '管理员已全局停用。';
  if (!entry.personal_enabled) return '你已停用这个 Harness。';
  if (entry.available) return '请在设置中勾选要使用的模型。';
  if (entry.reason === 'CATALOG_UNAVAILABLE') return '未能获取模型目录，请稍后检查连接。';
  if (entry.reason === 'DISCONNECTED') return '请在设置中检查已启用的连接和模型。';
  return (
    entry.connection_message ||
    (entry.reason === 'LOGIN_REQUIRED'
      ? '请检查账号连接或重新登录。'
      : '请联系管理员检查程序状态。')
  );
});
const options = ref<InstanceType<typeof ComposerOptions>>();
async function chooseTarget(forceHarness = false) {
  toolsOpen.value = false;
  await nextTick();
  const harness = forceHarness || !saved.value.harnessId || repairTarget.value;
  options.value?.openPicker(harness ? 'harness' : mismatch.value ? 'effort' : 'model');
}
const filesLocked = computed(() =>
  blocked.value || (!home.value && (props.child ? frozen.value : branchStore.questionFilesLocked(props.branchId))),
);
const acceptAttr = computed(() => buildAcceptAttribute(access.value.uploadExtensions));
const attachHint = computed(() => {
  if (filesLocked.value) return '当前草稿暂时无法添加附件';
  if (needsTarget.value) return '请先选好 Harness、模型和思考强度';
  if (!filesEnabled.value) return '当前 Harness 暂不支持上传文件，请在设置中检查连接或附件读取能力';
  return '添加附件（支持多选、拖入或粘贴截图）';
});

const hasAttachmentsOrFocus = computed(
  () => draftSlot.value.uploads.length > 0 || draftSlot.value.focusAttachmentIds.length > 0,
);

const hasQuestion = computed(() => !!draft.value.trim());
const stacked = computed(() => draft.value.includes('\n') || wraps.value);
const stopping = computed(
  () => activeRun.value?.visible_status === 'cancelling' || (!!stop.value && !stop.value.retry),
);
const needsDraftRetry = computed(() => {
  if (props.child) return false;
  const slot = question.value;
  return (
    awaitingDraft.value ||
    slot?.conflict !== undefined ||
    (!!slot?.syncError && (slot.hasUnsyncedText || slot.hasUnsyncedFocus))
  );
});

// 始终用两侧按钮之间的宽度判断能否同行。切到通栏后不能用变宽的文字区反推。
let observer: ResizeObserver | undefined;
function measureLine() {
  const el = lineProbe.value;
  if (!el) return;
  wraps.value = el.offsetHeight > parseFloat(getComputedStyle(el).lineHeight) + 1;
}
onMounted(() => {
  if (!lineProbe.value || typeof ResizeObserver === 'undefined') return;
  observer = new ResizeObserver(measureLine);
  observer.observe(lineProbe.value);
});
onBeforeUnmount(() => observer?.disconnect());

const modelError = computed(() => {
  if (props.child) {
    const error = props.child.error;
    return error && needsModelRecovery(error.code) ? error : null;
  }
  const banner = branchStore.modelRecoveryBanner;
  return banner?.branchId === props.branchId ? banner : null;
});
const showModelRecovery = computed(() => {
  if (!settingsStore.isInitialized || showSetup.value || repairTarget.value) return false;
  if (connectionCheck.value) return true;
  return (
    !pendingCatalog.value &&
    !resolving.value &&
    (unavailable.value || !!connectionError.value || !!modelError.value)
  );
});

watch(
  [() => props.branchId, () => props.child?.key, firstQuestion, () => props.homeProjectId],
  ([id], [prevId, previousChild]) => {
    if (!previousChild && prevId && id !== prevId) void branchStore.flushQuestionDraftSync(prevId);
    toolsOpen.value = false;
  },
);

function focusInput() {
  emit('activate-pane');
  void nextTick(() => textareaRef.value?.el?.focus({ preventScroll: true }));
}

function activateComposer() {
  emit('activate-pane');
  if (reading.value?.status === 'failed') void branchStore.loadBranchDrafts(props.branchId);
}

function handleBoxFocusOut(event: FocusEvent) {
  const nextTarget = event.relatedTarget as Node | null;
  if (nextTarget && composerBoxRef.value?.contains(nextTarget)) {
    return;
  }
  if (submission.value !== 'sending' && draftSlot.value.hasUnsyncedText) {
    if (props.child) void branchStore.flushChildDraftSync(props.child);
    else void branchStore.flushQuestionDraftSync(props.branchId);
  }
}

function finishEditing() {
  const focused = document.activeElement;
  if (focused instanceof HTMLElement && composerBoxRef.value?.contains(focused)) {
    focused.blur();
  }
  toolsOpen.value = false;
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
      : !!stopId.value ||
        !!command.value ||
        !!branchStore.loadErrors[props.branchId] ||
        branchStore.versionBusy(props.branchId),
    isPreparing: frozen.value,
    filesBlockedMessage: access.value.blocked,
    isModelBlocked: isModelBlocked.value,
    isSubmitting: isSubmitting.value,
  }),
);

const sendHint = computed(() => {
  if (blocked.value) return '';
  if (activeRun.value || command.value || frozen.value || props.child?.conflict) return '';
  if (sendGate.value.reasonCode === 'MODEL_BLOCKED') {
    if (showSetup.value || repairTarget.value || showModelRecovery.value || saving.value) return '';
    if (!selected.value.model || mismatch.value) {
      return '请在提问选项中选择模型和思考强度。';
    }
    return '';
  }
  return sendGate.value.message;
});

function openFromHome(files?: readonly File[]) {
  if (!props.homeProjectId || branchStore.activeSession) return;
  const { harnessId, model, effort } = saved.value;
  void branchStore.beginSession(props.homeProjectId, harnessId, false, {
    choice: { harnessId, model, effort },
    verbosity: verbosity.value,
    files,
  });
}

function handleIncomingFiles(files: readonly File[]) {
  if (blocked.value) return;
  if (needsTarget.value) return void chooseTarget();
  if (filesLocked.value || !filesEnabled.value) {
    pushToast('暂时无法添加附件，请先选好模型或等待发送完成。', { variant: 'warning' });
    return;
  }
  if (home.value) return openFromHome(files);
  focusInput();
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
  if (blocked.value) return;
  if (needsTarget.value) return void chooseTarget();
  if (filesLocked.value || !filesEnabled.value) return;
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
  if (filesLocked.value || !filesEnabled.value) return;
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
    sourceLabel: payload.isDraftOwn ? '本次添加（未发送）' : '上文带入',
    canFocusInTarget: !filesLocked.value,
    targetComposerBranchId: props.branchId,
    targetChildKey: props.child?.key,
    isHistorical: false,
    anchorRect: payload.rect,
  });
}

// This intent lives only in this composer and ends before the existing idempotent submit.
const projects = useProjectStore();
const checkingTarget = ref<symbol>();
function cancelCheck() {
  checkingTarget.value = undefined;
}
onBeforeUnmount(cancelCheck);
watch(
  () =>
    checkingTarget.value
      ? JSON.stringify([
          props.branchId,
          props.homeProjectId,
          props.child?.key,
          projects.libraryId,
          branchStore.branchesById[props.branchId]?.current_tip_version_id,
          identity.view?.state === 'authenticated' ? identity.view.user.id : null,
          draft.value,
          selected.value.harnessId,
          selected.value.model,
          selected.value.effort,
          verbosity.value,
          settingsStore.globalSettings.search_enabled,
          blocked.value,
          draftSlot.value.focusAttachmentIds,
          draftSlot.value.uploads.map((u) => u.uploadId),
        ])
      : null,
  (value, prior) => {
    if (value && prior) cancelCheck();
  },
  { flush: 'sync' },
);

async function handleSend() {
  if (checkingTarget.value) return;
  if (composing.value || blocked.value || activeRun.value || command.value || needsDraftRetry.value)
    return;
  if (needsTarget.value) return void chooseTarget();
  if (!sendGate.value.allowed) {
    if (sendGate.value.reasonCode === 'EMPTY_QUESTION' && hasAttachmentsOrFocus.value) {
      focusInput();
    } else if (sendGate.value.message) {
      pushToast(sendGate.value.message, { variant: 'warning', durationMs: 2400 });
    }
    return;
  }
  const { harnessId, model } = selected.value;
  if (model && currentCap.value?.catalog_state && currentCap.value.catalog_state !== 'ready') {
    const intent = Symbol();
    checkingTarget.value = intent;
    try {
      const ready = await settingsStore.prepareModel(harnessId, model);
      if (checkingTarget.value !== intent) return;
      if (
        !ready ||
        !sendGate.value.allowed ||
        needsTarget.value ||
        needsDraftRetry.value ||
        composing.value ||
        blocked.value ||
        activeRun.value ||
        command.value
      ) {
        pushToast('模型或对话状态已变化，草稿已保留。', { variant: 'warning' });
        return;
      }
    } catch (err) {
      if (checkingTarget.value === intent)
        pushToast(err instanceof ApiError ? err.message : '未能确认当前模型，草稿已保留。', {
          variant: 'warning',
        });
      return;
    } finally {
      if (checkingTarget.value === intent) cancelCheck();
    }
  }
  if (home.value) return openFromHome();
  const branchId = props.branchId;
  if (props.child) {
    await branchStore.submitChild();
    return;
  }
  emit('submitting', branchId, true);
  try {
    await branchStore.submitQuestion(branchId);
  } catch (err) {
    if (branchStore.commands[branchId]?.stage === 'uncertain' || props.branchId !== branchId)
      return;
    const message = err instanceof Error ? err.message : '发送提问失败';
    pushToast(message, { variant: 'danger' });
  } finally {
    emit('submitting', branchId, false);
  }
}

async function handleCancelRun() {
  const id = stopId.value;
  if (!id || stopping.value || !canStop.value) return;
  try {
    await runStore.cancelRun(id, props.branchId);
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '停止生成失败', { variant: 'danger' });
  }
}

async function handleApprovalReply(decision: 'allow_once' | 'deny') {
  if (!canApprove.value) return;
  const approval = pendingApproval.value;
  if (!approval) return;
  isApproving.value = true;
  try {
    await runStore.replyApproval(approval.approval_id, approval.run_id, decision);
    pushToast(decision === 'allow_once' ? '已允许本次操作' : '已拒绝该操作', {
      variant: decision === 'allow_once' ? 'success' : 'info',
    });
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '提交确认结果失败', { variant: 'danger' });
  } finally {
    isApproving.value = false;
  }
}

async function handleRetryConnection() {
  if (connectionCheck.value || demo.value) return;
  const check = Symbol();
  connectionCheck.value = check;
  const { harnessId, model } = selected.value;
  const priorError = modelError.value;
  try {
    await settingsStore.recheckConnection(harnessId, model);
    if (connectionCheck.value !== check) return;
    const res = caps.value;
    if (
      res?.connection_status === 'connected' &&
      currentCap.value?.available &&
      (!currentCap.value.catalog_state || currentCap.value.catalog_state === 'ready') &&
      !mismatch.value
    ) {
      if (priorError && priorError === modelError.value && !props.child)
        branchStore.clearModelRecoveryBanner();
      pushToast('连接正常', { variant: 'success' });
    } else {
      pushToast(res?.connection_message || '当前所选模型仍不可用，请检查 Harness 设置', {
        variant: 'danger',
      });
    }
  } catch (err) {
    if (connectionCheck.value === check)
      pushToast(err instanceof ApiError ? err.message : '检查连接失败', { variant: 'danger' });
  } finally {
    if (connectionCheck.value === check) discardConnectionCheck();
  }
}

async function confirmSwitchToHarnessDefault() {
  try {
    if (!(await selectCombo(recovery.value.model, recovery.value.effort))) return;
    branchStore.clearModelRecoveryBanner();
    confirmUseDefaultOpen.value = false;
    pushToast('已切换到默认模型', { variant: 'success' });
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '切换默认模型失败', { variant: 'danger' });
  }
}

function handleTextareaKeydown(event: KeyboardEvent) {
  if (event.isComposing || event.keyCode === 229) return;
  const shortcut = settingsStore.localPrefs.sendShortcut;
  if (shortcut === 'enter') {
    if (event.key === 'Enter' && !event.shiftKey && !event.ctrlKey && !event.metaKey) {
      event.preventDefault();
      if (!event.repeat) void handleSend();
    }
  } else if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) {
    event.preventDefault();
    if (!event.repeat) void handleSend();
  }
}

defineExpose({
  focus: focusInput,
  finishEditing,
});
</script>

<template>
  <section
    aria-label="对话输入区"
    data-testid="composer-section"
    :data-branch-id="branchId || undefined"
    class="pointer-events-none relative shrink-0"
    :class="compact ? 'px-3.5 pb-3' : 'px-4 pb-4 sm:px-6'"
  >
    <div
      class="mx-auto max-h-[30dvh] w-full space-y-2 overflow-y-auto pb-2 empty:hidden"
      style="max-width: var(--reading-max-width)"
    >
      <CommandFeedback v-if="command" :action="command" />
      <div
        v-if="stop?.retry || (stopPhase === 'long' && stopId)"
        role="status"
        class="pointer-events-auto flex items-center justify-end gap-2 text-xs text-[var(--text-secondary)]"
      >
        <span v-if="stop?.retry">不确定是否已停止，请重试</span>
        <Button
          v-if="stopPhase === 'long' && stopId"
          size="xs"
          variant="outline"
          @click="runStore.resyncRunSnapshot(stopId)"
          >重新查询</Button
        >
      </div>
      <!-- 1. 工具审批卡片 -->
      <div v-if="pendingApproval" class="pointer-events-auto">
        <ApprovalCard
          :approval="pendingApproval"
          :readonly="!canApprove"
          :submitting="isApproving"
          @reply="handleApprovalReply"
        />
      </div>

      <div
        v-if="showSetup || repairTarget"
        data-testid="harness-setup"
        class="pointer-events-auto flex flex-wrap items-center justify-between gap-2 rounded-[var(--radius-lg)] border border-[var(--border-default)] bg-[var(--bg-surface)] px-3 py-2.5 text-xs text-[var(--text-secondary)] shadow-[var(--shadow-popover)]"
      >
          <span v-if="repairTarget"
            >当前对话的 {{ harnessLabel(repairTarget) }} 暂不可用。{{ repairReason }}</span
          >
          <span v-else>{{
            configurable.length
              ? '还没有可用的 Harness。前往配置连接后即可提问，输入的内容会保留。'
              : '还没有可用的 Harness，请联系管理员。你输入的内容会保留。'
          }}</span>
          <div class="flex flex-wrap gap-2">
            <Button
              v-if="firstQuestion && repairTarget && settingsStore.askableHarnessIds.length"
              size="sm"
              variant="subtle"
              @click="chooseTarget(true)"
              >换个 Harness</Button
            >
            <Button
              v-for="key in configurable.filter((id) => !repairTarget || repairTarget === id)"
              :key="key"
              variant="subtle"
              size="sm"
              @click="openConnection?.({ harness: key })"
            >
              {{
                repairTarget
                  ? settingsStore.registered.get(key)?.reason === 'LOGIN_REQUIRED'
                    ? '修复连接'
                    : '检查设置'
                  : '配置 ' + harnessLabel(key)
              }}
            </Button>
          </div>
      </div>

      <ModelRecovery
        v-if="showModelRecovery"
        :key="child?.key ?? homeProjectId ?? branchId"
        :readonly="demo"
        :choice="selected"
        :error="modelError?.message"
        :unavailable="unavailable"
        :connection-error="connectionError"
        :checking="!!connectionCheck"
        :lookup-failed="lookupFailed"
        :disabled="frozen || saving || isSubmitting"
        :has-default="!!recoveryModel"
        @switch="selectCombo"
        @choose="chooseTarget()"
        @check="handleRetryConnection"
        @use-default="confirmUseDefaultOpen = true"
      />

      <Alert
        v-if="child?.isStale"
        variant="warning"
        data-testid="child-draft-stale-banner"
        class="pointer-events-auto text-xs"
      >
        这条分支引用的回答已经不是最新版本，这段草稿只能查看或丢弃。
      </Alert>
      <span v-if="child?.status === 'preparing' && !child.compression" class="sr-only" role="status">
        {{ child.stageMessage }}
      </span>
      <div
        v-if="question && question.conflict !== undefined"
        role="status"
        class="pointer-events-auto space-y-2 rounded-[var(--radius-lg)] bg-[var(--bg-surface)] p-3 text-xs text-[var(--text-secondary)]"
      >
        <p>尚未保存。{{ question.syncError }}</p>
        <p v-if="question.conflict" class="max-h-20 overflow-auto whitespace-pre-wrap break-all">
          最新草稿：{{ question.conflict.question || '（无文字）' }}
        </p>
        <div class="flex flex-wrap gap-2">
          <Button
            size="xs"
            variant="secondary"
            @click="branchStore.resolveDraftConflict(branchId, false)"
            >载入最新草稿</Button
          >
          <Button
            size="xs"
            variant="outline"
            @click="branchStore.resolveDraftConflict(branchId, true)"
            >保留本页文字并保存</Button
          >
        </div>
      </div>
      <!-- 3. 草稿同步冲突或错误提示 -->
      <Alert
        v-else-if="draftSlot.syncError"
        variant="warning"
        class="pointer-events-auto items-center text-xs shadow-[var(--shadow-popover)]"
      >
        <AlertTriangle
          :size="15"
          :stroke-width="1.75"
          class="shrink-0 text-[var(--status-warning)]"
        />
        <span class="min-w-0 flex-1">{{ child ? '' : '尚未保存。' }}{{ draftSlot.syncError }}</span>
        <Button v-if="child?.conflict" size="xs" @click="branchStore.reloadChild()"
          >载入最新草稿</Button
        >
        <Button
          v-else-if="needsDraftRetry"
          size="xs"
          @click="branchStore.flushQuestionDraftSync(branchId)"
          >重试保存</Button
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
            v-if="
              child && ['SUMMARY_NOT_CONFIGURED', 'SUMMARY_UNAVAILABLE'].includes(branchError.code)
            "
            class="max-h-64 overflow-auto"
          >
            <summary class="cursor-pointer">设置长对话自动总结</summary>
            <BranchSummarySettings />
          </details>
        </div>
        <Button v-if="child?.requestId" size="xs" @click="branchStore.submitChild()"
          >重新查询</Button
        >
      </Alert>

      <CompressionProgress
        v-if="activeRun?.compression"
        class="pointer-events-auto rounded-lg bg-[var(--bg-surface)] px-3 shadow-[var(--shadow-popover)]"
        :state="activeRun.compression"
        :readonly="!canStop"
        @cancel="handleCancelRun"
      />
    </div>

    <div class="mx-auto w-full" style="max-width: var(--reading-max-width)">
      <AttachmentDropZone
        :disabled="filesLocked || !filesEnabled"
        :test-id="`composer-drop-zone-${paneRole}`"
        class="rounded-[28px]"
        @files-dropped="handleIncomingFiles"
      >
        <div
          ref="composerBoxRef"
          data-testid="composer-box"
          class="composer-box composer-surface pointer-events-auto relative"
          @focusin="activateComposer"
          @focusout="handleBoxFocusOut"
          @paste="handlePaste"
        >
          <p
            v-if="sendHint"
            role="status"
            class="px-2 pb-1 text-[13px] text-[var(--status-warning)]"
          >
            {{ sendHint }}
          </p>
          <p v-else-if="!waitingForSettings && access.hint" class="px-2 pb-1 text-[13px] text-[var(--text-muted)]">
            {{ access.hint }}
          </p>
          <CompressionProgress
            v-if="child?.status === 'preparing' && child.compression"
            :state="child.compression"
            @cancel="branchStore.cancelPreparation()"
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

          <div v-if="hasAttachmentsOrFocus" class="mb-2 max-h-[18dvh] overflow-y-auto">
            <DraftAttachmentsBar
              :files="caps?.files"
              :model-files="currentCap?.files"
              :uploads="draftSlot.uploads"
              :focus-attachment-ids="draftSlot.focusAttachmentIds"
              :inherited-materials="inheritedMaterials"
              :disabled="filesLocked"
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

          <div class="composer-layout" :class="{ stacked }">
            <!-- 隐形测量行始终占用中间一列，按钮换行时可写宽度的判断标准不变。 -->
            <span
              ref="lineProbe"
              aria-hidden="true"
              class="composer-text line-probe"
              :data-value="draft.includes('\n') ? '' : draft"
            />
            <ComposerWriting
              ref="textareaRef"
              v-model="draft"
              :disabled="frozen"
              :readonly="isSubmitting || awaitingDraft"
              :loading="readPhase !== 'idle' && readPhase !== 'immediate' && !isSubmitting"
              :placeholder="isSubmitting || awaitingDraft ? '' : undefined"
              @compositionstart="composing = true"
              @compositionend="composing = false"
              @keydown="handleTextareaKeydown"
            />
            <div
              v-if="!waitingForSettings && needsConfirmation && selected.model && !showSetup && !repairTarget"
              class="first-use col-span-full flex flex-wrap items-center gap-2 px-2 pt-1 text-xs text-[var(--text-secondary)]"
            >
              <span>
                首次使用请确认：{{ harnessLabel(saved.harnessId) + ' · ' }}{{ currentCap?.label ?? selected.model }} ·
                {{ selected.effort ?? '默认思考强度' }}，可在提问选项中改选
              </span>
              <Button
                size="xs"
                :disabled="frozen || !!activeRun || saving || unavailable || mismatch"
                @click="selectCombo(selected.model, selected.effort)"
                >确认使用</Button
              >
            </div>
            <div class="composer-footer">
              <div class="composer-left">
                <ComposerTools
                  v-model:open="toolsOpen"
                  :disabled="filesLocked || (!needsTarget && !filesEnabled)"
                  :attach-hint="attachHint"
                  :materials-count="inheritedMaterials.length ? currentMaterialsResp?.available_count : undefined"
                  @attach="handleOpenFilePicker"
                  @open-materials="emit('open-materials')"
                >
                  <template #context>
                    <ContextRemainingBadge :branch-id="child || home ? null : branchId">—</ContextRemainingBadge>
                  </template>
                  <template #quota>
                    <UsageBar
                      mode="summary"
                      :harness-id="saved.harnessId"
                      :model-id="selected.model"
                    />
                  </template>
                </ComposerTools>
              </div>
              <div
                data-testid="composer-right-actions"
                class="composer-right flex min-w-0 items-center justify-end gap-2"
              >
                <ComposerOptions
                  v-if="!isSubmitting"
                  ref="options"
                  :key="child?.key ?? homeProjectId ?? branchId"
                  v-model:verbosity="verbosity"
                  :harness-id="saved.harnessId"
                  :can-change-harness="firstQuestion"
                  :model="selected.model"
                  :effort="selected.effort"
                  :disabled="frozen || blocked"
                  :saving="saving"
                  @update:harness-id="selectHarness"
                  @update:model="selectCombo($event, selected.effort)"
                  @update:effort="selectCombo(selected.model, $event)"
                />
                <Button
                  v-if="stopId"
                  data-testid="composer-stop-button"
                  size="icon"
                  class="size-9 rounded-full focus-visible:ring-2 focus-visible:ring-[var(--accent-primary)]"
                  :disabled="stopping || !canStop"
                  :aria-label="stopping ? '正在停止生成' : stop?.retry ? '重试停止' : '停止生成'"
                  :aria-busy="stopping"
                  :title="stopping ? '正在停止生成' : '停止生成'"
                  @click="handleCancelRun"
                >
                  <LoaderCircle
                    v-if="stopping"
                    :size="17"
                    aria-hidden="true"
                    class="motion-safe:animate-spin"
                  />
                  <Square v-else :size="14" fill="currentColor" aria-hidden="true" />
                </Button>
                <Button
                  v-else-if="checkingTarget"
                  size="icon"
                  class="size-9 rounded-full"
                  aria-label="取消等待发送"
                  aria-busy="true"
                  title="正在核对模型，点击取消发送"
                  @click="cancelCheck"
                >
                  <PulseDots />
                </Button>
                <Button
                  v-else-if="hasQuestion || hasAttachmentsOrFocus || isSubmitting || preparingChild"
                  size="icon"
                  class="size-9 rounded-full focus-visible:ring-2 focus-visible:ring-[var(--accent-primary)]"
                  data-testid="composer-send-button"
                  :disabled="(!sendGate.allowed && !(needsTarget && hasQuestion)) || needsDraftRetry || blocked || composing || saving"
                  :aria-busy="isSubmitting || preparingChild"
                  :aria-label="
                    command?.stage === 'uncertain'
                      ? '不确定是否已发送'
                      : isSubmitting || preparingChild
                        ? '提交中'
                        : '发送问题'
                  "
                  :title="needsDraftRetry ? '请先重试保存草稿' : (sendGate.message ?? '发送问题')"
                  @click="handleSend"
                >
                  <AlertTriangle
                    v-if="command?.stage === 'uncertain'"
                    :size="17"
                    aria-hidden="true"
                  />
                  <PulseDots v-else-if="isSubmitting || preparingChild" />
                  <ArrowUp v-else :size="20" :stroke-width="2.5" aria-hidden="true" />
                </Button>
              </div>
            </div>
          </div>
        </div>
      </AttachmentDropZone>
    </div>

    <!-- 显式确认改用默认模型弹窗 -->
    <ConfirmDialog
      v-model:open="confirmUseDefaultOpen"
      title="改用默认模型"
      description="将当前对话切换为该 Harness 的默认模型和思考强度。你已输入的内容会保留，不会自动发送。"
      :detail="`切换后使用：${recoveryModel?.label ?? '默认模型'} · ${recovery.effort ?? '默认思考强度'}`"
      confirm-label="确认切换"
      :danger="false"
      @confirm="confirmSwitchToHarnessDefault"
    />
  </section>
</template>

<style scoped>
.composer-box {
  container-type: inline-size;
}

.composer-layout {
  position: relative;
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  align-items: center;
  gap: 0.5rem;
}

.composer-text {
  font-size: var(--composer-font-size);
  line-height: 1.5;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.line-probe {
  position: absolute;
  inset: 0 0 auto;
  grid-column: 2 / 3;
  max-height: 2lh;
  overflow: hidden;
  visibility: hidden;
  pointer-events: none;
}

.line-probe::before {
  content: attr(data-value);
}

.stacked .writing {
  grid-column: 1 / -1;
  margin: 0.25rem 0.5rem 0;
}

.composer-footer {
  display: contents;
}

.composer-left {
  grid-column: 1;
}

.composer-right {
  grid-column: 3;
}

.composer-layout:not(.stacked) :is(.composer-left, .composer-right) {
  grid-row: 1;
}

.composer-layout .first-use {
  grid-row: 1;
}

.composer-layout:has(.first-use) .writing,
.composer-layout:not(.stacked):has(.first-use) :is(.composer-left, .composer-right) {
  grid-row: 2;
}

.composer-footer {
  /* 只放大输入区内的共用控件，保持设置页和重新生成菜单的字号。 */
  --text-xs: 13px;
  --text-xs--line-height: 1.4;
}

/* 侧栏加宽且分栏拖到极限时，优先保留完整的文字编辑行。 */
@container (width < 15rem) {
  .composer-layout {
    display: flex;
    flex-wrap: wrap;
  }

  .composer-layout .writing {
    order: -1;
    flex-basis: 100%;
    margin: 0.25rem 0.5rem 0;
  }

  .composer-layout .first-use {
    order: -2;
  }

  .composer-right {
    flex-wrap: wrap;
    margin-left: auto;
  }
}
</style>
