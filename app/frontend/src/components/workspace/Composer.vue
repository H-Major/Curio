<script setup lang="ts">
import { computed, inject, nextTick, onBeforeUnmount, reactive, ref, watch } from 'vue';
import { AlertTriangle, LoaderCircle, MessageSquareText, Mic, Square, X } from 'lucide-vue-next';
import AttachmentDropZone from '@/components/attachments/AttachmentDropZone.vue';
import DraftAttachmentsBar from '@/components/attachments/DraftAttachmentsBar.vue';
import Alert from '@/components/ui/Alert.vue';
import Button from '@/components/ui/Button.vue';
import ComposerDirectory from './ComposerDirectory.vue';
import ComposerSendButton from './ComposerSendButton.vue';
import { useSessionDrop } from '@/composables/useAttachmentDrop';
import { useComposerQuota } from '@/composables/useComposerQuota';
import { useWaitPhase } from '@/composables/useWaitPhase';
import ComposerLayout from './ComposerLayout.vue';
import { useVoiceInput } from '@/composables/useVoiceInput';
import VoiceInputStatus from './VoiceInputStatus.vue';
import ComposerWriting from './ComposerWriting.vue';
import {
  buildAcceptAttribute,
  evaluateSendGate,
  generateClipboardImageName,
} from '@/engine/attachmentRules';
import {
  type DraftTarget,
  createEmptyQuestionDraftSlot,
  hasMissingAttachmentInMaterials,
} from '@/lib/attachmentHelpers';
import {
  openConnectionKey,
} from '@/composables/useConnectionSettings';
import { useAuthStore } from '@/stores/auth';
import { formatQuestion, splitQuestion } from '@/lib/questionQuotes';
import { harnessLabel } from '@/lib/harnessLabel';
import { ApiError, formatErrorDisplay } from '@/lib/errorMessages';
import ComposerOptions from './ComposerOptions.vue';
import ModelRecovery from './ModelRecovery.vue';
import CompressionProgress from './CompressionProgress.vue';
import { pushToast } from '@/lib/toast';
import { useBranchStore, useRunStore, useSettingsStore } from '@/stores';
import { needsModelRecovery } from '@/stores/branch';
import type { ChildSession } from '@/composables/useChildDrafts';
import type { HomeDraft } from '@/composables/useSessionOpening';
import BranchSummarySettings from '@/components/modals/BranchSummarySettings.vue';
import type { Attachment } from '@/types/api';
import AuxiliaryTasks from '@/components/development/AuxiliaryTasks.vue';
import ApprovalCard from './ApprovalCard.vue';
import ContextRemainingBadge from './ContextRemainingBadge.vue';
import { useRightSidebar } from '@/composables/useRightSidebar';
import { useSidebarLayout } from '@/composables/useSidebarLayout';
import SessionPicker from './SessionPicker.vue';
import type { SessionCandidate } from '@/types/api';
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
const accessBlocked = computed(() => identity.masked || identity.client.endpoint?.available.value === false);
const isApproving = ref(false);
const toolsOpen = ref(false);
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

const rawQuestion = computed(() =>
  props.child || home.value ? '' : branchStore.getDraft(props.branchId),
);
const questionParts = computed(() => splitQuestion(rawQuestion.value));
const quotes = computed(() => questionParts.value.quotes);

function removeQuote(index: number) {
  const remaining = quotes.value.filter((_, i) => i !== index);
  branchStore.setDraft(props.branchId, formatQuestion(remaining, questionParts.value.body));
  focusInput();
}

const draft = computed({
  get: () =>
    isSubmitting.value && !question.value?.target
      ? ''
      : (home.value?.text ?? props.child?.question ?? questionParts.value.body),
  set: (val: string) => {
    if (home.value) updateHome({ text: val });
    else if (props.child) branchStore.updateChild({ question: val });
    else branchStore.setDraft(props.branchId, formatQuestion(quotes.value, val));
  },
});

const voice = reactive(useVoiceInput({
  draft,
  send: handleSend,
  composing,
  target: () => JSON.stringify([props.branchId, props.child?.key, props.homeProjectId, props.paneRole]),
  locked: () => !!branchStore.activeSession || frozen.value || isSubmitting.value || awaitingDraft.value ||
    !!props.child?.conflict || question.value?.conflict !== undefined || waitingForSettings.value,
  field: () => textareaRef.value?.el ?? undefined,
  activate: () => {
    toolsOpen.value = false;
    activateComposer();
  },
}));
watch(
  () => (!home.value && !props.child && voice.active ? props.branchId : null),
  (id, _, cleanup) => {
    if (!id) return;
    branchStore.dictating.add(id);
    cleanup(() => branchStore.dictating.delete(id));
  },
  { flush: 'sync' },
);
const voicePreview = ref<HTMLElement>();
const voiceLabel = computed(() => {
  if (voice.phase === 'starting') return '正在打开麦克风';
  if (voice.phase === 'finishing') return '正在识别';
  return voice.active ? '完成录音' : '开始语音输入';
});
watch(() => voice.transcript, () => {
  if (voicePreview.value) voicePreview.value.scrollTop = voicePreview.value.scrollHeight;
}, { flush: 'post' });
watch(question, (_next, prior) => {
  if (prior && !props.child && !home.value) voice.cancel();
}, { flush: 'sync' });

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
const queueSupported = computed(() => branchStore.queueRevisions[props.branchId] !== undefined);
const canQueue = computed(() => !!activeRun.value && queueSupported.value);
const sendLabel = computed(() => {
  if (canQueue.value && settingsStore.preferSteer) return '优先引导，无法引导时排队';
  return canQueue.value || (!props.child && branchStore.questionQueues[props.branchId]?.items.length)
    ? '排队发送'
    : '发送问题';
});
const stopId = computed(() => {
  if (props.child) return null;
  const pending = runStore.stoppingRun(props.branchId);
  if (pending) return pending;
  if (activeRun.value) return activeRun.value.run_id;
  const id = command.value?.receipt?.run_id;
  return id && !runStore.runsById[id] ? id : null;
});
const stop = computed(() => (stopId.value ? runStore.stopping[stopId.value] : undefined));
const pendingApproval = computed(() => activeRun.value?.pending_approval ?? null);
const branchError = computed(() =>
  props.child ? props.child.error : (branchStore.branchActionError[props.branchId] ?? null),
);

// A connection can be used before setting a global default. Commit only a complete choice.
const choosingHarness = ref<string>();
const original = computed(() => {
  if (!home.value) return props.child ?? question.value?.target ?? branchStore.combo(props.branchId);
  const harnessId = settingsStore.sessionHarness(props.homeProjectId) ?? '';
  return home.value.choice ?? { harnessId, ...settingsStore.newSessionCombo(harnessId, props.homeProjectId) };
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
    .map((h) => h.harness_id);
});
const pendingCatalog = computed(() => {
  const id = saved.value.harnessId;
  const entries = id ? [settingsStore.registered.get(id)] : [...settingsStore.registered.values()];
  return entries.some(
    (entry) =>
      entry?.automatic_setup ||
      (entry?.personal_enabled &&
        (entry.catalog_state === 'loading' || entry.catalog_state === 'refreshing')),
  );
});
const showSetup = computed(
  () =>
    settingsStore.isInitialized &&
    !saved.value.model &&
    firstQuestion.value &&
    !pendingCatalog.value &&
    !settingsStore.askableHarnessIds.length,
);
const repairTarget = computed(() => {
  const id = saved.value.harnessId;
  return id &&
    settingsStore.isInitialized &&
    !saved.value.model &&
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
    if (prior.focused) el.focus({ preventScroll: true });
    if (prior.text && prior.selection && el.value.endsWith(prior.text)) {
      const offset = el.value.length - prior.text.length;
      el.setSelectionRange(offset + prior.selection[0], offset + prior.selection[1]);
    }
  },
  { flush: 'post' },
);
const pendingModel = ref<string | null>(null);
const savingChoice = ref<DraftTarget>();
const saving = ref(false);
let choiceScope = 0;
onBeforeUnmount(() => choiceScope++);
watch([() => props.branchId, () => props.child?.key, () => props.homeProjectId, firstQuestion], () => {
  choiceScope++;
  savingChoice.value = undefined;
  choosingHarness.value = undefined;
  pendingModel.value = null;
});
const selected = computed(() =>
  pendingModel.value ? { ...saved.value, model: pendingModel.value, effort: null } : saved.value,
);
const displayedChoice = computed(() => savingChoice.value ?? selected.value);
// The sidebar shares transient selections too. A child draft never changes its parent.
watch(
  [() => (props.child || home.value ? '' : props.branchId), displayedChoice],
  ([id, choice], _, cleanup) => {
    if (!id) return;
    const selections = branchStore.composerSelections;
    selections[id] = { harnessId: choice.harnessId, model: choice.model, effort: choice.effort };
    const published = selections[id];
    cleanup(() => {
      if (selections[id] === published) delete selections[id];
    });
  },
  { immediate: true },
);
const caps = computed(() => settingsStore.harness(saved.value.harnessId));
const currentCap = computed(() =>
  settingsStore.modelsFor(saved.value.harnessId).find((m) => m.id === selected.value.model),
);
const { hasQuota } = useComposerQuota(() => saved.value.harnessId, currentCap, toolsOpen);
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
    void pending?.then((ok) => {
      if (!active) return;
      lookupFailed.value = !ok;
    });
  },
  { immediate: true },
);
const unavailable = computed(() => !!selected.value.model && !currentCap.value?.available);
const mismatch = computed(() => {
  if (pendingModel.value) return true;
  if (!currentCap.value || selected.value.effort === null) return false;
  return !currentCap.value.supports_effort ||
    !currentCap.value.efforts.some((e) => e.value === selected.value.effort);
});
function rememberChoice(choice: { harnessId: string; model: string | null; effort: string | null }) {
  void settingsStore.rememberChoice(choice, props.homeProjectId).catch((err) => {
    if (err?.name !== 'AbortError') pushToast('未能保存默认提问选项', { variant: 'danger' });
  });
}
async function selectHarness(id: string) {
  if (id === saved.value.harnessId || saving.value || isSubmitting.value) return;
  if (choosingHarness.value && id === original.value.harnessId) {
    choosingHarness.value = undefined;
    pendingModel.value = null;
    rememberChoice(original.value);
    return;
  }
  const branchId = props.branchId;
  const scope = choiceScope;
  if (!firstQuestion.value && id === branchStore.combo(branchId).harnessId) {
    branchStore.setDraftTarget(branchId);
    rememberChoice(branchStore.combo(branchId));
    pendingModel.value = null;
    return;
  }
  saving.value = true;
  try {
    const pending = settingsStore.resolveModels(id, settingsStore.newSessionCombo(id, props.homeProjectId).model);
    if (pending) {
      await pending;
      if (scope !== choiceScope || isSubmitting.value) return;
    }
    const { model, effort } = settingsStore.newSessionCombo(id, props.homeProjectId);
    if (!model || !availableChoice(id, model, effort)) {
      const empty = { harnessId: id, model: null, effort: null };
      if (home.value) updateHome({ choice: empty });
      else if (props.child) branchStore.updateChild(empty);
      else if (!firstQuestion.value) branchStore.setDraftTarget(branchId, empty);
      else choosingHarness.value = id;
      rememberChoice(empty);
      pendingModel.value = null;
      return;
    }
    if (home.value) updateHome({ choice: { harnessId: id, model, effort } });
    else if (props.child) branchStore.setChildHarness(id);
    else if (!firstQuestion.value) branchStore.setDraftTarget(branchId, {harnessId:id,model,effort});
    else {
      savingChoice.value = { harnessId: id, model, effort };
      await branchStore.saveCombo(branchId, model, effort, id);
    }
    if (scope === choiceScope) {
      rememberChoice({ harnessId: id, model, effort });
      choosingHarness.value = undefined;
      pendingModel.value = null;
    }
  } catch (err) {
    await branchStore.refreshBranchIfLoaded(branchId);
    pushToast(err instanceof Error ? err.message : '切换 Harness 失败', { variant: 'danger' });
  } finally {
    savingChoice.value = undefined;
    saving.value = false;
  }
}
async function selectCombo(model: string | null, effort: string | null) {
  if (!model) return false;
  if (saving.value) return false;
  const scope = choiceScope;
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
    else if (question.value?.target) branchStore.setDraftTarget(props.branchId, {harnessId:id,...selection});
    else {
      savingChoice.value = { harnessId: id, ...selection };
      await branchStore.saveCombo(props.branchId, model, selection.effort, choosingHarness.value);
    }
    if (scope !== choiceScope) return true;
    rememberChoice({ harnessId: id, ...selection });
    choosingHarness.value = undefined;
    pendingModel.value = null;
    return true;
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '保存模型失败', { variant: 'danger' });
    return false;
  } finally {
    savingChoice.value = undefined;
    saving.value = false;
  }
}
const uploadExtensions = computed(() => caps.value?.files?.enabled ? caps.value.files.extensions : []);
const needsTarget = computed(() => (firstQuestion.value || !!question.value?.target) &&
  (!saved.value.harnessId || !saved.value.model || !!pendingModel.value));
const filesEnabled = computed(() => !needsTarget.value && uploadExtensions.value.length > 0);
const repairReason = computed(() => {
  if (demo.value) return '请联系分享者检查开放的模型，或在其他可用的 Harness 中开始新对话。';
  const entry = repairTarget.value && settingsStore.registered.get(repairTarget.value);
  if (!entry) return '这个 Harness 未注册。';
  if (!entry.personal_enabled) return '你已停用这个 Harness。';
  if (entry.available) return '请在设置中勾选要使用的模型。';
  if (entry.reason === 'CATALOG_UNAVAILABLE') return '未能获取模型目录，请稍后检查连接。';
  if (entry.reason === 'DISCONNECTED') return '请在设置中检查已启用的连接和模型。';
  return (
    entry.connection_message ||
    (entry.reason === 'LOGIN_REQUIRED'
      ? '请检查账号连接或重新登录。'
      : '请去「设置 → Harness 设置」检查程序状态。')
  );
});
const { isMobile } = useSidebarLayout();
const mobileMenuAnchor = computed(() =>
  isMobile.value ? (composerBoxRef.value ?? undefined) : undefined,
);
const optionProps = computed(() => ({
  mobile: isMobile.value,
  harnessId: displayedChoice.value.harnessId,
  canChangeHarness: true,
  previousHarness: question.value?.target && !props.child ? branchStore.combo(props.branchId).harnessId : undefined,
  model: displayedChoice.value.model,
  effort: displayedChoice.value.effort,
  needsEffort: !!pendingModel.value && !savingChoice.value,
  disabled: frozen.value || isSubmitting.value,
  verifying: accessBlocked.value || waitingForSettings.value,
  saving: saving.value,
}));
const options = ref<InstanceType<typeof ComposerOptions>>();
async function chooseTarget(forceHarness = false) {
  toolsOpen.value = false;
  await nextTick();
  const harness = forceHarness || !saved.value.harnessId || repairTarget.value;
  const field = harness ? 'harness' : mismatch.value ? 'effort' : 'model';
  options.value?.openPicker(field);
}
const filesLocked = computed(() =>
  accessBlocked.value || waitingForSettings.value ||
  (!home.value && (props.child ? frozen.value : branchStore.questionFilesLocked(props.branchId))),
);
const acceptAttr = computed(() => buildAcceptAttribute(uploadExtensions.value));
const attachHint = computed(() => {
  if (filesLocked.value) return '当前草稿暂时无法添加附件';
  if (needsTarget.value) return '请先选好 Harness、模型和思考强度';
  if (!filesEnabled.value) return '当前无法上传文件';
  return '添加附件（支持多选、拖入或粘贴截图）';
});

const hasAttachmentsOrFocus = computed(
  () => draftSlot.value.uploads.length > 0 || draftSlot.value.focusAttachmentIds.length > 0,
);

const picker = ref<InstanceType<typeof SessionPicker>>();
const referenceKey = computed(() =>
  props.homeProjectId ? 'home:' + props.homeProjectId : props.branchId,
);
const references = computed<SessionCandidate[]>({
  get: () =>
    props.child ? (props.child.references ?? []) : (branchStore.referenceDrafts[referenceKey.value] ?? []),
  set: (rows) => {
    if (props.child) branchStore.updateChild({ references: rows });
    else branchStore.referenceDrafts[referenceKey.value] = rows;
  },
});
const questionText = computed(() =>
  (rawQuestion.value || draft.value).trim() || (references.value.length ? '引用会话' : ''),
);
const hasQuestion = computed(() => !!questionText.value);
function onMention(e: InputEvent) {
  const field = e.target;
  if (
    !picker.value || e.isComposing || e.data !== '@' || e.inputType !== 'insertText' ||
    !(field instanceof HTMLTextAreaElement) || filesLocked.value || isSubmitting.value
  ) return;
  if (/[a-z0-9._%+-]$/i.test(field.value.slice(0, field.selectionStart))) return;
  e.preventDefault();
  picker.value.show('mention');
}
const draggingSession = useSessionDrop(
  composerBoxRef,
  () => !picker.value || filesLocked.value || isSubmitting.value,
  (value) => picker.value?.drop(value),
);

const stopping = computed(
  () => activeRun.value?.visible_status === 'cancelling' || (!!stop.value),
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

const modelError = computed(() => {
  if (props.child) {
    const error = props.child.error;
    return error && needsModelRecovery(error.code) ? error : null;
  }
  const banner = branchStore.modelRecoveryBanner;
  return banner?.branchId === props.branchId ? banner : null;
});
const showModelRecovery = computed(() => !!modelError.value || !!connectionCheck.value);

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
    !saved.value.harnessId ||
    !saved.value.model ||
    saving.value ||
    !!pendingModel.value,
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
    question: questionText.value,
    uploads: draftSlot.value.uploads.map((u) => ({
      state: u.state,
      availability: u.attachment?.availability,
    })),
    hasMissingFocus: hasMissingFocus.value,
    isStale: draftSlot.value.isStale,
    isBranchBusy: props.child
      ? !!props.child.conflict
      : (!!stopId.value && !canQueue.value) || stopping.value || !!branchStore.queueBusy[props.branchId] ||
        !!command.value ||
        branchStore.versionBusy(props.branchId),
    isPreparing: frozen.value,
    isModelBlocked: isModelBlocked.value,
    isSubmitting: isSubmitting.value,
  }),
);

const sendHint = computed(() => {
  if (accessBlocked.value) return '';
  if (activeRun.value || command.value || frozen.value || props.child?.conflict) return '';
  if (sendGate.value.reasonCode === 'MODEL_BLOCKED') return '';
  return sendGate.value.message;
});

function openFromHome(files?: readonly File[]) {
  if (!props.homeProjectId || branchStore.activeSession) return;
  const { harnessId, model, effort } = saved.value;
  void branchStore.beginSession(props.homeProjectId, harnessId, false, {
    choice: { harnessId, model, effort },
    verbosity: verbosity.value,
    references: references.value,
    source: referenceKey.value,
    files,
  });
}

function handleIncomingFiles(files: readonly File[]) {
  if (accessBlocked.value || waitingForSettings.value) return;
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
  if (accessBlocked.value || waitingForSettings.value) return;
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

const sideBar = useRightSidebar();
async function handleSend() {
  if (voice.active || composing.value || accessBlocked.value || (activeRun.value && !canQueue.value) || stopping.value || command.value || isSubmitting.value || needsDraftRetry.value)
    return;
  if (!home.value && !props.child && sideBar?.sideAllowed.value &&
    /^\/btw(?:\s|$)/.test(draft.value.trim())) {
    if (hasAttachmentsOrFocus.value || quotes.value.length || references.value.length) {
      pushToast('请在侧聊输入框中添加引用和附件。', { variant: 'warning' });
      return;
    }
    if (sideBar.side.start(props.branchId, undefined, draft.value.trim().slice(4).trim())) draft.value = '';
    return;
  }
  if (needsTarget.value) return void chooseTarget();
  if (!sendGate.value.allowed) {
    if (sendGate.value.reasonCode === 'EMPTY_QUESTION' && hasAttachmentsOrFocus.value) {
      focusInput();
    } else if (sendGate.value.message) {
      pushToast(sendGate.value.message, { variant: 'warning', durationMs: 2400 });
    }
    return;
  }
  if (
    references.value.length && !quotes.value.length && !draft.value.trim() &&
    (props.child || canQueue.value || question.value?.target)
  )
    draft.value = '引用会话';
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
    if (props.branchId !== branchId) return;
    pushToast('发送失败', {
      variant: 'danger',
      description: err instanceof Error ? err.message : undefined,
    });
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

async function handleApprovalReply(decision: 'allow_once' | 'allow_always' | 'deny') {
  if (!canApprove.value) return;
  const approval = pendingApproval.value;
  if (!approval) return;
  isApproving.value = true;
  try {
    await runStore.replyApproval(approval.approval_id, approval.run_id, decision);
    pushToast(decision === 'deny' ? '已拒绝该操作' : decision === 'allow_always' ? '已选择始终允许' : '已允许本次操作', {
      variant: decision === 'deny' ? 'info' : 'success',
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
        branchStore.clearModelRecoveryBanner(props.branchId);
      pushToast('连接正常', { variant: 'success' });
    } else {
      pushToast(res?.connection_message || '暂时无法确认所选模型可用，请检查 Harness 设置。', {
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
    :class="compact ? 'px-3.5 pb-3' : 'composer-spacing px-4 sm:px-6'"
  >
    <div
      class="mx-auto max-h-[30dvh] w-full space-y-2 overflow-y-auto pb-2 empty:hidden"
      style="max-width: var(--reading-max-width)"
    >
      <AuxiliaryTasks v-if="branchId && !child" :branch="branchId" />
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
              : '还没有可用的 Harness，请先去「设置 → Harness 设置」完成配置。你输入的内容会保留。'
          }}</span>
          <div class="flex flex-wrap gap-2">
            <Button
              v-if="repairTarget && settingsStore.askableHarnessIds.length"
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
        :catalog-state="currentCap?.catalog_state"
        :checking="!!connectionCheck"
        :lookup-failed="lookupFailed"
        :disabled="frozen || saving || isSubmitting"
        :default-label="recoveryModel && (recoveryModel.label || recoveryModel.id)"
        @switch="selectCombo"
        @choose="chooseTarget()"
        @check="handleRetryConnection"
        @use-default="selectCombo(recovery.model, recovery.effort)"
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
      <p
        v-if="voice.holding && voice.phase === 'recording'"
        role="status"
        class="select-none pb-2 text-center text-[13px] text-[var(--text-secondary)]"
      >
        <span v-if="voice.release === 'cancel'" class="font-semibold text-[var(--status-danger)]">松开取消</span>
        <span v-else-if="voice.release === 'send'" class="font-semibold text-[var(--text-primary)]">松开发送</span>
        <template v-else>松手填入 · ↑ 取消 · → 发送</template>
      </p>
      <ComposerDirectory class="mb-2" />
      <AttachmentDropZone
        :disabled="filesLocked || !filesEnabled"
        :test-id="`composer-drop-zone-${paneRole}`"
        class="rounded-[var(--composer-radius)]"
        @files-dropped="handleIncomingFiles"
      >
        <div
          ref="composerBoxRef"
          data-testid="composer-box"
          class="composer-box composer-surface @container pointer-events-auto relative"
          @focusin="activateComposer"
          @focusout="handleBoxFocusOut"
          @paste="handlePaste"
          @beforeinput="onMention"
        >
          <div
            v-if="draggingSession"
            class="pointer-events-none absolute inset-0 z-30 flex items-center justify-center gap-2 rounded-[inherit] bg-[var(--bg-surface)] text-sm text-[var(--text-primary)]"
          >
            松开引用会话
          </div>
          <p
            v-if="sendHint"
            role="status"
            class="px-2 pb-1 text-[13px] text-[var(--status-warning)]"
          >
            {{ sendHint }}
          </p>
          <CompressionProgress
            v-if="!child && branchStore.switching[branchId]?.compression"
            :state="branchStore.switching[branchId]!.compression!"
            :readonly="branchStore.switching[branchId]?.can_cancel === false"
            @cancel="branchStore.cancelSwitch(branchId)"
          />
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

          <div
            class="flex max-h-[18dvh] flex-wrap gap-1.5 overflow-y-auto"
            :class="{ 'mb-1.5 px-1 pt-1': quotes.length || references.length || hasAttachmentsOrFocus }"
          >
            <div
              v-for="(quote, index) in quotes"
              :key="index"
              data-testid="draft-quote"
              class="draft-chip"
              :title="[quote.text, quote.note].filter(Boolean).join('\n\n')"
            >
              <MessageSquareText :size="14" class="shrink-0 text-[var(--text-muted)]" aria-hidden="true" />
              <span class="truncate">{{ quote.text }}</span>
              <button
                type="button"
                class="draft-remove grid size-5 shrink-0 cursor-pointer place-items-center rounded-full text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)]"
                :aria-label="`移除引用 ${index + 1}`"
                :disabled="isSubmitting || awaitingDraft"
                @click="removeQuote(index)"
              >
                <X :size="14" />
              </button>
            </div>
            <DraftAttachmentsBar
              v-if="hasAttachmentsOrFocus"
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
            <SessionPicker
              v-if="!demo"
              :key="child?.key ?? referenceKey"
              ref="picker"
              v-model="references"
              :branch="child ? '' : branchId"
              :title="child ? '新分支' : branchStore.branchesById[branchId]?.title ?? '新会话'"
              :disabled="filesLocked || isSubmitting"
              @focus-composer="focusInput"
            />
          </div>

          <div v-if="voice.active" data-voice-active class="flex items-start gap-2">
            <p
              v-if="voice.transcript"
              ref="voicePreview"
              class="max-h-24 min-w-0 flex-1 overflow-auto whitespace-pre-wrap break-words px-2 py-1 text-sm text-[var(--text-secondary)]"
              aria-live="polite"
            >{{ voice.transcript }}</p>
            <Button
              v-if="stopId"
              data-testid="composer-stop-button"
              variant="ghost"
              size="xs"
              class="ml-auto"
              :disabled="stopping || !canStop"
              :aria-busy="stopping"
              @click="handleCancelRun"
            >
              <span class="scale-[1.08333]">{{ stopping ? '正在停止生成' : '停止生成' }}</span>
            </Button>
          </div>
          <ComposerLayout :text="draft">
            <ComposerWriting
              ref="textareaRef"
              v-model="draft"
              :disabled="frozen || isSubmitting"
              :readonly="isSubmitting || awaitingDraft"
              :loading="readPhase !== 'idle' && readPhase !== 'immediate' && !isSubmitting"
              :placeholder="voice.active || isSubmitting || awaitingDraft ? '' : undefined"
              @compositionstart="composing = true"
              @compositionend="composing = false"
              @keydown="handleTextareaKeydown"
            >
              <template #emptyTouch>
                <!-- 触点从按下起就落在非编辑层，长按判定前不触发系统选词。 -->
                <div
                  v-if="!voice.disabled && (!voice.active || voice.holding)"
                  aria-hidden="true"
                  class="voice-touch absolute inset-0 touch-none select-none"
                  @pointerdown.prevent="voice.down($event, true)"
                  @pointermove="voice.move"
                  @pointerup="voice.up"
                  @pointercancel="voice.up"
                  @lostpointercapture="voice.up"
                  @touchstart.prevent
                  @contextmenu.prevent
                  @selectstart.prevent
                  @vue:before-unmount="voice.detachField"
                />
              </template>
            </ComposerWriting>
            <template #tools>
              <Button
                v-if="voice.active"
                variant="ghost"
                size="icon"
                class="size-9 rounded-full text-[var(--text-primary)]"
                aria-label="取消录音"
                title="取消录音"
                @click="voice.cancel"
              >
                <X :size="23" :stroke-width="1.9" aria-hidden="true" />
              </Button>
              <ComposerTools
                v-else
                v-model:open="toolsOpen"
                v-model:verbosity="verbosity"
                :mobile-anchor="mobileMenuAnchor"
                :verbosity-disabled="optionProps.disabled || optionProps.verifying"
                :disabled="filesLocked || (!needsTarget && !filesEnabled)"
                :attach-hint="attachHint"
                :materials-count="inheritedMaterials.length ? currentMaterialsResp?.available_count : undefined"
                :show-quota="hasQuota"
                :sessions="!demo && !filesLocked && !isSubmitting"
                :sessions-in-menu="isMobile"
                :manage-sessions="!demo && !child && !!branchId && !isSubmitting"
                @sessions="picker?.show($event ? 'manage' : 'pick')"
                @attach="handleOpenFilePicker"
                @open-materials="emit('open-materials')"
              >
                <template #context>
                  <ContextRemainingBadge :branch-id="child || home || question?.target ? null : branchId">—</ContextRemainingBadge>
                </template>
                <template #quota>
                  <UsageBar
                    mode="summary"
                    :harness-id="saved.harnessId"
                    :model-id="selected.model"
                  />
                </template>
              </ComposerTools>
            </template>
            <template v-if="voice.active" #recording>
              <VoiceInputStatus
                :phase="voice.phase"
                :seconds="voice.seconds"
                :levels="voice.levels"
                :slipping="voice.release === 'cancel'"
              />
            </template>
            <template #actions>
              <ComposerOptions
                v-if="!voice.active"
                ref="options"
                :key="child?.key ?? homeProjectId ?? branchId"
                v-bind="optionProps"
                :mobile-anchor="mobileMenuAnchor"
                @update:harness-id="selectHarness"
                @update:model="selectCombo($event, selected.effort)"
                @update:effort="selectCombo(selected.model, $event)"
              />
              <Button
                v-if="voice.enabled"
                :variant="voice.active ? 'accent' : 'ghost'"
                size="icon"
                class="voice-mic size-9 touch-none rounded-full"
                :disabled="voice.disabled || voice.phase === 'finishing'"
                :aria-disabled="voice.phase === 'starting' || undefined"
                :aria-label="voiceLabel"
                :title="voice.active ? voiceLabel : '点击录音，也可按住说话'"
                @pointerdown="voice.down($event)"
                @pointermove="voice.move"
                @pointerup="voice.up"
                @pointercancel="voice.up"
                @lostpointercapture="voice.up"
                @contextmenu.prevent
                @click="voice.phase !== 'starting' && voice.click($event)"
              >
                <Mic v-if="!voice.active" :size="20" aria-hidden="true" />
                <Square v-else-if="voice.phase === 'recording'" :size="15" fill="currentColor" aria-hidden="true" />
                <LoaderCircle v-else :size="18" class="motion-safe:animate-spin" aria-hidden="true" />
              </Button>
              <Button
                v-if="stopId && !voice.active"
                variant="accent"
                data-testid="composer-stop-button"
                size="icon"
                class="size-9 rounded-full"
                :disabled="stopping || !canStop"
                :aria-label="stopping ? '正在停止生成' : '停止生成'"
                :aria-busy="stopping"
                :title="stopping ? '正在停止生成' : '停止生成'"
                @click="handleCancelRun"
              >
                <LoaderCircle
                  v-if="stopping"
                  :size="18"
                  aria-hidden="true"
                  class="motion-safe:animate-spin"
                />
                <Square v-else :size="15" fill="currentColor" aria-hidden="true" />
              </Button>
              <ComposerSendButton
                v-if="!voice.active && (!stopId || canQueue) && (hasQuestion || hasAttachmentsOrFocus || isSubmitting || preparingChild)"
                :label="sendLabel"
                :disabled="(!sendGate.allowed && !(needsTarget && hasQuestion && !waitingForSettings)) || needsDraftRetry || accessBlocked || composing || saving"
                :busy="isSubmitting || preparingChild"
                :title="needsDraftRetry ? '请先重试保存草稿' : (sendGate.message ?? sendLabel)"
                @click="handleSend"
              />
            </template>
          </ComposerLayout>
        </div>
      </AttachmentDropZone>
    </div>
  </section>
</template>

<style scoped>
.voice-mic, .voice-touch {
  -webkit-touch-callout: none;
}
.voice-touch {
  display: none;
  -webkit-user-select: none;
}
@media (any-pointer: coarse) {
  .voice-touch {
    display: block;
    cursor: text;
  }
}
</style>
