<script setup lang="ts">
import { locateAnchor } from '@/engine/anchorLocator';
import { buildSelectableTextModel } from '@/engine/textModel';
import { historicalModel } from '@/lib/opencode';
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import {
  AlertTriangle,
  Check,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Copy,
  Info,
  RefreshCw,
  RotateCcw,
} from 'lucide-vue-next';
import MessageAttachmentStrip from '@/components/attachments/MessageAttachmentStrip.vue';
import Alert from '@/components/ui/Alert.vue';
import Badge from '@/components/ui/Badge.vue';
import Button from '@/components/ui/Button.vue';
import DropdownMenu from '@/components/ui/DropdownMenu.vue';
import {
  ThrottledRenderController,
  applyHighlightsToDom,
  setSourceVisible,
  extractAnchorFromRange,
  isPointInSelection,
  parseAttachmentCitationHref,
  resolveEffectivePreviewKind,
} from '@/engine';
import { searchHint } from '@/lib/attachmentHelpers';
import { formatErrorDisplay } from '@/lib/errorMessages';
import type { ViewportRect } from '@/lib/floatingPosition';
import { pushToast } from '@/lib/toast';
import { copyToClipboard, formatDateTime } from '@/lib/utils';
import { useBranchStore, useRunStore, useSettingsStore } from '@/stores';
import type {
  AnchorInput,
  AnchorRecord,
  Attachment,
  MessageVersionDetail,
  QuestionFiles,
  ResponseVerbosity,
  RunSnapshot,
  SelectionAnchorRecord,
} from '@/types/api';
import AnswerBranchMenu from './AnswerBranchMenu.vue';
import ModelEffortPicker from './ModelEffortPicker.vue';
import VerbosityPicker from './VerbosityPicker.vue';

const props = withDefaults(
  defineProps<{
    branchId: string;
    questionMessageId: string;
    questionVersionId?: string | null;
    questionText: string;
    questionCreatedAt: string;
    questionFiles?: QuestionFiles | null;
    version: MessageVersionDetail | null;
    allVersions?: MessageVersionDetail[];
    canRegenerate?: boolean;
    regenerateDisabledReason?: string | null;
    isLastTurn?: boolean;
    isHistoricalMode?: boolean;
    activeRun?: RunSnapshot | null;
    paneRole?: 'primary' | 'parent';
    compact?: boolean;
  }>(),
  {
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
  retry: [runId: string];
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
const copied = ref(false);
const showDetails = ref(false);
const degradedJumpAnchor = ref<SelectionAnchorRecord | null>(null);
const activeFlashAnchorId = ref<string | null>(null);
const questionFlashing = ref(false);
let flashClearTimer: ReturnType<typeof setTimeout> | null = null;
let questionFlashTimer: ReturnType<typeof setTimeout> | null = null;

const effectiveQuestionFiles = computed<QuestionFiles | null>(() => {
  if (props.activeRun?.question_files) return props.activeRun.question_files;
  return props.questionFiles ?? null;
});

const effectiveQuestionVersionId = computed<string | null>(
  () =>
    effectiveQuestionFiles.value?.question_version_id ??
    props.questionVersionId ??
    props.version?.id ??
    null,
);

// 仅本次重新生成使用的临时模型/档位/回答详略度（不修改全局设置，对齐 PRD §5.8 AC-24）
const regenModel = ref<string | null>(null);
const regenEffort = ref<string | null>(null);
const regenVerbosity = ref<ResponseVerbosity>('balanced');

const isStreamingRun = computed(() => {
  if (!props.activeRun) return false;
  if (props.version && props.activeRun.answer_version_id !== props.version.id) return false;
  return (
    props.activeRun.visible_status === 'queued' ||
    props.activeRun.visible_status === 'running' ||
    props.activeRun.visible_status === 'cancelling'
  );
});

const effectiveRawText = computed(() => {
  if (props.activeRun && (!props.version || props.activeRun.answer_version_id === props.version.id)) {
    return props.activeRun.text || props.version?.raw_text || '';
  }
  // 终态事件早于分支详情时，避免退回发送时的短正文，导致浏览器收缩滚动范围。
  const version = props.version;
  if (version?.run_id && ['queued', 'running', 'cancelling'].includes(version.status)) {
    const snapshot = runStore.runsById[version.run_id];
    if (snapshot?.answer_version_id === version.id) return snapshot.text || version.raw_text;
  }
  return props.version?.raw_text ?? '';
});

const effectiveStatus = computed(() => {
  if (props.activeRun && (!props.version || props.activeRun.answer_version_id === props.version.id)) {
    return props.activeRun.visible_status;
  }
  return props.version?.status ?? 'completed';
});

const runningLabel = computed(() => {
  const activity = props.activeRun?.tool_activity;
  if (activity === 'search') return '正在联网搜索…';
  if (activity === 'attachment') return '正在读取资料…';
  return '生成中…';
});

const effectiveError = computed(() => {
  if (props.activeRun && (!props.version || props.activeRun.answer_version_id === props.version.id)) {
    return props.activeRun.error ?? props.version?.error ?? null;
  }
  return props.version?.error ?? null;
});

const isRemnant = computed(
  () =>
    effectiveStatus.value === 'failed' ||
    effectiveStatus.value === 'cancelled' ||
    effectiveStatus.value === 'interrupted',
);

const isBranchBusy = computed(() => runStore.getActiveRunForBranch(props.branchId) !== null);

const retryRunId = computed(() => {
  if (!isRemnant.value || props.isHistoricalMode || !props.isLastTurn || isBranchBusy.value) {
    return null;
  }
  return props.activeRun?.run_id ?? props.version?.run_id;
});

const canBranchFromAnswer = computed(() => {
  if (props.isHistoricalMode) return false;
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
    target.closest('a, button, input, textarea, select, [contenteditable], [role="button"]:not([data-anchor-ids])')
  ) return;
  let left: number, top: number;
  if (event instanceof KeyboardEvent) {
    const rect = bubble.getBoundingClientRect();
    const pane = bubble.closest('[data-message-scroll]')?.getBoundingClientRect();
    left = Math.max(rect.left, pane?.left ?? 0) + 16;
    top = Math.min(rect.bottom, Math.max(rect.top, pane?.top ?? 0) + 12, pane?.bottom ?? innerHeight);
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

function createFromAnswer() {
  const menu = answerMenu.value;
  closeAnswerMenu();
  if (
    !menu ||
    !canBranchFromAnswer.value ||
    menu.branchId !== props.branchId ||
    menu.versionId !== props.version?.id
  ) return;
  emit('branch-source', {
    anchor: { kind: 'answer', message_version_id: menu.versionId },
    rect: menu.rect,
  });
}

// UI 规范 §4.3 操作栏显示规则：最后一条、存在多版本、残文态常驻显示；其余悬停或焦点渐显
const actionBarAlwaysVisible = computed(
  () => props.isLastTurn || props.allVersions.length > 1 || isRemnant.value,
);

const currentVersionPos = computed(() => {
  if (!props.version || props.allVersions.length === 0) return -1;
  return props.allVersions.findIndex((v) => v.id === props.version?.id);
});

const regenHarnessId = computed(() => branchStore.combo(props.branchId).harnessId);
const regenCap = computed(() =>
  settingsStore.modelsFor(regenHarnessId.value).find((m) => m.id === regenModel.value),
);
const regenSearchHint = computed(() =>
  searchHint(
    settingsStore.harness(regenHarnessId.value),
    regenCap.value,
    settingsStore.globalSettings.search_enabled,
  ),
);
const regenEffortMismatch = computed(() => {
  const cap = regenCap.value;
  if (!cap) return true;
  if (!cap.supports_effort) return false;
  if (!regenEffort.value) return true;
  return !cap.efforts.some((e) => e.value === regenEffort.value);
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

function syncHighlightsAndSeq() {
  void nextTick(() => {
    const el = contentEl.value;
    if (!el) return;

    // 汇报真实渲染序号 displayed_seq，用于取消与完成竞争判定
    if (
      props.activeRun &&
      (!props.version || props.activeRun.answer_version_id === props.version.id)
    ) {
      runStore.markDisplayedSeq(props.activeRun.run_id, props.activeRun.seq);
    }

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
      answerBubbleRef.value?.scrollIntoView?.({ behavior: 'smooth', block: 'start' });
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
        answerBubbleRef.value?.scrollIntoView?.({ behavior: 'smooth', block: 'start' });
        return;
      }
      const source = entry.node.parentElement?.closest<HTMLElement>('.curio-source');
      if (source) setSourceVisible(source, true);
      entry.node.parentElement?.scrollIntoView?.({ behavior: 'smooth', block: 'center' });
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
      if (typeof report.flashElement.scrollIntoView === 'function') {
        report.flashElement.scrollIntoView({ behavior: 'smooth', block: 'center' });
      }
    } else {
      activeFlashAnchorId.value = null;
      degradedJumpAnchor.value = jump.anchor;
      branchStore.setDegradedAnchorNotice(props.branchId, props.version.id, jump.anchor);
    }
  });
}

function triggerRender() {
  if (!renderController) return;
  renderController.schedule(effectiveRawText.value, {
    theme: settingsStore.resolvedTheme,
    markdownTheme: settingsStore.localPrefs.markdownTheme,
    streaming: isStreamingRun.value,
  });
}

onMounted(() => {
  renderController = new ThrottledRenderController(
    {
      onRendered: (res) => {
        renderedHtml.value = res.html;
        syncHighlightsAndSeq();
      },
    },
    60,
  );
  triggerRender();
});

onBeforeUnmount(() => {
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
  () => branchStore.questionHighlightTarget,
  (target) => {
    if (
      !target ||
      target.branchId !== props.branchId ||
      target.messageId !== props.questionMessageId
    ) {
      return;
    }
    void nextTick(() => {
      branchStore.clearQuestionHighlight();
      if (typeof questionBubbleRef.value?.scrollIntoView === 'function') {
        questionBubbleRef.value.scrollIntoView({ behavior: 'smooth', block: 'center' });
      }
      questionFlashing.value = true;
      if (questionFlashTimer) clearTimeout(questionFlashTimer);
      questionFlashTimer = setTimeout(() => {
        questionFlashing.value = false;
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
    () => settingsStore.resolvedTheme,
    () => settingsStore.localPrefs.markdownTheme,
  ],
  () => {
    triggerRender();
  },
);

// 快照刷新会替换数组引用。仅当锚点内容改变时重绘，保留正在播放的闪烁动画。
watch(
  () => JSON.stringify(props.version?.anchors),
  () => {
    degradedJumpAnchor.value = null;
    syncHighlightsAndSeq();
  },
);

watch(pendingJump, (target) => {
  if (target) syncHighlightsAndSeq();
});

async function handleCopy() {
  const ok = await copyToClipboard(effectiveRawText.value);
  if (ok) {
    copied.value = true;
    pushToast('已复制回答内容', { variant: 'success', durationMs: 1800 });
    setTimeout(() => {
      copied.value = false;
    }, 1800);
  }
}

function initRegenPickerDefaults() {
  regenModel.value = branchStore.combo(props.branchId).model;
  regenEffort.value = branchStore.combo(props.branchId).effort;
  regenVerbosity.value = settingsStore.globalSettings.response_verbosity;
}

function handleRegenModelChange(modelId: string) {
  regenModel.value = modelId;
  const cap = regenCap.value;
  if (cap && !cap.supports_effort) {
    regenEffort.value = null;
  } else if (cap && regenEffort.value && !cap.efforts.some((e) => e.value === regenEffort.value)) {
    regenEffort.value = null;
  }
}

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
    sourceLabel: props.isHistoricalMode ? '历史版本原问题附件' : '本轮提问附带资料',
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

  // 严格按该问题所属版本校验授权清单，禁止绕过或凭文件 ID 越权打开
  const auth =
    branchStore.getCachedMaterials(props.branchId, { version_id: versionId }) ??
    (await branchStore.loadBranchAttachments(props.branchId, { version_id: versionId }));
  if (!auth) return;

  const matched = auth.items.find(
    (item) => item.attachment_id.toLowerCase() === parsed.attachmentId,
  );
  if (!matched) {
    // 越权引用不产生打开操作，不泄露未授权文件是否存在
    return;
  }

  if (matched.availability === 'missing') {
    pushToast(`「${matched.name}」原件已缺失，无法打开查看。`, { variant: 'warning' });
    return;
  }

  const effectiveKind = resolveEffectivePreviewKind(matched.preview_kind, matched.media_type);
  if (effectiveKind === 'none') {
    branchStore.openAttachmentPreview({
      branchId: props.branchId,
      attachment: matched,
      contextQuery: { version_id: versionId },
      sourceLabel: '回答引用资料',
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
    contextQuery: { version_id: versionId },
    citation: parsed,
    canFocusInTarget: !props.isHistoricalMode,
    targetComposerBranchId: props.branchId,
    isHistorical: props.isHistoricalMode,
  });
}

function handleContentClick(event: MouseEvent) {
  const target = event.target as HTMLElement | null;
  if (!target) return;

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

function handleSelectionCheck() {
  if (!canBranchFromAnswer.value || !contentEl.value || !props.version) return;
  const sel = window.getSelection();
  if (!sel || sel.rangeCount === 0 || sel.isCollapsed) return;

  const range = sel.getRangeAt(0);
  // 忽略不在当前回答容器内的选区
  if (
    !contentEl.value.contains(range.startContainer) &&
    !contentEl.value.contains(range.endContainer)
  ) {
    return;
  }

  const extracted = extractAnchorFromRange(range, contentEl.value, props.version.id);
  if (!extracted.valid) {
    branchStore.clearActiveSelection();
    if (extracted.reason === 'non_selectable' || extracted.reason === 'cross_message') {
      pushToast(extracted.message, { variant: 'warning', durationMs: 2600 });
    }
    return;
  }

  const rect = range.getBoundingClientRect();
  emit('branch-source', {
    anchor: extracted.anchor,
    rect: {
      top: rect.top,
      left: rect.left,
      width: rect.width,
      height: rect.height,
    },
  });
}

function resolveModelLabel(modelId: string | null): string {
  if (!modelId) return '未知 / Harness 默认';
  return (
    (settingsStore.harness(props.version?.harness_id)?.models ?? []).find((m) => m.id === modelId)
      ?.label ?? historicalModel(modelId)
  );
}

function resolveEffortLabel(modelId: string | null, effort: string | null): string {
  const cap = (settingsStore.harness(props.version?.harness_id)?.models ?? []).find(
    (m) => m.id === modelId,
  );
  if (cap && !cap.supports_effort) return '模型默认（不可调）';
  if (!effort) return '未知 / 模型默认';
  return cap?.efforts.find((e) => e.value === effort)?.label ?? effort;
}
</script>

<template>
  <article class="space-y-3" :data-message-id="questionMessageId" :data-version-id="version?.id">
    <!-- 用户提问气泡（暖纸对称气泡，紧凑偏右）+ 本轮新增附件卡片 -->
    <div ref="questionBubbleRef" class="flex flex-col items-end">
      <div
        data-testid="question-bubble"
        :data-question-flashing="String(questionFlashing)"
        class="max-w-[85%] rounded-[var(--radius-lg)] border bg-[var(--bg-user-bubble)] px-4 py-2.5 text-[var(--text-primary)] shadow-[var(--shadow-bubble)] transition-[box-shadow,border-color] duration-200 motion-reduce:transition-none"
        :class="
          questionFlashing
            ? 'border-[var(--accent-primary)] ring-2 ring-[var(--accent-primary)]/45'
            : 'border-[var(--accent-primary)]/35 ring-1 ring-[var(--accent-primary)]/10'
        "
        style="font-size: var(--reading-font-size); line-height: var(--reading-line-height)"
      >
        <div class="whitespace-pre-wrap break-words">{{ questionText }}</div>
      </div>

      <MessageAttachmentStrip
        v-if="effectiveQuestionFiles && effectiveQuestionFiles.attachments.length > 0"
        :attachments="effectiveQuestionFiles.attachments"
        :compact="compact"
        @preview="handlePreviewQuestionAttachment"
      />
    </div>

    <!-- AI 回答气泡（宽卡片铺满阅读区宽度） -->
    <div
      v-if="version || activeRun"
      ref="answerBubbleRef"
      data-testid="answer-bubble"
      :tabindex="canBranchFromAnswer ? 0 : undefined"
      :aria-haspopup="canBranchFromAnswer ? 'menu' : undefined"
      :aria-keyshortcuts="canBranchFromAnswer ? 'Shift+F10' : undefined"
      class="group relative scroll-mt-3 rounded-[var(--radius-lg)] border bg-[var(--bg-surface)] px-5 py-4 shadow-[var(--shadow-bubble)] transition-colors duration-150 focus-visible:outline-[var(--accent-primary)]"
      :class="answerFlashing ? 'border-[var(--accent-primary)] ring-2 ring-[var(--accent-primary)]/35' : 'border-[var(--border-default)]'"
      @contextmenu="openAnswerMenu"
      @keydown.shift.f10.self="openAnswerMenu"
    >
      <AnswerBranchMenu
        v-if="answerMenu"
        :rect="answerMenu.rect"
        @close="closeAnswerMenu"
        @create="createFromAnswer"
      />
      <!-- 残文/运行状态徽标 -->
      <div
        v-if="isStreamingRun || isRemnant"
        class="mb-2.5 flex flex-wrap items-center justify-between gap-2"
      >
        <div class="flex items-center gap-2">
          <Badge v-if="effectiveStatus === 'queued'" variant="accent">
            <span class="h-1.5 w-1.5 rounded-full bg-[var(--accent-primary)] curio-status-pulse" />
            排队中
          </Badge>
          <Badge v-else-if="effectiveStatus === 'running'" variant="accent">
            <span class="h-1.5 w-1.5 rounded-full bg-[var(--accent-primary)] curio-status-pulse" />
            <span role="status">{{ runningLabel }}</span>
          </Badge>
          <Badge v-else-if="effectiveStatus === 'cancelling'" variant="warning">
            取消中…
          </Badge>
          <Badge v-else-if="effectiveStatus === 'failed'" variant="danger">生成失败</Badge>
          <Badge v-else-if="effectiveStatus === 'cancelled'" variant="warning">已取消</Badge>
          <Badge v-else-if="effectiveStatus === 'interrupted'" variant="danger">已中断</Badge>
        </div>

        <Button
          v-if="retryRunId"
          variant="outline"
          size="xs"
          :disabled="branchStore.retryingByBranch[branchId]"
          @click="emit('retry', retryRunId)"
        >
          <RotateCcw :size="13" :stroke-width="1.75" />
          {{ effectiveStatus === 'failed' ? '原样重试' : '重新发送' }}
        </Button>
      </div>

      <!-- 锚点定位失效降级提示（绝不猜测高亮，展示原始引用片段） -->
      <Alert v-if="degradedJumpAnchor" variant="warning" class="mb-3">
        <AlertTriangle :size="16" :stroke-width="1.75" class="mt-0.5 shrink-0 text-[var(--status-warning)]" />
        <div class="min-w-0 flex-1 space-y-1 text-xs">
          <div class="flex items-center justify-between gap-2">
            <span class="font-semibold text-[var(--status-warning)]">原文定位失效</span>
            <button
              type="button"
              class="text-[11px] text-[var(--text-secondary)] underline hover:text-[var(--text-primary)]"
              @click="degradedJumpAnchor = null"
            >
              收起提示
            </button>
          </div>
          <p class="text-[var(--text-secondary)]">
            子分支「{{ degradedJumpAnchor.child_branch_title }}」所引用的片段无法在本版本正文中唯一精确定位，系统已保留原始引文且未猜测高亮位置：
          </p>
          <blockquote
            class="rounded-[var(--radius-sm)] border-l-2 border-[var(--status-warning)] bg-[var(--bg-surface)] px-2.5 py-1.5 text-[var(--text-secondary)]"
          >
            “{{ degradedJumpAnchor.exact_text }}”
          </blockquote>
        </div>
      </Alert>

      <!-- 正文渲染区域 -->
      <div
        ref="contentEl"
        class="curio-prose"
        :class="canBranchFromAnswer ? 'select-text' : ''"
        @click="handleContentClick"
        @mouseup.left="handleSelectionCheck"
        @keyup="handleSelectionCheck"
        v-html="renderedHtml"
      />

      <!-- 失败/中断原因详情 -->
      <Alert
        v-if="effectiveError && isRemnant"
        variant="danger"
        class="mt-3 text-xs"
      >
        <AlertTriangle :size="15" :stroke-width="1.75" class="mt-0.5 shrink-0 text-[var(--status-danger)]" />
        <div class="min-w-0 flex-1">
          <p class="font-medium">{{ formatErrorDisplay(effectiveError) }}</p>
        </div>
      </Alert>

      <!-- 消息操作栏：复制、重新生成、版本切换、模型与强度详情 -->
      <div
        class="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-[var(--border-default)]/70 pt-2.5 text-xs transition-opacity duration-150"
        :class="
          actionBarAlwaysVisible
            ? 'opacity-100'
            : 'opacity-0 group-hover:opacity-100 group-focus-within:opacity-100'
        "
      >
        <div class="flex flex-wrap items-center gap-1">
          <!-- 复制 -->
          <Button variant="ghost" size="xs" @click="handleCopy">
            <Check v-if="copied" :size="13" :stroke-width="1.75" class="text-[var(--status-success)]" />
            <Copy v-else :size="13" :stroke-width="1.75" />
            {{ copied ? '已复制' : '复制' }}
          </Button>

          <!-- 重新生成（仅非历史态且允许重新生成且分支空闲时显示；不可重新生成时不展示按钮与提示） -->
          <div
            v-if="!isHistoricalMode && version && effectiveStatus === 'completed' && canRegenerate && !isBranchBusy"
            class="inline-flex items-center"
          >
            <Button
              variant="ghost"
              size="xs"
              data-testid="regenerate-button"
              @click="
                emit('regenerate', {
                  model: branchStore.combo(props.branchId).model,
                  effort: branchStore.combo(props.branchId).effort,
                  responseVerbosity: settingsStore.globalSettings.response_verbosity,
                })
              "
            >
              <RefreshCw :size="13" :stroke-width="1.75" />
              重新生成
            </Button>

            <!-- 单次重新生成改选模型与思考强度菜单（仅本次生效，不修改全局配置） -->
            <DropdownMenu align="left" side="top" class="w-80 p-3">
              <template #trigger>
                <button
                  type="button"
                  class="inline-flex h-7 w-6 items-center justify-center rounded-[var(--radius-sm)] text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]"
                  title="为本次重新生成单独选择模型与思考强度"
                  aria-label="重新生成模型选项"
                  @click="initRegenPickerDefaults"
                >
                  <ChevronDown :size="13" :stroke-width="1.75" />
                </button>
              </template>
              <template #default="{ close }">
                <div class="space-y-2.5">
                  <div>
                    <p class="text-xs font-semibold text-[var(--text-primary)]">
                      本次重新生成配置
                    </p>
                    <p class="mt-0.5 text-[11px] text-[var(--text-secondary)]">
                      仅作用于本次重新生成，不会更改全局默认组合。
                    </p>
                  </div>
                  <ModelEffortPicker
                    :harness-id="regenHarnessId"
                    :model="regenModel"
                    :effort="regenEffort"
                    compact
                    @update:model="handleRegenModelChange"
                    @update:effort="regenEffort = $event"
                  />
                  <p v-if="regenSearchHint" class="text-xs text-[var(--text-muted)]">
                    {{ regenSearchHint }}
                  </p>
                  <div class="flex items-center justify-between gap-2">
                    <span class="text-xs font-medium text-[var(--text-secondary)]">回答详略</span>
                    <VerbosityPicker v-model="regenVerbosity" compact menu-side="top" align="right" />
                  </div>
                  <div class="flex justify-end gap-1.5 pt-1">
                    <Button variant="outline" size="xs" @click="close()">取消</Button>
                    <Button
                      size="xs"
                      data-testid="confirm-custom-regenerate"
                      :disabled="regenEffortMismatch"
                      @click="
                        emit('regenerate', {
                          model: regenModel,
                          effort: regenEffort,
                          responseVerbosity: regenVerbosity,
                        });
                        close();
                      "
                    >
                      使用此组合重新生成
                    </Button>
                  </div>
                </div>
              </template>
            </DropdownMenu>
          </div>
        </div>

        <!-- 右侧：版本切换与版本详情 -->
        <div class="flex items-center gap-1.5">
          <!-- 版本切换器 -->
          <div
            v-if="allVersions.length > 1 && currentVersionPos >= 0"
            class="inline-flex items-center gap-0.5 rounded-[var(--radius-sm)] border border-[var(--border-default)] bg-[var(--bg-canvas)] px-1 py-0.5"
            aria-label="切换回答版本"
          >
            <button
              type="button"
              class="inline-flex h-5 w-5 items-center justify-center rounded text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)] disabled:opacity-35"
              :disabled="currentVersionPos <= 0"
              title="查看上一版本"
              aria-label="上一版本"
              @click="emit('switch-version', allVersions[currentVersionPos - 1].id)"
            >
              <ChevronLeft :size="13" :stroke-width="1.75" />
            </button>
            <span class="px-1 text-[11px] font-medium text-[var(--text-secondary)]">
              v{{ version?.version_index }} / {{ allVersions.length }}
            </span>
            <button
              type="button"
              class="inline-flex h-5 w-5 items-center justify-center rounded text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)] disabled:opacity-35"
              :disabled="currentVersionPos >= allVersions.length - 1"
              title="查看下一版本"
              aria-label="下一版本"
              @click="emit('switch-version', allVersions[currentVersionPos + 1].id)"
            >
              <ChevronRight :size="13" :stroke-width="1.75" />
            </button>
          </div>

          <!-- 版本模型与强度详情 -->
          <Button
            v-if="version"
            variant="ghost"
            size="xs"
            @click="showDetails = !showDetails"
          >
            <Info :size="13" :stroke-width="1.75" />
            详情
          </Button>
        </div>
      </div>

      <!-- 版本详情抽屉条（始终展示该版本冻结的真实模型与档位，不用当前偏好代填） -->
      <div
        v-if="showDetails && version"
        class="mt-2.5 flex flex-wrap items-center gap-x-4 gap-y-1 rounded-[var(--radius-md)] border border-[var(--border-default)] bg-[var(--bg-canvas)] px-3 py-2 text-[11px] text-[var(--text-secondary)]"
      >
        <span>Harness · {{ version.harness_id ?? '未知' }}</span
        ><span
          >模型：<strong class="font-medium text-[var(--text-primary)]">{{
            resolveModelLabel(version.model)
          }}</strong></span
        >
        <span
          >思考强度：<strong class="font-medium text-[var(--text-primary)]">{{
            resolveEffortLabel(version.model, version.effort)
          }}</strong></span
        >
        <span>联网搜索：{{ version.search_enabled ? '已开启' : '已关闭' }}</span>
        <span>版本：v{{ version.version_index }}</span>
        <span>生成时间：{{ formatDateTime(version.created_at) }}</span>
        <span v-if="version.anchors.length > 0">衍生子分支：{{ version.anchors.length }} 个</span>
      </div>
    </div>
  </article>
</template>
