<script setup lang="ts">
import { computed, inject, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import CommandFeedback from './CommandFeedback.vue';
import {
  AlertTriangle,
  LoaderCircle,
  Files,
  Paperclip,
  RefreshCw,
  ArrowUp,
  Plus,
  Square,
} from 'lucide-vue-next';
import AttachmentDropZone from '@/components/attachments/AttachmentDropZone.vue';
import DraftAttachmentsBar from '@/components/attachments/DraftAttachmentsBar.vue';
import Alert from '@/components/ui/Alert.vue';
import Button from '@/components/ui/Button.vue';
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
import { GO_WARNING } from '@/lib/opencode';
import {
  type ConnectionPage,
  localClient,
  openConnectionKey,
  supportsRemoteManagement,
} from '@/composables/useConnectionSettings';
import { useAuthStore } from '@/stores/auth';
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
import type { HomeDraft } from '@/composables/useSessionOpening';
import BranchSummarySettings from '@/components/modals/BranchSummarySettings.vue';
import type { Attachment } from '@/types/api';
import ApprovalCard from './ApprovalCard.vue';
import ContextRemainingBadge from './ContextRemainingBadge.vue';
import VerbosityPicker from './VerbosityPicker.vue';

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
const isSubmitting = computed(() => submission.value === 'sending');
const composing = ref(false);
const offline = ref(navigator.onLine === false);
function connectivity() {
  offline.value = navigator.onLine === false;
}
onMounted(() => {
  window.addEventListener('online', connectivity);
  window.addEventListener('offline', connectivity);
});
onBeforeUnmount(() => {
  window.removeEventListener('online', connectivity);
  window.removeEventListener('offline', connectivity);
});
const isApproving = ref(false);
const confirmUseDefaultOpen = ref(false);
const isExpanded = ref(false);
const lineProbe = ref<HTMLElement | null>(null);
const wraps = ref(false);
const composerBoxRef = ref<HTMLElement | null>(null);
const textareaRef = ref<InstanceType<typeof ComposerWriting> | null>(null);
const fileInputRef = ref<HTMLInputElement | null>(null);
watch(submission, (stage) => {
  if (stage === 'accepted') isExpanded.value = false;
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
const savePhase = useWaitPhase(() =>
  !draftSlot.value.syncError && !isSubmitting.value ? question.value?.dirtySince : undefined,
);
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
const availableMaterialsCount = computed(() => currentMaterialsResp.value?.available_count ?? 0);
const inheritedMaterials = computed(() => currentMaterialsResp.value?.items ?? []);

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
  return home.value.choice ?? { harnessId, ...settingsStore.defaultsFor(harnessId) };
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
const identity = useAuthStore();
const legacy = (__RUN_MODE__ === 'mock' || import.meta.env.MODE === 'test') && !identity.view;
const local = legacy && localClient();
const configurable = computed(() => {
  const viewer = identity.view;
  if (viewer?.state !== 'authenticated') return [];
  return (settingsStore.accountCapabilities?.harnesses ?? [])
    .filter((h) => h.global_enabled || viewer.permissions.includes('harness.manage'))
    .map((h) => h.harness_id);
});
const showSetup = computed(
  () =>
    settingsStore.isInitialized &&
    firstQuestion.value &&
    !settingsStore.askableHarnessIds.length &&
    (!legacy || settingsStore.activeHarnessId !== 'fake'),
);
const repairTarget = computed(() => {
  const id = saved.value.harnessId;
  return id && (!legacy || !firstQuestion.value) &&
    settingsStore.isInitialized &&
    !activeRun.value &&
    (!legacy || id === 'codex' || id === 'opencode' || id === 'antigravity' || id === 'dsh') &&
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
watch([() => props.branchId, () => !!props.child, firstQuestion], () => {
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
const needsConfirmation = computed(
  () =>
    (!legacy || saved.value.harnessId === settingsStore.activeHarnessId) &&
    settingsStore.needsFirstUseConfirmation,
);
const recovery = computed(() =>
  legacy && saved.value.harnessId !== settingsStore.activeHarnessId
    ? settingsStore.defaultsFor(saved.value.harnessId)
    : { model: caps.value?.default_model ?? null, effort: caps.value?.default_effort ?? null },
);
const recoveryModel = computed(() =>
  settingsStore
    .modelsFor(saved.value.harnessId)
    .find((m) => m.id === recovery.value.model && m.available),
);
const unavailable = computed(() => !!selected.value.model && !currentCap.value?.available);
const mismatch = computed(
  () =>
    currentCap.value?.supports_effort
      ? !currentCap.value.efforts.some((e) => e.value === selected.value.effort)
      : !legacy && !!currentCap.value && selected.value.effort !== null,
);
async function selectHarness(id: string) {
  if (id === saved.value.harnessId || saving.value || isSubmitting.value) return;
  if (choosingHarness.value && id === original.value.harnessId) {
    choosingHarness.value = undefined;
    pendingModel.value = null;
    return;
  }
  const { model, effort } = settingsStore.defaultsFor(id);
  if (
    (!legacy || id === 'antigravity' || id === 'dsh') &&
    (!model ||
      !settingsStore
        .modelsFor(id)
        .some(
          (m) =>
            m.id === model &&
            m.available &&
            (m.supports_effort ? m.efforts.some((e) => e.value === effort) : legacy || effort === null),
        ))
  ) {
    if (home.value) updateHome({choice: {harnessId: id, model: null, effort: null}});
    else if (props.child) branchStore.updateChild({ harnessId: id, model: null, effort: null });
    else choosingHarness.value = id;
    pendingModel.value = null;
    return;
  }
  if (!model) {
    pushToast('请先在设置中选择该 Harness 的默认模型。', { variant: 'warning' });
    return;
  }
  const branchId = props.branchId;
  saving.value = true;
  try {
    if (home.value) updateHome({ choice: { harnessId: id, model, effort } });
    else if (props.child) branchStore.setChildHarness(id);
    else await branchStore.saveCombo(branchId, model, effort, id);
    if (branchId === props.branchId) {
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
  if (cap.supports_effort && !cap.efforts.some((e) => e.value === effort)) {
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
const needsTarget = computed(() => !legacy && firstQuestion.value &&
  (!saved.value.harnessId || !selected.value.model || mismatch.value || unavailable.value));
const filesEnabled = computed(() => !needsTarget.value && access.value.enabled);
const repairReason = computed(() => {
  const entry = repairTarget.value && settingsStore.registered.get(repairTarget.value);
  if (!entry) return '此工具未注册。';
  if (!entry.global_enabled) return '管理员已全局停用。';
  if (!entry.personal_enabled) return '已为本人停用。';
  if (entry.available) return '请在设置中勾选可用于问答的模型。';
  return entry.connection_message || (entry.reason === 'LOGIN_REQUIRED'
    ? '请检查个人连接或重新登录。' : '请联系管理员检查程序。');
});
async function chooseTarget(forceHarness = false) {
  isExpanded.value = true;
  await nextTick();
  const key = forceHarness || !saved.value.harnessId || repairTarget.value ? 'harness' : 'model';
  const trigger = composerBoxRef.value?.querySelector<HTMLButtonElement>(
    '[data-testid="' + key + '-picker-trigger"]');
  trigger?.focus();
  if (trigger?.getAttribute('aria-expanded') !== 'true') trigger?.click();
}
const filesLocked = computed(() =>
  home.value
    ? offline.value
    : props.child
      ? frozen.value
      : branchStore.questionFilesLocked(props.branchId),
);
const acceptAttr = computed(() => buildAcceptAttribute(access.value.extensions));

const hasAttachmentsOrFocus = computed(
  () => draftSlot.value.uploads.length > 0 || draftSlot.value.focusAttachmentIds.length > 0,
);

const hasQuestion = computed(() => !!draft.value.trim());
const stacked = computed(() => isExpanded.value || draft.value.includes('\n') || wraps.value);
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
const quotaBranch = computed(() =>
  home.value ||
  (props.child && props.child.harnessId !== branchStore.combo(props.branchId).harnessId)
    ? null
    : props.branchId,
);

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

const showModelRecovery = computed(() => {
  if (showSetup.value || repairTarget.value) return false;
  if (unavailable.value) return true;
  if (props.child) return !!props.child.error && needsModelRecovery(props.child.error.code);
  const banner = branchStore.modelRecoveryBanner;
  return Boolean(banner && banner.branchId === props.branchId);
});

watch(
  [() => props.branchId, () => props.child?.key, firstQuestion],
  ([id], [prevId, previousChild]) => {
    if (!previousChild && prevId && id !== prevId) void branchStore.flushQuestionDraftSync(prevId);
    isExpanded.value = false;
  },
);

function focusInput() {
  emit('activate-pane');
  void nextTick(() => textareaRef.value?.el?.focus({ preventScroll: true }));
}

function toggleTools() {
  isExpanded.value = !isExpanded.value;
  focusInput();
}

function handleEscape(event: KeyboardEvent) {
  if (event.isComposing || event.defaultPrevented || !isExpanded.value) return;
  if (
    composerBoxRef.value?.querySelector('[role="menu"]') ||
    branchStore.activeAttachmentPreview ||
    branchStore.activeAttachmentViewer ||
    confirmUseDefaultOpen.value
  )
    return;
  event.stopPropagation();
  event.preventDefault();
  isExpanded.value = false;
  focusInput();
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
  isExpanded.value = false;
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
  if (offline.value) return '当前离线，恢复网络后可以发送。';
  if (activeRun.value || command.value || frozen.value || props.child?.conflict) return '';
  if (sendGate.value.reasonCode === 'MODEL_BLOCKED') {
    if (showSetup.value || repairTarget.value || showModelRecovery.value || saving.value) return '';
    if (!selected.value.model || mismatch.value) {
      return isExpanded.value ? '请选好模型和思考强度。' : '请点「＋」选择模型和思考强度。';
    }
    return '';
  }
  if (sendGate.value.reasonCode === 'EMPTY_QUESTION') {
    return hasAttachmentsOrFocus.value ? '请输入问题后再发送' : '';
  }
  return sendGate.value.message;
});

const shortcutHint = computed(() =>
  settingsStore.localPrefs.sendShortcut === 'enter'
    ? 'Enter 发送 · Shift+Enter 换行'
    : 'Ctrl/Cmd+Enter 发送 · Enter 换行',
);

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
  if (needsTarget.value) return void chooseTarget();
  if (filesLocked.value || !filesEnabled.value) {
    pushToast('暂时无法添加资料，请检查模型或等待提交完成。', { variant: 'warning' });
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
    sourceLabel: payload.isDraftOwn ? '本轮新增（未提交草稿）' : '路径继承资料',
    canFocusInTarget: !filesLocked.value,
    targetComposerBranchId: props.branchId,
    targetChildKey: props.child?.key,
    isHistorical: false,
    anchorRect: payload.rect,
  });
}

async function handleSend() {
  if (composing.value || offline.value || activeRun.value || command.value || needsDraftRetry.value)
    return;
  if (needsTarget.value) return void chooseTarget();
  if (!sendGate.value.allowed) {
    if (sendGate.value.reasonCode === 'EMPTY_QUESTION' && hasAttachmentsOrFocus.value) {
      pushToast('请输入问题后再发送', { variant: 'warning', durationMs: 2400 });
      focusInput();
    } else if (sendGate.value.message) {
      pushToast(sendGate.value.message, { variant: 'warning', durationMs: 2400 });
    }
    return;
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
  if (!id || stopping.value) return;
  try {
    await runStore.cancelRun(id, props.branchId);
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
      pushToast(res?.connection_message || '所选模型仍不可用，请检查 Harness 设置', {
        variant: 'danger',
      });
    }
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '重试连接失败', { variant: 'danger' });
  }
}

function focusModelPicker() {
  const trigger = composerBoxRef.value?.querySelector<HTMLButtonElement>(
    '[data-testid="model-picker-trigger"]',
  );
  trigger?.focus();
  trigger?.click();
}

async function confirmSwitchToHarnessDefault() {
  try {
    if (!(await selectCombo(recovery.value.model, recovery.value.effort))) return;
    branchStore.clearModelRecoveryBanner();
    confirmUseDefaultOpen.value = false;
    pushToast('已切换为 Harness 默认组合', { variant: 'success' });
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '切换默认组合失败', { variant: 'danger' });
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
    :data-expanded="String(isExpanded)"
    :data-branch-id="branchId || undefined"
    class="pointer-events-none relative shrink-0"
    :class="compact ? 'px-3.5 pb-3' : 'px-4 pb-4 sm:px-6'"
    @keydown.esc="handleEscape"
  >
    <div
      class="mx-auto max-h-[30dvh] w-full space-y-2 overflow-y-auto pb-2 empty:hidden"
      style="max-width: var(--reading-max-width)"
    >
      <CommandFeedback v-if="command" :action="command" />
      <div
        v-if="stop?.retry || stopPhase === 'slow' || stopPhase === 'long'"
        role="status"
        class="pointer-events-auto flex items-center justify-end gap-2 text-xs text-[var(--text-secondary)]"
      >
        {{ stop?.retry ? '停止结果待确认，请重试停止' : '正在等待停止确认…' }}
        <Button
          v-if="stopPhase === 'long' && stopId"
          size="xs"
          variant="outline"
          @click="runStore.resyncRunSnapshot(stopId)"
          >重新核对</Button
        >
      </div>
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
        <template v-if="!legacy">
          <span v-if="repairTarget"
            >当前会话的 {{ harnessLabel(repairTarget) }} 暂不可用。{{ repairReason }}</span
          >
          <span v-else>{{
            configurable.length
              ? '还没有可用的工具。配置自己的问答服务即可发送，草稿会保留。'
              : '还没有可用的工具。请联系管理员，草稿会保留。'
          }}</span>
          <div class="flex flex-wrap gap-2">
            <Button
              v-if="firstQuestion && repairTarget && settingsStore.askableHarnessIds.length"
              size="sm"
              variant="subtle"
              @click="chooseTarget(true)"
              >改选工具</Button
            >
            <Button
              v-for="key in configurable.filter((id) => !repairTarget || repairTarget === id)"
              :key="key"
              variant="subtle"
              size="sm"
              @click="openConnection?.({ harness: key })"
            >
              {{ repairTarget ? '修复连接' : '配置 ' + harnessLabel(key) }}
            </Button>
          </div>
        </template>
        <span
          v-else-if="
            repairTarget && !local && !supportsRemoteManagement(repairTarget as ConnectionPage)
          "
          >请在运行 CurioTree 的电脑上配置 {{ harnessLabel(repairTarget) }}。</span
        >
        <template v-else-if="repairTarget">
          <span>当前会话的 {{ harnessLabel(repairTarget) }} 暂不可用。</span>
          <Button
            variant="subtle"
            size="xs"
            @click="openConnection?.(repairTarget as ConnectionPage)"
          >
            配置 {{ harnessLabel(repairTarget) }}
          </Button>
        </template>
        <template v-else>
          <span>配置一个问答服务即可发送，草稿会保留。</span>
          <div class="flex flex-wrap gap-2">
            <Button v-if="local" variant="subtle" size="xs" @click="openConnection?.('codex')"
              >配置 Codex</Button
            >
            <Button v-if="local" variant="subtle" size="xs" @click="openConnection?.('opencode')"
              >配置 OpenCode</Button
            >
            <Button variant="subtle" size="xs" @click="openConnection?.('antigravity')"
              >配置 Antigravity</Button
            >
            <Button variant="subtle" size="xs" @click="openConnection?.('dsh')"
              >配置 DeepSeek Harness</Button
            >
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
          <AlertTriangle
            :size="16"
            :stroke-width="1.75"
            class="mt-0.5 shrink-0 text-[var(--status-warning)]"
          />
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
          <span v-if="!isExpanded" class="self-center text-xs">点「＋」重新选择模型</span>
          <Button v-else variant="outline" size="xs" @click="focusModelPicker">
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
      <div
        v-if="reading?.status === 'failed' || readPhase === 'slow' || readPhase === 'long'"
        role="status"
        class="pointer-events-auto flex items-center gap-2 text-xs text-[var(--text-secondary)]"
      >
        {{ reading?.status === 'failed' ? '草稿核对失败，' + reading.error : '正在核对草稿…' }}
        <Button
          v-if="reading?.status === 'failed' || readPhase === 'long'"
          variant="outline"
          size="xs"
          @click="branchStore.loadBranchDrafts(branchId, true)"
          >重试核对</Button
        >
      </div>
      <div
        v-else-if="savePhase === 'slow' || savePhase === 'long'"
        role="status"
        class="text-right text-xs text-[var(--text-muted)]"
      >
        保存中…
      </div>
      <div
        v-if="question && question.conflict !== undefined"
        role="status"
        class="pointer-events-auto space-y-2 rounded-[var(--radius-lg)] bg-[var(--bg-surface)] p-3 text-xs text-[var(--text-secondary)]"
      >
        <p>尚未保存。{{ question.syncError }}</p>
        <p v-if="question.conflict" class="max-h-20 overflow-auto whitespace-pre-wrap break-all">
          最新稿 {{ question.conflict.question || '（无文字）' }}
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
            <summary class="cursor-pointer">设置分支摘要</summary>
            <BranchSummarySettings />
          </details>
        </div>
        <Button v-if="child?.requestId" size="xs" @click="branchStore.submitChild()"
          >继续查询</Button
        >
      </Alert>

      <CompressionProgress
        v-if="activeRun?.compression"
        class="pointer-events-auto rounded-lg bg-[var(--bg-surface)] px-3 shadow-[var(--shadow-popover)]"
        :state="activeRun.compression"
        @cancel="handleCancelRun"
      />
    </div>

    <!-- 文字始终可直接编辑，工具单独开合。 -->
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
          @focusin="emit('activate-pane')"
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
          <p v-else-if="access.hint" class="px-2 pb-1 text-[13px] text-[var(--text-muted)]">
            {{ access.hint }}
          </p>
          <p
            v-if="currentCap?.source === 'go'"
            class="px-1 pb-1 text-[13px] leading-relaxed text-[var(--status-warning)]"
          >
            {{ GO_WARNING }}
          </p>
          <p
            v-if="currentCap?.source === 'gemini_key'"
            class="px-1 pb-1 text-xs text-[var(--status-warning)]"
          >
            当前连接按 Gemini API 单独计费。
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

          <!-- 收起工具仍可预览、移除或重试附件 -->
          <div v-if="hasAttachmentsOrFocus" class="mb-2 max-h-[18dvh] overflow-y-auto">
            <DraftAttachmentsBar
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

          <div class="composer-layout" :class="{ stacked, expanded: isExpanded }">
            <!-- 隐形测量行始终占用中间一列，按钮换行时可写宽度的判断标准不变。 -->
            <span
              ref="lineProbe"
              aria-hidden="true"
              class="composer-text line-probe"
              :data-value="isExpanded || draft.includes('\n') ? '' : draft"
            />
            <ComposerWriting
              ref="textareaRef"
              v-model="draft"
              :expanded="isExpanded"
              :disabled="frozen"
              :readonly="isSubmitting || awaitingDraft"
              :placeholder="isSubmitting ? '' : undefined"
              @compositionstart="composing = true"
              @compositionend="composing = false"
              @keydown="handleTextareaKeydown"
            />
            <div
              v-if="isExpanded"
              class="composer-pickers flex flex-wrap items-center gap-x-1.5 gap-y-1 px-1 py-1 text-xs"
              @mousedown.prevent
              @click.stop
            >
              <HarnessPicker
                v-if="firstQuestion"
                :model-value="saved.harnessId"
                :disabled="frozen || !!activeRun || saving || isSubmitting"
                @update:model-value="selectHarness"
              />
              <span v-else class="text-[var(--text-muted)]" data-testid="composer-harness">
                {{ harnessLabel(saved.harnessId) }}
              </span>
              <span class="text-[var(--text-muted)]" aria-hidden="true">·</span>
              <ModelEffortPicker
                class="composer-model"
                :harness-id="saved.harnessId"
                :model="selected.model"
                :effort="selected.effort"
                compact
                light-text
                menu-side="top"
                :disabled="frozen || !!activeRun || saving || isSubmitting"
                @update:model="selectCombo($event, selected.effort)"
                @update:effort="selectCombo(selected.model, $event)"
              />
              <span class="text-[var(--text-muted)]" aria-hidden="true">·</span>
              <VerbosityPicker
                v-model="verbosity"
                :disabled="frozen || !!activeRun || isSubmitting"
                compact
                composer
                align="auto"
                menu-side="top"
              />
            </div>
            <div
              v-if="needsConfirmation && selected.model && !showSetup && !repairTarget"
              class="first-use col-span-full flex flex-wrap items-center gap-2 px-2 pt-1 text-xs text-[var(--text-secondary)]"
            >
              <span v-if="!isExpanded">
                首次使用请确认 {{ legacy ? '' : harnessLabel(saved.harnessId) + ' · ' }}{{ currentCap?.label ?? selected.model }} ·
                {{ selected.effort ?? '默认档位' }}，或点「＋」改选
              </span>
              <Button
                size="xs"
                :disabled="frozen || !!activeRun || saving || unavailable || mismatch"
                @click="selectCombo(selected.model, selected.effort)"
                >确认当前组合</Button
              >
            </div>
            <div
              :data-testid="isExpanded ? 'composer-expanded-footer' : 'composer-collapsed-footer'"
              class="composer-footer"
            >
              <div class="composer-left flex min-w-0 flex-wrap items-center gap-1.5">
                <Button
                  data-testid="composer-toggle"
                  size="icon"
                  variant="ghost"
                  class="size-9 rounded-full text-[var(--accent-primary)] hover:bg-[var(--accent-primary-soft)] hover:text-[var(--accent-primary-hover)] focus-visible:ring-2 focus-visible:ring-[var(--accent-primary)] aria-expanded:bg-[var(--accent-primary-soft)]"
                  :aria-expanded="isExpanded"
                  :aria-label="isExpanded ? '收起输入工具' : '展开输入工具'"
                  :title="isExpanded ? '收起输入工具' : '展开输入工具'"
                  @mousedown.left.prevent
                  @click="toggleTools"
                >
                  <Plus
                    :size="22"
                    :stroke-width="1.9"
                    aria-hidden="true"
                    class="motion-safe:transition-transform"
                    :class="{ 'rotate-45': isExpanded }"
                  />
                </Button>
                <template v-if="isExpanded">
                  <!-- 回形针多选添加附件（仅后端启用 files 能力时显示） -->
                  <button
                    v-if="filesEnabled || needsTarget"
                    type="button"
                    data-testid="composer-attach-button"
                    :disabled="filesLocked"
                    class="inline-flex h-7 w-7 cursor-pointer items-center justify-center rounded-[var(--radius-sm)] border border-[var(--border-default)] bg-[var(--bg-surface)] text-[var(--text-secondary)] transition-colors hover:border-[var(--accent-primary)]/60 hover:text-[var(--accent-primary)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent-primary)] disabled:cursor-not-allowed disabled:opacity-45"
                    title="添加资料（支持多选、拖放或粘贴截图）"
                    aria-label="添加资料附件"
                    @click="handleOpenFilePicker"
                  >
                    <Paperclip :size="15" :stroke-width="1.75" />
                  </button>

                  <!-- 输入框旁「可用资料 N」按钮 -->
                  <button
                    v-if="!home && (availableMaterialsCount > 0 || filesEnabled)"
                    type="button"
                    data-testid="composer-materials-trigger"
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
                    <Files :size="14" :stroke-width="1.75" />
                    <span>可用资料 {{ availableMaterialsCount }}</span>
                  </button>

                  <span v-if="!compact" class="shortcut text-[12px] text-[var(--text-muted)]">
                    {{ shortcutHint }}
                  </span>
                </template>
              </div>
              <div
                data-testid="composer-right-actions"
                class="composer-right flex min-w-0 items-center justify-end gap-2"
              >
                <button
                  v-if="!legacy && !isExpanded && firstQuestion && !isSubmitting"
                  type="button"
                  class="max-w-28 truncate text-sm text-[var(--text-muted)] hover:underline"
                  data-testid="composer-harness" @click="chooseTarget(true)"
                >{{ settingsStore.isInitialized ? harnessLabel(saved.harnessId) : '加载工具中…' }}</button>
                <span
                  v-else-if="!isExpanded && !hasQuestion && !isSubmitting"
                  class="min-w-0 max-w-20 truncate text-sm text-[var(--text-muted)]"
                  data-testid="composer-harness"
                >
                  {{ harnessLabel(saved.harnessId) }}
                </span>
                <UsageBar
                  v-if="saved.harnessId && (isExpanded || (!hasQuestion && !isSubmitting))"
                  data-testid="composer-quota"
                  :branch-id="quotaBranch"
                  :harness-id="saved.harnessId"
                  :model-id="selected.model"
                  :mode="isExpanded ? 'expanded' : 'collapsed'"
                  class="shrink-0"
                />
                <ContextRemainingBadge
                  v-if="isExpanded && !home"
                  :branch-id="child ? null : branchId"
                />
                <Button
                  v-if="stopId"
                  data-testid="composer-stop-button"
                  size="icon"
                  class="size-9 rounded-full focus-visible:ring-2 focus-visible:ring-[var(--accent-primary)]"
                  :disabled="stopping"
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
                  v-else-if="hasQuestion || isExpanded || isSubmitting"
                  size="icon"
                  class="size-9 rounded-full focus-visible:ring-2 focus-visible:ring-[var(--accent-primary)]"
                  data-testid="composer-send-button"
                  :disabled="(!sendGate.allowed && !(needsTarget && hasQuestion)) || needsDraftRetry || offline || composing || saving"
                  :aria-busy="isSubmitting"
                  :aria-label="
                    command?.stage === 'uncertain'
                      ? '发送结果待确认'
                      : isSubmitting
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
                  <LoaderCircle
                    v-else-if="isSubmitting"
                    :size="17"
                    aria-hidden="true"
                    class="motion-safe:animate-spin"
                  />
                  <ArrowUp v-else :size="20" :stroke-width="2.5" aria-hidden="true" />
                </Button>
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

.composer-layout:not(.expanded) .first-use {
  grid-row: 1;
}

.composer-layout:not(.expanded):has(.first-use) .writing,
.composer-layout:not(.stacked):has(.first-use) :is(.composer-left, .composer-right) {
  grid-row: 2;
}

.expanded {
  display: flex;
  flex-direction: column;
  align-items: stretch;
  /* 短屏先压缩文字区，预留顶栏、回底按钮与面板底边。 */
  max-height: calc(100dvh - 9rem);
}

.expanded > :not(.writing) {
  flex-shrink: 0;
}

.expanded .composer-footer {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
}

.expanded .composer-right {
  flex-wrap: wrap;
  margin-left: auto;
}

@container (width < 42rem) {
  .shortcut {
    display: none;
  }
}

.composer-pickers,
.composer-footer {
  /* 只放大输入区内的共用控件，保持设置页和重新生成菜单的字号。 */
  --text-xs: 13px;
  --text-xs--line-height: 1.4;
}

.composer-pickers :deep(svg) {
  width: 1.05em;
  height: 1.05em;
}

.composer-pickers {
  position: relative;
  container-type: inline-size;
}

/* 让每个选择器独立换行，窄栏中避免分隔点单独占行。 */
.composer-model {
  display: contents;
}

.composer-pickers :deep(button[aria-haspopup='menu']) {
  max-width: 11em;
}

.composer-pickers :deep([role='menu']) {
  max-height: max(4rem, 100dvh - 16rem);
  overflow-y: auto;
}

@container (width < 18rem) {
  .expanded .composer-right {
    gap: 0.25rem;
    --quota-track-width: 1.5rem;
  }
}

/* 侧栏加宽且分栏拖到极限时，优先保留完整的文字编辑行。 */
@container (width < 15rem) {
  .composer-layout:not(.expanded) {
    display: flex;
    flex-wrap: wrap;
  }

  .composer-layout:not(.expanded) .writing {
    order: -1;
    flex-basis: 100%;
    margin: 0.25rem 0.5rem 0;
  }

  .composer-layout:not(.expanded) .first-use {
    order: -2;
  }

  .composer-right {
    flex-wrap: wrap;
    margin-left: auto;
  }
}

@container (width < 31rem) {
  .composer-pickers :deep(span[aria-hidden='true']) {
    display: none;
  }

  /* 窄栏的菜单以整行选择器为定位基准，避免靠右的菜单越过面板。 */
  .composer-pickers :deep(.relative:has([role='menu'])) {
    position: static;
  }

  .composer-pickers :deep([role='menu']) {
    inset-inline: 0;
    max-width: min(100%, 14rem);
    margin-inline: auto;
  }
}
</style>
