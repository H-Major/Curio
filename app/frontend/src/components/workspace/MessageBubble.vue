<script setup lang="ts">
import PathText from './PathText.vue';
import { locateAnchor } from '@/engine/anchorLocator';
import { buildSelectableTextModel } from '@/engine/textModel';
import {
  computed,
  defineAsyncComponent,
  inject,
  nextTick,
  onBeforeUnmount,
  onMounted,
  ref,
  watch,
} from 'vue';
import { AlertTriangle } from 'lucide-vue-next';
import AnswerDownload from '@/components/attachments/AnswerDownload.vue';
import AttachmentTypeIcon from '@/components/attachments/AttachmentTypeIcon.vue';
import { formatFileSize } from '@/engine/attachmentRules';
import SessionNote from './SessionNote.vue';
import FollowupBubble from './FollowupBubble.vue';
import MessageAttachmentStrip from '@/components/attachments/MessageAttachmentStrip.vue';
import Alert from '@/components/ui/Alert.vue';
import RetryActions from './RetryActions.vue';
import QuestionEditor from './QuestionEditor.vue';
import {
  ThrottledRenderController,
  applyHighlightsToDom,
  setSourceVisible,
  extractAnchorFromRange,
  isPointInSelection,
  parseAttachmentCitationHref,
  resolveEffectivePreviewKind,
} from '@/engine';
import { formatErrorDisplay } from '@/lib/errorMessages';
import type { ViewportRect } from '@/lib/floatingPosition';
import { pushToast } from '@/lib/toast';
import { useBranchStore, useRunStore, useSettingsStore } from '@/stores';
import type {
  AnchorInput,
  AnchorRecord,
  AnswerIndex,
  Attachment,
  MessageVersionDetail,
  QuestionFiles,
  QuestionEdit,
  ResponseVerbosity,
  RunSnapshot,
  SelectionAnchorRecord,
  SessionMessage,
} from '@/types/api';
import AnswerActions from './AnswerActions.vue';
import AnswerBranchMenu from './AnswerBranchMenu.vue';

import { revealMessageKey } from '@/composables/useConversationViewport';
import { useTimelineStore } from '@/stores/timeline';
import { useTimelineElapsed } from '@/composables/useTimelineElapsed';
import { blocks, type Block } from '@/engine/timeline';
import {
  buildStatusMeta,
  formatStatusDuration,
  hasActiveToolInItems,
  hasTrailingTextAfterOffset,
  resolveTurnStatus,
  type ExecutionStatusHeader,
} from '@/engine/executionStatus';
import ChangedFiles from '@/components/development/ChangedFiles.vue';
import ExecutionStatusRow from '@/components/development/ExecutionStatusRow.vue';
const TimelineBlock = defineAsyncComponent(
  () => import('@/components/development/TimelineBlock.vue'),
);
const timelines = useTimelineStore();
const props = withDefaults(
  defineProps<{
    branchId: string;
    questionMessageId: string;
    delivery?: 'sending';
    questionVersionId?: string | null;
    questionText: string;
    pathSpans?: import('@/lib/pathSpans').PathSpan[];
    questionCreatedAt: string;
    questionFiles?: QuestionFiles | null;
    pendingSessionMessage?: SessionMessage;
    version: MessageVersionDetail | null;
    allVersions?: AnswerIndex[];
    canRegenerate?: boolean;
    regenerateDisabledReason?: string | null;
    isLastTurn?: boolean;
    isHistoricalMode?: boolean;
    activeRun?: RunSnapshot | null;
    paneRole?: 'primary' | 'parent';
    compact?: boolean;
  }>(),
  {
    delivery: undefined,
    pendingSessionMessage: undefined,
    pathSpans: undefined,
    questionVersionId: null,
    questionFiles: null,
    allVersions: () => [],
    canRegenerate: false,
    regenerateDisabledReason: null,
    isLastTurn: false,
    isHistoricalMode: false,
    activeRun: null,
    paneRole: 'primary',
    compact: false,
  },
);

const emit = defineEmits<{
  'jump-child': [branchId: string];
  'open-anchor-popover': [
    payload: {
      anchors: AnchorRecord[];
      rect: { top: number; left: number; width: number; height: number };
    },
  ];
  'branch-source': [
    payload: {
      anchor: AnchorInput;
      sideOnly?: boolean;
      rect: { top: number; left: number; width: number; height: number };
    },
  ];
  'switch-version': [versionId: string];
  regenerate: [
    payload: {
      model: string | null;
      effort: string | null;
      responseVerbosity: ResponseVerbosity;
    },
  ];
  retry: [runId: string, edit?: QuestionEdit];
}>();

const settingsStore = useSettingsStore();
const runStore = useRunStore();
const branchStore = useBranchStore();

const questionBubbleRef = ref<HTMLElement | null>(null);
const answerBubbleRef = ref<HTMLElement | null>(null);
const answerMenu = ref<{ branchId: string; versionId: string; rect: ViewportRect } | null>(null);
const answerFlashing = ref(false);
const contentEl = ref<HTMLElement | null>(null);
const renderedHtml = ref('');
const renderedSegments = ref<string[]>([]);
const degradedJumpAnchor = ref<SelectionAnchorRecord | null>(null);
const activeFlashAnchorId = ref<string | null>(null);
const questionFlashing = ref(false);
const flashingGuidance = ref<string>();
const guidance = computed(() => shownRun.value?.guidance ?? props.version?.guidance ?? []);
const hasAnswerText = computed(() => effectiveRawText.value.trim().length > 0);
const leadingGuidance = computed(() =>
  hasAnswerText.value
    ? guidance.value.filter((note) => (note.answer_offset ?? 0) <= 0)
    : guidance.value,
);
const inlineGuidance = computed(() =>
  hasAnswerText.value
    ? guidance.value.filter((note) => (note.answer_offset ?? 0) > 0)
    : [],
);
const executionId = computed(() => shownRun.value?.run_id ?? props.version?.run_id ?? '');
const timeline = computed(() => timelines.views[executionId.value]);
watch(
  () => props.version?.execution_id,
  (id) => {
    if (id && props.isHistoricalMode && !timelines.views[id]) void timelines.sync(id);
  },
  { immediate: true },
);
const timelineBlocks = computed(() => blocks(timeline.value));
const inlineSlots = computed(() =>
  [
    ...inlineGuidance.value.map((note) => ({
      id: note.item_id,
      offset: note.answer_offset ?? 0,
      note,
      block: null,
    })),
    ...timelineBlocks.value.map((block) => ({
      id: block.id,
      offset: block.answer_offset,
      note: null,
      block,
    })),
  ].sort((a, b) => a.offset - b.offset),
);
const inlineGuidanceKey = computed(() =>
  inlineSlots.value.map((slot) => slot.id + ':' + slot.offset).join(','),
);
const stepCount = computed(
  () => timeline.value?.items.filter((i) => i.kind === 'tool').length ?? 0,
);
let flashClearTimer: ReturnType<typeof setTimeout> | null = null;
let questionFlashTimer: ReturnType<typeof setTimeout> | null = null;

const effectiveQuestionFiles = computed<QuestionFiles | null>(() => {
  if (props.activeRun?.question_files) return props.activeRun.question_files;
  return props.questionFiles ?? null;
});
const questionNote = computed(
  () => effectiveQuestionFiles.value?.session_message ?? props.pendingSessionMessage,
);
const showsQuestionText = computed(
  () =>
    !questionNote.value ||
    (questionNote.value.direction === 'shared' && props.questionText !== '引用会话'),
);

const effectiveQuestionVersionId = computed<string | null>(
  () =>
    effectiveQuestionFiles.value?.question_version_id ??
    props.questionVersionId ??
    props.version?.id ??
    null,
);

const isStreamingRun = computed(() => {
  if (!props.activeRun) return false;
  if (props.version && props.activeRun.answer_version_id !== props.version.id) return false;
  return (
    props.activeRun.visible_status === 'queued' ||
    props.activeRun.visible_status === 'running' ||
    props.activeRun.visible_status === 'cancelling'
  );
});

// A terminal event may precede its version detail. Keep using that run
// until the matching persisted answer becomes available, including empty replace.
const shownRun = computed(() => {
  const version = props.version;
  if (props.activeRun && (!version || props.activeRun.answer_version_id === version.id))
    return props.activeRun;
  if (version?.run_id && ['queued', 'running', 'cancelling'].includes(version.status)) {
    const run = runStore.runsById[version.run_id];
    if (run?.answer_version_id === version.id) return run;
  }
  return null;
});
const savedChangedFiles = computed(() =>
  !props.activeRun || props.version?.run_id === props.activeRun.run_id
    ? props.version?.changed_files
    : undefined,
);
const effectiveRawText = computed(() => shownRun.value?.text ?? props.version?.raw_text ?? '');
const effectiveStatus = computed(
  () => shownRun.value?.visible_status ?? props.version?.status ?? 'completed',
);

const runningActivity = computed(() =>
  effectiveStatus.value === 'running' ? shownRun.value?.tool_activity : null,
);
const fallbackElapsedActive = computed(
  () =>
    isStreamingRun.value &&
    (effectiveStatus.value === 'running' || effectiveStatus.value === 'cancelling'),
);
const elapsed = useTimelineElapsed(() => timeline.value?.head, isStreamingRun, {
  fallbackTicking: fallbackElapsedActive,
  resetKey: () => executionId.value || props.version?.id || '',
});
const timelineEnded = computed(
  () => !isStreamingRun.value || timeline.value?.head.phase === 'ended',
);
const toolBlocks = computed(() =>
  timelineBlocks.value.filter((block) => block.items[0]?.kind === 'tool'),
);
const hasActiveTool = computed(
  () =>
    !timelineEnded.value &&
    (timeline.value?.items.some(
      (i) => i.kind === 'tool' && (i.body.state === 'in_progress' || i.body.state === 'pending'),
    ) ??
      false),
);
const backgroundCount = computed(() => timeline.value?.head.background_count ?? 0);
const turnElapsedMs = computed<number | null>(() => {
  if (elapsed.value !== null) return elapsed.value;
  if (!timeline.value && props.version?.execution_summary?.duration_ms != null) {
    return props.version.execution_summary.duration_ms;
  }
  return null;
});
const turnStatus = computed(() =>
  resolveTurnStatus({
    effectiveStatus: effectiveStatus.value,
    isStreamingRun: isStreamingRun.value,
    head: timeline.value?.head,
    hasActiveTool: hasActiveTool.value,
    toolActivity: runningActivity.value,
  }),
);
const turnDurationText = computed(() =>
  turnStatus.value.showElapsed
    ? formatStatusDuration(turnElapsedMs.value, isStreamingRun.value)
    : '',
);
const activeTailToolBlockId = computed<string | null>(() => {
  if (toolBlocks.value.length < 2) return null;
  if (!isStreamingRun.value || turnStatus.value.label !== '执行中') return null;
  const last = toolBlocks.value[toolBlocks.value.length - 1];
  if (!hasActiveToolInItems(last.items, timelineEnded.value)) return null;
  if (hasTrailingTextAfterOffset(effectiveRawText.value, last.answer_offset)) return null;
  return last.id;
});

const effectiveError = computed(() => shownRun.value?.error ?? props.version?.error ?? null);

const isRemnant = computed(
  () =>
    effectiveStatus.value === 'failed' ||
    effectiveStatus.value === 'cancelled' ||
    effectiveStatus.value === 'interrupted',
);

const isBranchBusy = computed(
  () =>
    branchStore.versionBusy(props.branchId) ||
    runStore.getActiveRunForBranch(props.branchId) !== null ||
    !!runStore.stoppingRun(props.branchId),
);

const retryRunId = computed(() => {
  if (!isRemnant.value || props.isHistoricalMode || !props.isLastTurn || isBranchBusy.value) {
    return null;
  }
  return props.activeRun?.run_id ?? props.version?.run_id;
});

const editingRun = ref<string | null>(null);
const retryActions = computed(() => {
  const runId = retryRunId.value;
  if (!runId || editingRun.value) return null;
  const command = branchStore.commands[props.branchId];
  return {
    canEdit: !questionNote.value || questionNote.value.direction === 'shared',
    disabled: !!command,
    retrying: command?.kind === 'retry',
    onEdit: () => { editingRun.value = runId; },
    onRetry: () => emit('retry', runId),
  };
});
watch(retryRunId, (id) => {
  if (id !== editingRun.value) editingRun.value = null;
});

const topStatusHeader = computed<ExecutionStatusHeader | null>(() => {
  if (toolBlocks.value.length > 0) return null;
  if (!isStreamingRun.value && !isRemnant.value) return null;
  const legacySteps =
    !timeline.value && isRemnant.value ? props.version?.execution_summary?.total_steps : undefined;
  return {
    icon: turnStatus.value.icon,
    label: turnStatus.value.label,
    tone: turnStatus.value.tone,
    motion: turnStatus.value.motion,
    live: turnStatus.value.live,
    meta: buildStatusMeta({
      steps: legacySteps,
      durationText: turnDurationText.value,
      backgroundCount: backgroundCount.value,
    }),
  };
});

// 纯对话的单行进度占用原有问答间距，完成后正文和上一问均不挪动。
const compactProgress = computed(() => !!topStatusHeader.value && isStreamingRun.value);

const bottomStatusHeader = computed<ExecutionStatusHeader | null>(() => {
  if (toolBlocks.value.length === 1) return null;
  if (toolBlocks.value.length >= 2) {
    if (activeTailToolBlockId.value !== null) return null;
    return {
      icon: turnStatus.value.icon,
      label: turnStatus.value.label,
      tone: turnStatus.value.tone,
      motion: turnStatus.value.motion,
      live: turnStatus.value.live,
      meta: buildStatusMeta({
        steps: stepCount.value,
        durationText: turnDurationText.value,
        backgroundCount: backgroundCount.value,
      }),
    };
  }
  if (isStreamingRun.value || isRemnant.value) return null;
  if (backgroundCount.value > 0) {
    return {
      icon: 'check',
      label: '已完成',
      tone: 'secondary',
      motion: 'none',
      live: false,
      meta: buildStatusMeta({
        durationText: turnDurationText.value,
        backgroundCount: backgroundCount.value,
      }),
    };
  }
  if (!timeline.value && props.version?.execution_summary?.total_steps) {
    return {
      icon: 'terminal',
      label: '执行摘要',
      tone: 'muted',
      motion: 'none',
      live: false,
      meta: buildStatusMeta({
        steps: props.version.execution_summary.total_steps,
        durationText: formatStatusDuration(props.version.execution_summary.duration_ms, false),
      }),
    };
  }
  return null;
});

function blockHeader(block: Block): ExecutionStatusHeader | null {
  if (block.items[0]?.kind !== 'tool') return null;
  if (toolBlocks.value.length === 1) {
    return {
      icon: turnStatus.value.icon,
      label: turnStatus.value.label,
      tone: turnStatus.value.tone,
      motion: turnStatus.value.motion,
      live: turnStatus.value.live,
      meta: buildStatusMeta({
        steps: stepCount.value || block.items.length,
        durationText: turnDurationText.value,
        backgroundCount: backgroundCount.value,
      }),
      showPreview: hasActiveToolInItems(block.items, timelineEnded.value),
    };
  }
  if (block.id === activeTailToolBlockId.value) {
    return {
      icon: 'spinner',
      label: '执行中',
      tone: 'muted',
      motion: 'spin',
      live: true,
      meta: buildStatusMeta({
        steps: block.items.length,
        durationText: turnDurationText.value,
        backgroundCount: backgroundCount.value,
      }),
      showPreview: true,
    };
  }
  return {
    icon: 'terminal',
    label: '执行步骤',
    tone: 'muted',
    motion: 'none',
    live: false,
    meta: buildStatusMeta({ steps: block.items.length }),
    showPreview: false,
  };
}

function blockShowsRetry(block: Block): boolean {
  return toolBlocks.value.length === 1 && block.items[0]?.kind === 'tool';
}

const canBranchFromAnswer = computed(() => {
  if (props.isHistoricalMode || branchStore.versionBusy(props.branchId)) return false;
  if (props.version?.role !== 'assistant' || props.version.status !== 'completed') return false;
  if (effectiveStatus.value !== 'completed') return false;
  if (runStore.isRunCancelledLocallyOrVisibly(props.version.run_id)) return false;
  return true;
});

function closeAnswerMenu(restoreFocus = false) {
  answerMenu.value = null;
  if (restoreFocus) answerBubbleRef.value?.focus({ preventScroll: true });
}

watch(
  [
    canBranchFromAnswer,
    () => props.branchId,
    () => props.version?.id,
    () => props.paneRole,
    () => branchStore.currentBranchId,
    () => branchStore.childSession?.key,
  ],
  () => closeAnswerMenu(),
);

function openAnswerMenu(event: MouseEvent | KeyboardEvent) {
  const bubble = answerBubbleRef.value;
  const version = props.version;
  if (!bubble || !version || !canBranchFromAnswer.value) return;
  const target = event.target;
  if (
    target instanceof Element &&
    target.closest(
      'a, button, input, textarea, select, [contenteditable], [data-guidance-slot], [role="button"]:not([data-anchor-ids])',
    )
  )
    return;
  let left: number, top: number;
  if (event instanceof KeyboardEvent) {
    const rect = bubble.getBoundingClientRect();
    const pane = bubble.closest('[data-message-scroll]')?.getBoundingClientRect();
    left = Math.max(rect.left, pane?.left ?? 0) + 16;
    top = Math.min(
      rect.bottom,
      Math.max(rect.top, pane?.top ?? 0) + 12,
      pane?.bottom ?? innerHeight,
    );
  } else {
    if (isPointInSelection(event)) return;
    left = event.clientX;
    top = event.clientY;
  }
  event.preventDefault();
  branchStore.clearActiveSelection();
  answerMenu.value = {
    branchId: props.branchId,
    versionId: version.id,
    rect: { left, top, width: 0, height: 0 },
  };
}

function createFromAnswerMenu() {
  const menu = answerMenu.value;
  closeAnswerMenu();
  if (
    !menu ||
    menu.branchId !== props.branchId ||
    menu.versionId !== props.version?.id
  )
    return;
  createFromAnswer(menu.rect);
}

function createFromAnswer(rect: ViewportRect) {
  if (!canBranchFromAnswer.value || !props.version) return;
  branchStore.clearActiveSelection();
  emit('branch-source', {
    anchor: { kind: 'answer', message_version_id: props.version.id },
    rect,
  });
}

const reveal = inject(revealMessageKey, (target, block) => {
  target.scrollIntoView?.({ block, behavior: 'smooth' });
});

let renderController: ThrottledRenderController | null = null;

const pendingJump = computed(() => {
  const target = branchStore.jumpHighlightTarget;
  if (!target || target.branchId !== props.branchId || target.versionId !== props.version?.id) {
    return null;
  }
  const targetPane = target.targetPane ?? 'any';
  if (targetPane !== 'any' && targetPane !== props.paneRole) {
    return null;
  }
  return target;
});

function syncHighlights() {
  void nextTick(() => {
    const el = contentEl.value;
    if (!el) return;

    if (isStreamingRun.value || !props.version) return;
    const jump = pendingJump.value;
    const anchors = props.version.anchors;
    if (!jump && !anchors.length && !el.querySelector('.curio-anchor-mark')) return;
    // 异步 Markdown 尚未完成首次渲染前，不提前消费回跳定位目标
    if (jump && !renderedHtml.value && effectiveRawText.value.trim().length > 0) return;

    const answerJump = jump?.anchor.kind === 'answer';
    const flashAnchorId = answerJump
      ? undefined
      : jump && 'id' in jump.anchor
        ? jump.anchor.id
        : (activeFlashAnchorId.value ?? undefined);
    const report = applyHighlightsToDom(el, anchors, { flashAnchorId });
    if (!jump) return;

    // 先消费这次显式回跳，避免同一帧的其他渲染回调再次滚动；
    // 同时短暂保留闪烁锚点 ID，防止 Shiki/Mermaid 异步二次渲染抹掉闪烁高亮。
    branchStore.clearJumpHighlight();
    if (flashClearTimer) clearTimeout(flashClearTimer);
    answerFlashing.value = false;
    if (jump.anchor.kind === 'answer') {
      degradedJumpAnchor.value = null;
      activeFlashAnchorId.value = null;
      if (answerBubbleRef.value) reveal(answerBubbleRef.value, 'start');
      answerFlashing.value = true;
      flashClearTimer = setTimeout(() => {
        answerFlashing.value = false;
        flashClearTimer = null;
      }, 1500);
      return;
    }
    if (!('id' in jump.anchor)) {
      // A draft has no persisted anchor. Locate the original range without adding a clickable mark.
      const model = buildSelectableTextModel(el);
      const loc = locateAnchor(model.normalizedText, jump.anchor);
      const entry =
        loc.found && model.entries.find((e) => e.cpStart <= loc.start && loc.start < e.cpEnd);
      if (!entry || !loc.found) {
        if (answerBubbleRef.value) reveal(answerBubbleRef.value, 'start');
        return;
      }
      const source = entry.node.parentElement?.closest<HTMLElement>('.curio-source');
      if (source) setSourceVisible(source, true);
      if (entry.node.parentElement) reveal(entry.node.parentElement, 'center');
      const end = model.entries.find((e) => e.cpStart < loc.end && loc.end <= e.cpEnd);
      if (end && typeof Highlight !== 'undefined') {
        const range = document.createRange();
        range.setStart(entry.node, entry.cpToUtf16[loc.start - entry.cpStart]);
        range.setEnd(end.node, end.cpToUtf16[loc.end - end.cpStart]);
        const mark = new Highlight(range);
        CSS.highlights.set('branch-source', mark);
        setTimeout(() => {
          if (CSS.highlights.get('branch-source') === mark) CSS.highlights.delete('branch-source');
        }, 1500);
      }
      return;
    }
    if (report.flashElement) {
      degradedJumpAnchor.value = null;
      activeFlashAnchorId.value = jump.anchor.id;
      flashClearTimer = setTimeout(() => {
        activeFlashAnchorId.value = null;
        flashClearTimer = null;
      }, 1500);
      reveal(report.flashElement, 'center');
    } else {
      activeFlashAnchorId.value = null;
      degradedJumpAnchor.value = jump.anchor;
      branchStore.setDegradedAnchorNotice(props.branchId, props.version.id, jump.anchor);
    }
  });
}

let commit = 0;
const motion = window.matchMedia?.('(prefers-reduced-motion: reduce)');
function triggerRender(immediate = false) {
  const run = shownRun.value;
  const stop = run && runStore.stopping[run.run_id];
  if (isStreamingRun.value && stop) {
    // Discard the timer but leave the exact text seen at the click in place.
    commit++;
    renderController?.dispose();
    return;
  }
  renderController?.schedule(
    effectiveRawText.value,
    {
      theme: settingsStore.resolvedTheme,
      markdownTheme: settingsStore.localPrefs.markdownTheme,
      streaming: isStreamingRun.value,
      splitOffsets: inlineSlots.value.length
        ? inlineSlots.value.map((slot) => slot.offset)
        : undefined,
    },
    run
      ? {
          runId: run.run_id,
          versionId: run.answer_version_id,
          seq: run.seq,
          edges: runStore.streamEdges(run.run_id),
          immediate:
            immediate ||
            document.hidden ||
            motion?.matches ||
            !!runStore.stopping[run.run_id] ||
            !!run.pending_approval ||
            run.visible_status === 'cancelling',
        }
      : undefined,
  );
}

watch(
  () => (isStreamingRun.value ? shownRun.value?.run_id : undefined),
  (id, _, cleanup) => {
    if (!id) return;
    const release = runStore.trackStream(id);
    const catchUp = () => triggerRender(true);
    document.addEventListener('visibilitychange', catchUp);
    motion?.addEventListener?.('change', catchUp);
    cleanup(() => {
      release();
      document.removeEventListener('visibilitychange', catchUp);
      motion?.removeEventListener?.('change', catchUp);
    });
  },
  { immediate: true },
);

onMounted(() => {
  renderController = new ThrottledRenderController({
    onRendered: (result, position) => {
      const batch = ++commit;
      renderedHtml.value = result.html;
      renderedSegments.value = result.segments ?? [];
      if (position)
        void nextTick(() => {
          const run = shownRun.value;
          if (
            batch !== commit ||
            !contentEl.value ||
            document.hidden ||
            position.runId !== run?.run_id ||
            position.versionId !== run.answer_version_id ||
            contentEl.value.closest('[inert]:not([inert="false"])')
          )
            return;
          runStore.markDisplayedSeq(position.runId, position.seq);
        });
      syncHighlights();
    },
  });
  triggerRender(true);
});

onBeforeUnmount(() => {
  commit++;
  if (flashClearTimer) {
    clearTimeout(flashClearTimer);
    flashClearTimer = null;
  }
  if (questionFlashTimer) {
    clearTimeout(questionFlashTimer);
    questionFlashTimer = null;
  }
  renderController?.dispose();
  renderController = null;
});

// 跨祖先/同分支「定位来源问题」一次性滚动与柔和闪烁高亮
watch(
  [() => branchStore.questionHighlightTarget, guidance],
  ([target]) => {
    if (
      !target ||
      target.branchId !== props.branchId ||
      target.messageId !== props.questionMessageId
    ) {
      return;
    }
    void nextTick(() => {
      if (branchStore.questionHighlightTarget !== target || target.branchId !== props.branchId)
        return;
      const bubble = target.guidanceItemId
        ? Array.from(
            questionBubbleRef.value?.parentElement?.querySelectorAll<HTMLElement>(
              '[data-queue-item]',
            ) ?? [],
          ).find((el) => el.dataset.queueItem === target.guidanceItemId)
        : questionBubbleRef.value;
      if (!bubble) return;
      branchStore.clearQuestionHighlight();
      reveal(bubble, 'center');
      flashingGuidance.value = target.guidanceItemId;
      questionFlashing.value = !target.guidanceItemId;
      if (questionFlashTimer) clearTimeout(questionFlashTimer);
      questionFlashTimer = setTimeout(() => {
        questionFlashing.value = false;
        flashingGuidance.value = undefined;
        questionFlashTimer = null;
      }, 1600);
    });
  },
  { immediate: true },
);

watch(
  [
    effectiveRawText,
    isStreamingRun,
    () => shownRun.value?.run_id,
    () => shownRun.value?.seq,
    () => shownRun.value && runStore.renderEpoch[shownRun.value.run_id],
    () => shownRun.value && runStore.stopping[shownRun.value.run_id],
    () => settingsStore.resolvedTheme,
    () => settingsStore.localPrefs.markdownTheme,
    inlineGuidanceKey,
  ],
  (values, prior) => {
    triggerRender(values[4] !== prior[4] || values[8] !== prior[8]);
  },
);

// 快照刷新会替换数组引用。仅当锚点内容改变时重绘，保留正在播放的闪烁动画。
watch(
  () => JSON.stringify(props.version?.anchors),
  () => {
    degradedJumpAnchor.value = null;
    syncHighlights();
  },
);

watch(pendingJump, (target) => {
  if (target) syncHighlights();
});

function handlePreviewQuestionAttachment(payload: {
  attachment: Attachment;
  rect: { top: number; left: number; width: number; height: number };
}) {
  const versionId = effectiveQuestionVersionId.value;
  if (!versionId) return;
  branchStore.openAttachmentPreview({
    branchId: props.branchId,
    attachment: payload.attachment,
    contextQuery: { version_id: versionId },
    sourceLabel: props.isHistoricalMode ? '历史版本原问题附件' : '本次提问的附件',
    canFocusInTarget: !props.isHistoricalMode,
    targetComposerBranchId: props.branchId,
    isHistorical: props.isHistoricalMode,
    anchorRect: payload.rect,
  });
}

async function handleCitationClick(
  citationHref: string,
  rect: { top: number; left: number; width: number; height: number },
) {
  const parsed = parseAttachmentCitationHref(citationHref);
  if (!parsed) return;
  const versionId = effectiveQuestionVersionId.value;
  if (!versionId) return;

  const guided = guidance.value.length;
  const runId = shownRun.value?.run_id ?? props.version?.run_id;
  const query = guided && runId ? { run_id: runId } : { version_id: versionId };
  // 严格按该问题所属版本校验授权清单，禁止绕过或凭文件 ID 越权打开
  const auth =
    branchStore.getCachedMaterials(props.branchId, query) ??
    (await branchStore.loadBranchAttachments(props.branchId, query));
  if (!auth) return;

  const matched = auth.items.find(
    (item) => item.attachment_id.toLowerCase() === parsed.attachmentId,
  );
  if (!matched) {
    // 越权引用不产生打开操作，不泄露未授权文件是否存在
    return;
  }

  if (matched.availability === 'missing') {
    pushToast(`「${matched.name}」文件已丢失，无法打开查看。`, { variant: 'warning' });
    return;
  }

  const effectiveKind = resolveEffectivePreviewKind(matched.preview_kind, matched.media_type);
  if (effectiveKind === 'none') {
    branchStore.openAttachmentPreview({
      branchId: props.branchId,
      attachment: matched,
      contextQuery: query,
      sourceLabel: '回答引用的附件',
      canFocusInTarget: !props.isHistoricalMode,
      targetComposerBranchId: props.branchId,
      isHistorical: props.isHistoricalMode,
      anchorRect: rect,
      citation: parsed,
    });
    return;
  }

  branchStore.openAttachmentViewer({
    branchId: props.branchId,
    attachment: matched,
    contextQuery: query,
    citation: parsed,
    canFocusInTarget: !props.isHistoricalMode,
    targetComposerBranchId: props.branchId,
    isHistorical: props.isHistoricalMode,
  });
}

// 成品只在对应回答完成后读取。异步高亮和正文重新分段时复用同一份图片。
watch(
  [
    () => props.branchId,
    () => props.version?.id,
    () => (isStreamingRun.value ? undefined : JSON.stringify(props.version?.answer_files)),
  ],
  ([branchId, versionId], _, cleanup) => {
    const files = props.version?.answer_files;
    if (!versionId || isStreamingRun.value || !files?.length) return;
    const controller = new AbortController();
    const urls = new Map<string, Promise<string | undefined>>();
    const load = async (file: Attachment) => {
      const { signal } = controller;
      try {
        const { blob, contentType } = await branchStore.fetchAttachmentBlob(
          branchId,
          file.attachment_id,
          { version_id: versionId },
          signal,
        );
        if (!signal.aborted && contentType === file.media_type)
          return branchStore.trackObjectUrl(URL.createObjectURL(blob));
      } catch {
        // 保留替代文本和原有的文件预览、下载入口。
      }
    };
    const stop = watch(
      [contentEl, renderedSegments],
      ([root]) => {
        if (!root) return;
        for (const image of root.querySelectorAll<HTMLImageElement>('img[data-ct-output]')) {
          const file = files.find((item) => item.name === image.dataset.ctOutput);
          if (
            file?.availability !== 'available' ||
            resolveEffectivePreviewKind(file.preview_kind, file.media_type) !== 'image'
          ) continue;
          const url = urls.get(file.attachment_id) ?? load(file);
          urls.set(file.attachment_id, url);
          void url.then((src) => {
            if (src && !controller.signal.aborted && root.contains(image)) image.src = src;
          });
        }
      },
      { immediate: true, flush: 'post' },
    );
    cleanup(() => {
      stop();
      controller.abort();
      // 同一段 HTML 在切换版本时可能复用原有 DOM。
      contentEl.value?.querySelectorAll('img[data-ct-output]').forEach((img) => img.removeAttribute('src'));
      for (const url of urls.values()) void url.then(branchStore.revokeObjectUrl);
    });
  },
  { immediate: true, flush: 'post' },
);

function previewOutput(attachment: Attachment, event: MouseEvent) {
  if (!props.version || attachment.availability !== 'available') return;
  branchStore.openAttachmentPreview({
    branchId: props.branchId,
    attachment,
    contextQuery: { version_id: props.version.id },
    sourceLabel: 'AI 生成',
    canFocusInTarget: !props.isHistoricalMode,
    targetComposerBranchId: props.branchId,
    isHistorical: props.isHistoricalMode,
    anchorRect: (event.currentTarget as HTMLElement).getBoundingClientRect(),
  });
}

function handleContentClick(event: MouseEvent) {
  const target = event.target as HTMLElement | null;
  if (!target) return;

  const output = target.closest('a[href^="#ct-output/"]');
  if (output) {
    event.preventDefault();
    if (isStreamingRun.value || window.getSelection()?.isCollapsed === false) return;
    let filename = '';
    try {
      filename = decodeURIComponent(output.getAttribute('href')!.slice('#ct-output/'.length));
    } catch {
      return;
    }
    const file = props.version?.answer_files?.find((item) => item.name === filename);
    if (!file) {
      pushToast('此回答没有交付该文件，请让 AI 将文件复制到本轮交付目录。', { variant: 'warning' });
      return;
    }
    const buttons = answerBubbleRef.value?.querySelectorAll<HTMLButtonElement>('[data-download-id]');
    Array.from(buttons ?? []).find((button) => button.dataset.downloadId === file.attachment_id)?.click();
    return;
  }

  const toggle = target.closest('.curio-source-toggle');
  if (toggle) {
    const source = toggle.previousElementSibling;
    if (source instanceof HTMLElement) setSourceVisible(source, source.hidden);
    return;
  }

  // Dragging over a link must not navigate away from the new selection.
  if (window.getSelection()?.isCollapsed === false) {
    event.preventDefault();
    return;
  }
  const visual = target.closest('.curio-visual');
  if (visual && !visual.hasAttribute('data-anchor-ids') && canBranchFromAnswer.value) {
    const range = document.createRange();
    range.selectNodeContents(visual);
    const selection = window.getSelection();
    selection?.removeAllRanges();
    selection?.addRange(range);
    handleSelectionCheck();
    return;
  }

  // 1. 优先拦截回答内合法 Markdown 附件引用 #ct-file/{attachment_id}
  const citationLink = target.closest('a[data-ct-file-href]') as HTMLAnchorElement | null;
  if (citationLink) {
    event.preventDefault();
    if (isStreamingRun.value) return;
    const rawHref = citationLink.getAttribute('data-ct-file-href') ?? '';
    const r = citationLink.getBoundingClientRect();
    void handleCitationClick(rawHref, {
      top: r.top,
      left: r.left,
      width: r.width,
      height: r.height,
    });
    return;
  }

  // 非法或被拦截的 #ct-file 引用禁用默认跳转
  const invalidCitation = target.closest('a[data-invalid-citation="true"]');
  if (invalidCitation) {
    event.preventDefault();
    return;
  }

  const anchorEl = target.closest('[data-anchor-ids]') as HTMLElement | null;
  if (!anchorEl) return;

  const rawIds = anchorEl.getAttribute('data-anchor-ids') ?? '';
  const idList = rawIds.split(',').filter(Boolean);
  const allAnchors = props.version?.anchors ?? [];
  const matched = allAnchors.filter((a) => idList.includes(a.id));

  if (matched.length === 1) {
    emit('jump-child', matched[0].child_branch_id);
    return;
  }
  if (matched.length > 1) {
    const rect = anchorEl.getBoundingClientRect();
    emit('open-anchor-popover', {
      anchors: matched,
      rect: {
        top: rect.top,
        left: rect.left,
        width: rect.width,
        height: rect.height,
      },
    });
  }
}

const canSelect = computed(() => canBranchFromAnswer.value || (
  isStreamingRun.value && !props.isHistoricalMode && effectiveStatus.value === 'running'
));
function handleSelectionCheck() {
  const version = props.version?.id ?? shownRun.value?.answer_version_id;
  if (!canSelect.value || !contentEl.value || !version) return;
  const sel = window.getSelection();
  if (!sel || sel.rangeCount !== 1 || sel.isCollapsed) return;

  const range = sel.getRangeAt(0);
  // 忽略不在当前回答容器内的选区，或完全落在引导气泡内的普通复制选区
  if (
    !contentEl.value.contains(range.startContainer) &&
    !contentEl.value.contains(range.endContainer)
  ) {
    return;
  }
  const elementOf = (node: Node) => (node.nodeType === 1 ? (node as Element) : node.parentElement);
  if (
    elementOf(range.startContainer)?.closest('[data-guidance-slot]') &&
    elementOf(range.endContainer)?.closest('[data-guidance-slot]')
  ) {
    return;
  }

  const extracted = extractAnchorFromRange(range, contentEl.value, version);
  if (!extracted.valid) {
    branchStore.clearActiveSelection();
    return;
  }

  const rect = range.getBoundingClientRect();
  emit('branch-source', {
    anchor: extracted.anchor,
    sideOnly: !canBranchFromAnswer.value,
    rect: {
      top: rect.top,
      left: rect.left,
      width: rect.width,
      height: rect.height,
    },
  });
}
</script>

<template>
  <article
    :data-message-id="questionMessageId || undefined"
    :data-question-version="questionVersionId || undefined"
    :data-version-id="version?.id"
    :data-pending="delivery"
    :aria-busy="delivery === 'sending' || isStreamingRun"
  >
    <!-- 用户提问气泡（紧凑偏右）+ 本轮新增附件卡片 -->
    <div
      ref="questionBubbleRef"
      class="ml-auto flex max-w-[85%] flex-col items-end sm:max-w-3/4"
      :class="editingRun ? 'w-full' : 'w-max'"
    >
      <QuestionEditor
        v-if="editingRun"
        :question="questionText"
        :spans="pathSpans"
        :files="effectiveQuestionFiles"
        :busy="!!branchStore.commands[branchId]"
        @cancel="editingRun = null"
        @send="emit('retry', editingRun, $event)"
        @preview="handlePreviewQuestionAttachment"
      />
      <SessionNote
        v-if="!editingRun && questionNote && !showsQuestionText"
        :message="questionNote"
        :class="{ 'mb-2': questionNote.direction === 'shared' }"
      />
      <div
        v-if="!editingRun && showsQuestionText"
        data-testid="question-bubble"
        :data-question-flashing="String(questionFlashing)"
        class="max-w-full rounded-[22px] bg-[var(--bg-user-bubble)] text-[var(--text-primary)] transition-shadow duration-150 motion-reduce:transition-none"
        :class="{
          'px-4 py-2.5': !questionNote,
          'ring-2 ring-[var(--control-outline)]/60': questionFlashing,
        }"
        style="font-size: var(--reading-font-size); line-height: var(--reading-line-height)"
      >
        <SessionNote
          v-if="questionNote"
          :message="questionNote"
          class="w-full rounded-[inherit] px-4 py-2.5 select-text"
        >
          <span class="mt-1 block whitespace-pre-wrap break-words"><PathText :text="questionText" :spans="pathSpans" /></span>
        </SessionNote>
        <div v-else class="whitespace-pre-wrap break-words"><PathText :text="questionText" :spans="pathSpans" /></div>
      </div>

      <MessageAttachmentStrip
        v-if="!editingRun && effectiveQuestionFiles && effectiveQuestionFiles.attachments.length > 0"
        :attachments="effectiveQuestionFiles.attachments"
        :compact="compact"
        @preview="handlePreviewQuestionAttachment"
      />
    </div>

    <SessionNote v-for="(msg, i) in version?.sent_messages" :key="i" :message="msg" />
    <FollowupBubble
      v-for="note in leadingGuidance"
      :key="note.item_id"
      :flashing="flashingGuidance === note.item_id"
      class="mt-2"
      :item="note"
      :branch-id="branchId"
      :run-id="shownRun?.run_id ?? version?.run_id"
      :compact="compact"
      :historical="isHistoricalMode"
    />

    <!-- 回答与正文栏齐边，保留整块定位和键盘操作区域 -->
    <div
      v-if="version || activeRun"
      ref="answerBubbleRef"
      data-answer-card
      data-testid="answer-bubble"
      :tabindex="canBranchFromAnswer ? 0 : undefined"
      :aria-haspopup="canBranchFromAnswer ? 'menu' : undefined"
      :aria-keyshortcuts="canBranchFromAnswer ? 'Shift+F10' : undefined"
      class="relative clear-both scroll-mt-3 rounded-[var(--radius-lg)] transition-shadow duration-150 focus-visible:outline-[var(--control-outline)]"
      :class="{
        'mt-6': !compactProgress,
        'ring-2 ring-[var(--control-outline)]/60 ring-offset-4 ring-offset-transparent': answerFlashing,
      }"
      @contextmenu="openAnswerMenu"
      @keydown.shift.f10.self="openAnswerMenu"
    >
      <AnswerBranchMenu
        v-if="answerMenu"
        :rect="answerMenu.rect"
        @close="closeAnswerMenu"
        @create="createFromAnswerMenu"
      />
      <!-- 纯对话运行中 / 无步骤异常终态：统一状态行 -->
      <div
        v-if="topStatusHeader"
        :class="compactProgress ? 'py-0.5' : 'mb-2'"
        data-non-selectable="true"
        data-guidance-slot
      >
        <ExecutionStatusRow
          :compact="compactProgress"
          :icon="topStatusHeader.icon"
          :label="topStatusHeader.label"
          :tone="topStatusHeader.tone"
          :motion="topStatusHeader.motion"
          :live="topStatusHeader.live"
          :meta="topStatusHeader.meta"
        >
          <template v-if="retryActions" #trailing>
            <RetryActions v-bind="retryActions" />
          </template>
        </ExecutionStatusRow>
      </div>

      <!-- 锚点定位失效降级提示（绝不猜测高亮，展示原始引用片段） -->
      <Alert v-if="degradedJumpAnchor" variant="warning" class="mb-3">
        <AlertTriangle
          :size="16"
          :stroke-width="1.75"
          class="mt-0.5 shrink-0 text-[var(--status-warning)]"
        />
        <div class="min-w-0 flex-1 space-y-1 text-xs">
          <div class="flex items-center justify-between gap-2">
            <span class="font-semibold text-[var(--status-warning)]">无法精确定位原文</span>
            <button
              type="button"
              class="text-[11px] text-[var(--text-secondary)] underline hover:text-[var(--text-primary)]"
              @click="degradedJumpAnchor = null"
            >
              收起提示
            </button>
          </div>
          <p class="text-[var(--text-secondary)]">
            分支「{{
              degradedJumpAnchor.child_branch_title
            }}」引用的片段在这个版本中无法精确定位，原始引文如下：
          </p>
          <blockquote
            class="rounded-[var(--radius-sm)] border-l-2 border-[var(--status-warning)] bg-[var(--bg-surface)] px-2.5 py-1.5 text-[var(--text-secondary)]"
          >
            “{{ degradedJumpAnchor.exact_text }}”
          </blockquote>
        </div>
      </Alert>

      <button v-if="timeline?.before" type="button" class="mb-2 curio-reading-size text-[var(--text-primary)]" @click="timelines.sync(executionId,false,true)">展开更早的执行步骤</button>
      <!-- 正文渲染区域 -->
      <div
        v-if="inlineSlots.length === 0"
        ref="contentEl"
        class="curio-prose"
        :class="canSelect ? 'select-text' : ''"
        @click="handleContentClick"
        @mouseup.left="handleSelectionCheck"
        @touchend="handleSelectionCheck"
        @keyup="handleSelectionCheck"
        v-html="renderedHtml"
      />
      <div
        v-else
        ref="contentEl"
        :class="canSelect ? 'select-text' : ''"
        @click="handleContentClick"
        @mouseup.left="handleSelectionCheck"
        @touchend="handleSelectionCheck"
        @keyup="handleSelectionCheck"
      >
        <template v-for="(slot, idx) in inlineSlots" :key="slot.id">
          <div
            v-if="(renderedSegments[idx] ?? (idx === 0 ? renderedHtml : '')).trim()"
            class="curio-prose"
            v-html="renderedSegments[idx] ?? (idx === 0 ? renderedHtml : '')"
          />
          <div data-non-selectable="true" data-guidance-slot :class="slot.note?'my-4':'my-1.5'">
            <TimelineBlock
              v-if="slot.block"
              :run="executionId"
              :items="slot.block.items"
              :ended="timelineEnded"
              :header="blockHeader(slot.block)"
            >
              <template v-if="retryActions && blockShowsRetry(slot.block)" #trailing>
                <RetryActions v-bind="retryActions" />
              </template>
            </TimelineBlock>
            <FollowupBubble
v-if="slot.note"
              :flashing="flashingGuidance === slot.note.item_id"
              :item="slot.note"
              :branch-id="branchId"
              :run-id="shownRun?.run_id ?? version?.run_id"
              :compact="compact"
              :historical="isHistoricalMode"
            />
          </div>
        </template>
        <div
          v-if="(renderedSegments[inlineSlots.length] ?? '').trim()"
          class="curio-prose"
          v-html="renderedSegments[inlineSlots.length]"
        />
      </div>

      <!-- 多段末尾活跃轻行 / 整轮汇总 / 无工具后台提示 / 旧摘要 -->
      <div
        v-if="bottomStatusHeader"
        class="mt-2"
        data-non-selectable="true"
        data-guidance-slot
        data-bottom-status-row
      >
        <ExecutionStatusRow
          :icon="bottomStatusHeader.icon"
          :label="bottomStatusHeader.label"
          :tone="bottomStatusHeader.tone"
          :motion="bottomStatusHeader.motion"
          :live="bottomStatusHeader.live"
          :meta="bottomStatusHeader.meta"
        >
          <template v-if="retryActions" #trailing>
            <RetryActions v-bind="retryActions" />
          </template>
        </ExecutionStatusRow>
      </div>

      <template v-if="version && !isStreamingRun && effectiveStatus === 'completed'">
        <div v-if="version.answer_files?.length" class="mt-3 grid max-w-md gap-2">
          <div
v-for="file in version.answer_files" :key="file.attachment_id"
            class="flex items-center gap-3 rounded-[var(--radius-md)] border border-[var(--border-default)] bg-[var(--bg-surface)] px-3 py-2">
            <AttachmentTypeIcon :extension="file.extension" :size="20" />
            <button
type="button" class="min-w-0 flex-1 cursor-pointer text-left disabled:cursor-default"
              :disabled="file.availability === 'missing'" @click="previewOutput(file, $event)">
              <span class="block truncate text-sm font-medium" :title="file.name">{{ file.name }}</span>
              <span class="block text-xs text-[var(--text-muted)]">{{ formatFileSize(file.size_bytes) }}
                <template v-if="file.availability === 'missing'"> · 文件已丢失</template>
                <template v-else-if="file.preview_kind !== 'none'"> · 预览</template>
              </span>
            </button>
            <AnswerDownload :branch-id="branchId" :file="file" :query="{version_id:version.id}" />
          </div>
        </div>
        <p
v-for="(warning, index) in version.file_warnings" :key="index"
          class="mt-1 curio-reading-size text-[var(--status-danger)]">{{ warning }}</p>
      </template>

      <!-- 失败/中断原因详情 -->
      <Alert v-if="effectiveError && isRemnant" variant="danger" class="mt-3 curio-reading-size">
        <AlertTriangle
          :size="15"
          :stroke-width="1.75"
          class="mt-0.5 shrink-0 text-[var(--status-danger)]"
        />
        <div class="min-w-0 flex-1">
          <p class="font-medium">{{ formatErrorDisplay(effectiveError) }}</p>
        </div>
      </Alert>
    </div>

    <ChangedFiles v-if="savedChangedFiles?.length" :files="savedChangedFiles" />

    <!-- 图标靠左，下一问按自身宽度靠右，放不下时整块下移。末轮图标保留在滚动内容内。 -->
    <AnswerActions
      v-if="version || activeRun"
      :key="version?.id ?? activeRun?.answer_version_id"
      :class="{ 'float-left mr-3 mb-2': !isLastTurn }"
      :branch-id="branchId"
      :question-id="questionMessageId"
      :raw-text="effectiveRawText"
      :version="version"
      :all-versions="allVersions"
      :can-branch="canBranchFromAnswer"
      :can-regenerate="
        !isHistoricalMode && effectiveStatus === 'completed' && canRegenerate && !isBranchBusy
      "
      @create-branch="createFromAnswer(($event.currentTarget as HTMLElement).getBoundingClientRect())"
      @regenerate="emit('regenerate', $event)"
      @switch-version="emit('switch-version', $event)"
    />
  </article>
</template>
