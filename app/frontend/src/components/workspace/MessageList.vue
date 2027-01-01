<script setup lang="ts">
import ContentSkeleton from '@/components/ui/ContentSkeleton.vue';
import { runDetailsMotionKey } from '@/composables/useRunDetailsMotion';
import { useMessagePages } from '@/composables/useMessagePages';
import { turnCount, versionsOf } from '@/engine/branchSync';
import { settingsVisibleKey } from '@/composables/useSettingsNavigation';
import { computed, inject, nextTick, onBeforeUnmount, onMounted, provide, ref, watch } from 'vue';
import FirstQuestionLayout from './FirstQuestionLayout.vue';
import { ArrowDown } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import PulseDots from '@/components/ui/PulseDots.vue';
import { useBranchStore, useRunStore } from '@/stores';
import { useReadingGutter } from '@/composables/useReadingGutter';
import type { JumpHighlightTarget } from '@/stores/branch';
import type {
  AnchorInput,
  AnchorRecord,
  BranchDetail,
  ResponseVerbosity,
  VersionLookupResponse,
} from '@/types/api';
import SwitchDivider from './SwitchDivider.vue';
import MessageBubble from './MessageBubble.vue';
import QuestionQueue from './QuestionQueue.vue';
import SourceQuote from './SourceQuote.vue';

const props = withDefaults(
  defineProps<{
    branch: BranchDetail;
    historicalView: VersionLookupResponse | null;
    compact?: boolean;
    paneRole?: 'primary' | 'parent';
  }>(),
  {
    compact: false,
    paneRole: 'primary',
  },
);

const emit = defineEmits<{
  'finish-editing': [];
  'jump-child': [branchId: string];
  'open-source': [branchId:string, versionId:string];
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
      messageId: string;
      answerVersionId: string;
      model: string | null;
      effort: string | null;
      responseVerbosity: ResponseVerbosity;
    },
  ];
  retry: [runId: string];
}>();

const branchStore = useBranchStore();
const runStore = useRunStore();

const { scrollContainer, gutter } = useReadingGutter();
const conversation = ref<HTMLElement | null>(null);
const composerArea = ref<HTMLElement | null>(null);
const showBottomButton = ref(false);

const activeRun = computed(() => runStore.getActiveRunForBranch(props.branch.id));
const isHistorical = computed(() => Boolean(props.historicalView?.is_historical));
const generating = computed(() => !!activeRun.value && !isHistorical.value);
const command = computed(() => branchStore.commands[props.branch.id]);
const outgoing = computed(() => {
  const item = command.value;
  if (!item?.text || item.kind !== 'question') return;
  // Until we have IDs, an extra turn could belong to any device. Show just
  // the authoritative history while checking the command key separately.
  if (!item.receipt && turnCount(props.branch) > item.originalCount) return;
  if (props.branch.turns.some((t) => t.question_message_id === item.messageId)) return;
  return item;
});
const firstQuestion = computed(
  () => !isHistorical.value && !turnCount(props.branch) && !outgoing.value,
);
const submitting = ref(false);
const awaitingAnswer = computed(
  () =>
    !isHistorical.value &&
    (submitting.value || !!command.value || !!activeRun.value || !!props.branch.active_run),
);

let observer: ResizeObserver | undefined;

const FOLLOW_MAX_SPEED = 2600; // CSS px/s
const FOLLOW_MAX_ACCELERATION = 9000; // CSS px/s²
const FOLLOW_EASE_OUT = 0.07; // s

function followFrom(el: HTMLElement, options: { until?: number; release?: boolean } = {}) {
  return { top: el.scrollTop, scrollHeight: el.scrollHeight, velocity: 0, remainder: 0, ...options };
}

// 只有首次打开静止会话的排版等待有时间限制。
let follow: ReturnType<typeof followFrom> | null = null;
let frame: number | undefined;
let lastTop = 0;
let detailsMotion: Animation | undefined;
const smooth = window.matchMedia?.('(prefers-reduced-motion: no-preference)');

function cancelScrollFrame() {
  if (frame !== undefined) cancelAnimationFrame(frame);
  frame = undefined;
}

function stopFollowing() {
  cancelScrollFrame();
  follow = null;
}

provide(runDetailsMotionKey, (motion) => {
  detailsMotion = motion;
  const finish = () => {
    if (detailsMotion !== motion) return;
    detailsMotion = undefined;
    if (follow?.release) syncPosition();
  };
  void motion.finished.then(finish, finish);
});

// 匹配历史版本所属问题轮次的全部版本列表，方便在版本间切换回当前路径
const historicalTurnAllVersions = computed(() => {
  const hist = props.historicalView;
  if (!hist) return [];
  const turn = props.branch.turns.find((t) => versionsOf(t).some((v) => v.id === hist.version.id));
  return turn ? versionsOf(turn) : [hist.version];
});

function bottomOf(el: HTMLElement) {
  return Math.max(0, el.scrollHeight - el.clientHeight);
}

watch(
  () => props.branch.id,
  (id, _, cleanup) => {
    branchStore.setQueueFollow(id, () => {
      const el = scrollContainer.value;
      return (
        !!el &&
        !document.hidden &&
        !isHistorical.value &&
        !hasAfter.value &&
        (Boolean(follow) || bottomOf(el) - el.scrollTop <= 1)
      );
    });
    cleanup(() => branchStore.setQueueFollow(id));
  },
  { immediate: true },
);

function shouldShowBottomButton(atBottom: boolean) {
  if (hasAfter.value) return true;
  if (atBottom) return false;
  if (isHistorical.value) return true; // 只读视图没有输入框。

  // 末轮的操作图标在卡片外，只有回答本身被遮住时才需要回底。
  const last = conversation.value?.lastElementChild;
  const lastTurn = last?.hasAttribute('data-pending') ? last.previousElementSibling : last;
  const composer = composerArea.value;
  if (
    (!props.branch.turns.length && !lastTurn?.querySelector('[data-answer-card]')) ||
    !lastTurn ||
    !composer
  )
    return false;
  const answer = lastTurn.querySelector('[data-answer-card]') ?? lastTurn;
  return answer.getBoundingClientRect().bottom > composer.getBoundingClientRect().top;
}

function onSubmitting(branchId: string, pending: boolean) {
  if (branchId !== props.branch.id) return;
  submitting.value = pending;
  if (!pending || isHistorical.value) return;
  if (matchesJumpTarget(branchStore.jumpHighlightTarget, branchId)) branchStore.clearJumpHighlight();
  if (branchStore.questionHighlightTarget?.branchId === branchId)
    branchStore.clearQuestionHighlight();
  void returnToBottom();
}

// 重发和新问题共用同一套回底规则。
watch(
  () => branchStore.retryingByBranch[props.branch.id],
  (pending) => onSubmitting(props.branch.id, !!pending),
);

async function returnToBottom() {
  const id = props.branch.id;
  const el = scrollContainer.value;
  if (!el || locating.value) return;
  pages.cancel();
  const current = follow && !movedOutsideAnimation(el, follow, bottomOf(el)) ? follow : null;
  if (!current) {
    // 停止尚未结束的原生定位滚动，从此刻的位置开始。
    const top = el.scrollTop;
    el.scrollTop = top;
  }
  const requested = current ?? followFrom(el);
  requested.until = undefined;
  requested.release = !awaitingAnswer.value;
  follow = requested;
  if (hasAfter.value) {
    delete branchStore.reading[id];
    await nextTick();
    if (follow !== requested || id !== props.branch.id || el !== scrollContainer.value) return;
  }
  syncPosition();
}

function handleReturnToBottom() {
  void returnToBottom();
  emit('finish-editing');
}

// 设置或切到后台期间，换行和流式正文都可能变化。按可见段落恢复。
const settingsVisible = inject(settingsVisibleKey, null);
let restoreReading: (() => void) | undefined;
const background = ref(document.visibilityState === 'hidden');
function visibilityChanged() {
  background.value = document.visibilityState === 'hidden';
}
watch(
  () => background.value || !!settingsVisible?.value,
  (open) => {
    const el = scrollContainer.value;
    restoreReading?.();
    restoreReading = undefined;
    if (!el || !open || locating.value) return;
    if (follow) return;
    if (!awaitingAnswer.value && bottomOf(el) - el.scrollTop <= 1) {
      restoreReading = () => {
        el.scrollTop = bottomOf(el);
      };
      return;
    }
    const top = el.getBoundingClientRect().top;
    const blocks = el.querySelectorAll<HTMLElement>(
      '[data-testid="question-bubble"], .curio-prose > *',
    );
    for (const block of blocks) {
      const bounds = block.getBoundingClientRect();
      if (bounds.bottom <= top) continue;
      const offset = bounds.top - top;
      restoreReading = () => {
        if (!el.contains(block)) return;
        const shift = block.getBoundingClientRect().top - el.getBoundingClientRect().top - offset;
        if (Math.abs(shift) > 1) el.scrollTop += shift;
      };
      break;
    }
  },
);

// 用原有留白判断是否已经在底部。空闲时只对齐这次输入区尺寸变化。
function syncLayout() {
  if (firstQuestion.value) return;
  const el = scrollContainer.value;
  const content = conversation.value;
  const area = composerArea.value;
  if (!el || !content || !area) return;
  const padding = isHistorical.value ? '' : `${Math.ceil(area.getBoundingClientRect().height)}px`;
  if (content.style.paddingBottom !== padding) {
    const pinned =
      !follow &&
      !hasAfter.value &&
      !isHistorical.value &&
      !locating.value &&
      bottomOf(el) - el.scrollTop <= 1;
    if (pinned) follow = followFrom(el, { release: true });
    content.style.paddingBottom = padding;
  }
  restoreReading?.();
  pages.adjust();
  syncPosition();
}

function movedOutsideAnimation(
  el: HTMLElement,
  previous: ReturnType<typeof followFrom>,
  bottom: number,
) {
  if (Math.abs(el.scrollTop - Math.min(previous.top, bottom)) <= 1) return false;
  // 键盘收起时，浏览器可能先按旧正文限制滚动位置，再在同帧插入新问题。
  // 只接受这个中间底部，滑到其他位置仍由用户接管。
  const priorBottom = Math.max(0, previous.scrollHeight - el.clientHeight);
  return priorBottom >= previous.top || Math.abs(el.scrollTop - priorBottom) > 1;
}

// 同一面板最多挂一个动画帧。每帧读取最新底部，连续到字不重启动画。
function animateScroll() {
  if (frame !== undefined) return;
  let last = performance.now();
  function step(now: number) {
    frame = undefined;
    const el = scrollContainer.value;
    if (!el || !follow) return;
    const bottom = bottomOf(el);
    // 用户可能已经移动，浏览器还没派发 scroll。先让出控制权。
    if (
      bottom - el.scrollTop <= 1 ||
      movedOutsideAnimation(el, follow, bottom) ||
      !smooth?.matches
    ) {
      syncPosition();
      return;
    }
    // 后台恢复或掉帧时限制单帧位移。保留小数，兼容取整的 scrollTop。
    const dt = Math.min(32, Math.max(0, now - last)) / 1000;
    last = now;
    const position = el.scrollTop + follow.remainder;
    const distance = bottom - position;
    const speedChange = FOLLOW_MAX_ACCELERATION * dt;
    // 用剩余刹车距离提前减速，短距离再逐步收敛到终点。
    const targetSpeed = Math.min(
      FOLLOW_MAX_SPEED,
      distance / FOLLOW_EASE_OUT,
      Math.max(0, Math.sqrt(2 * FOLLOW_MAX_ACCELERATION * distance) - speedChange),
    );
    const speed = Math.max(
      follow.velocity - speedChange,
      Math.min(follow.velocity + speedChange, targetSpeed),
    );
    const next = Math.min(bottom, position + ((follow.velocity + speed) * dt) / 2);
    el.scrollTop = next;
    follow.velocity = speed;
    follow.top = el.scrollTop;
    follow.scrollHeight = el.scrollHeight;
    follow.remainder = next - follow.top;
    if (bottom - el.scrollTop > 1) frame = requestAnimationFrame(step);
    else syncPosition();
  }
  frame = requestAnimationFrame(step);
}

function syncPosition(scrolled = false) {
  const el = scrollContainer.value;
  if (!el) return;
  const bottom = bottomOf(el);
  const atBottom = !hasAfter.value && bottom - el.scrollTop <= 1;
  if (hasAfter.value || locating.value) stopFollowing();
  if (
    follow &&
    ((follow.until !== undefined && performance.now() > follow.until) ||
      (!atBottom && movedOutsideAnimation(el, follow, bottom)))
  ) {
    stopFollowing();
  }

  // 只有实际向下滚到底才恢复，内容收缩、点击详情或输入区重排都不算。
  if (
    scrolled &&
    atBottom &&
    !follow &&
    awaitingAnswer.value &&
    !locating.value &&
    el.scrollTop > lastTop
  ) {
    pages.cancel();
    follow = followFrom(el);
  }
  if (follow) {
    if (!atBottom && smooth?.matches && follow.until === undefined && !document.hidden) {
      animateScroll();
    } else {
      cancelScrollFrame();
      if (!atBottom) el.scrollTop = bottom;
      follow.velocity = 0;
      follow.remainder = 0;
      if (follow.release && !detailsMotion) stopFollowing();
    }
    if (follow) {
      follow.top = el.scrollTop;
      follow.scrollHeight = el.scrollHeight;
    }
  }
  if (scrolled || follow) lastTop = el.scrollTop;
  showBottomButton.value = shouldShowBottomButton(atBottom || !!follow);
}

function finishOnContentClick(event: MouseEvent) {
  if (!(event.target instanceof Element && event.target.closest('[data-page-retry]')))
    emit('finish-editing');
}

function handleScroll() {
  const el = scrollContainer.value;
  if (!el) return;
  syncPosition(true);
  if (!isHistorical.value) branchStore.setScrollTop(props.branch.id, el.scrollTop);
  if (pages.scroll()) return;
  if (branchStore.activeSelection?.branchId === props.branch.id) {
    branchStore.clearActiveSelection();
  }
}

function matchesJumpTarget(target: JumpHighlightTarget | null, branchId: string): boolean {
  if (!target || target.branchId !== branchId) return false;
  const targetPane = target.targetPane ?? 'any';
  return targetPane === 'any' || targetPane === props.paneRole;
}

const locating = computed(
  () =>
    matchesJumpTarget(branchStore.jumpHighlightTarget, props.branch.id) ||
    branchStore.questionHighlightTarget?.branchId === props.branch.id,
);

const pages = useMessagePages(
  () => props.branch,
  scrollContainer,
  isHistorical,
  locating,
  () => {
    stopFollowing();
    syncPosition();
  },
  () => !!follow && follow.until === undefined,
);
const { turns, inherited, localBefore, before: hasBefore, after: hasAfter, failed: pageFailed, pending: pagePending } = pages;
const laterFailure = ref(false);
async function loadLaterHistory() {
  laterFailure.value=false;
  try { await branchStore.loadSwitchHistory(props.branch.id,'after'); }
  catch { laterFailure.value=true; }
}
const showSource = computed(() => {
  const first = props.branch.first_question_version_id;
  if (!isHistorical.value) return !localBefore.value;
  return first
    ? props.historicalView?.question_files?.question_version_id === first
    : props.historicalView?.question_message_id === props.branch.turns[0]?.question_message_id;
});
watch([locating, isHistorical], ([jumping, historical], [, wasHistorical]) => {
  if (jumping || historical) stopFollowing();
  const el = scrollContainer.value;
  if (!el || historical === wasHistorical) return;
  if (historical) branchStore.setScrollTop(props.branch.id, el.scrollTop);
  void nextTick(() => {
    if (el !== scrollContainer.value || locating.value) return;
    el.scrollTop = historical ? 0 : branchStore.getScrollTop(props.branch.id);
    syncPosition();
  });
});
watch(hasAfter, () => syncPosition(), { flush: 'post' });

// 最后一批正文可能与终态在同一帧提交。仅原本跟随的面板处理这次排版，随后解除跟随。
watch(
  awaitingAnswer,
  (pending) => {
    if (!follow) return;
    follow.release = !pending;
    follow.until = undefined;
    syncPosition();
  },
  { flush: 'post' },
);

// 主动定位优先于滚动恢复。跟随状态只属于当前面板和分支。
watch(
  () => props.branch.id,
  (branchId) => {
    submitting.value = false;
    restoreReading = undefined;
    stopFollowing();
    detailsMotion = undefined;
    lastTop = 0;
    if (locating.value) return;
    void nextTick(() => {
      const el = scrollContainer.value;
      if (!el || props.branch.id !== branchId || locating.value) return;
      if (branchStore.hasSavedScrollTop(branchId)) {
        el.scrollTop = branchStore.getScrollTop(branchId);
        if (awaitingAnswer.value && bottomOf(el) - el.scrollTop <= 1) follow = followFrom(el);
        syncPosition();
      } else if (!isHistorical.value) {
        el.scrollTop = bottomOf(el);
        showBottomButton.value = false;
        // 首屏异步渲染的图表和代码高亮可能在 nextTick 之后才撑开正文。
        follow = followFrom(el, {
          until: awaitingAnswer.value ? undefined : performance.now() + 1500,
        });
      }
    });
  },
  { immediate: true },
);

// 依据实际排版高度跟随节流渲染的 Markdown，无需对每个增量发起动画。
onMounted(() => {
  document.addEventListener('visibilitychange', visibilityChanged);
  if (!scrollContainer.value || !conversation.value || typeof ResizeObserver === 'undefined')
    return;
  syncLayout();
  observer = new ResizeObserver(syncLayout);
  observer.observe(conversation.value);
  observer.observe(scrollContainer.value);
  if (composerArea.value) observer.observe(composerArea.value);
});

onBeforeUnmount(() => {
  document.removeEventListener('visibilitychange', visibilityChanged);
  stopFollowing();
  observer?.disconnect();
});
</script>

<template>
  <div class="relative min-h-0 flex-1 overflow-hidden">
    <div
      v-show="!firstQuestion"
      ref="scrollContainer"
      data-message-scroll
      tabindex="0"
      aria-label="对话内容"
      class="h-full overflow-y-auto [overflow-anchor:none] max-[960px]:[touch-action:pan-y_pinch-zoom]"
      :class="compact ? 'px-3.5 py-4' : 'px-4 py-5 sm:px-6'"
      v-on="pages.events"
      @scroll="handleScroll"
      @click.capture="finishOnContentClick"
    >
      <div
        ref="conversation"
        class="mx-auto w-full space-y-5 transition-none"
        :class="{ 'pb-8': isHistorical }"
        style="max-width: var(--reading-max-width)"
      >
        <!-- 历史视图可能从中间某轮开始，只有首问在场时才展示最初的引文。 -->
        <div
          v-if="hasBefore"
          :aria-busy="pagePending === 'before'"
          role="status"
          class="h-6 text-center text-xs text-[var(--text-muted)]"
        >
          <ContentSkeleton v-if="pagePending === 'before'" shape="line" class="mx-auto w-1/3 pt-1" />
          <template v-else-if="pageFailed.before">未能加载更早的对话</template>
          <button
            v-if="pageFailed.before"
            data-page-retry
            type="button"
            class="ml-2 underline"
            @mousedown.prevent
            @click.stop="pages.load('before', true)"
          >
            重试
          </button>
        </div>
        <template v-if="showSource && !firstQuestion && !isHistorical && branch.source?.origin === 'harness_switch'">
          <template v-for="item in inherited?.items" :key="item.question_version_id">
            <SwitchDivider v-if="item.source?.origin === 'harness_switch'" :source="item.source" :target="item.harness_id" />
            <SourceQuote v-else-if="item.source" :anchor="item.source.anchor" />
            <div class="flow-root">
              <MessageBubble
                :branch-id="item.branch_id"
                :question-message-id="item.question_message_id"
                :question-version-id="item.question_version_id"
                :question-text="item.question_text"
                :question-created-at="item.question_created_at"
                :question-files="item.question_files"
                :version="item.answer"
                :all-versions="[item.answer]"
                :is-historical-mode="true"
                :compact="compact"
                :pane-role="paneRole"
              />
              <button
                type="button"
                class="text-xs text-[var(--text-secondary)] hover:underline"
                @click="emit('open-source', item.branch_id, item.answer.id)"
              >
                回到原对话
              </button>
            </div>
          </template>
          <button
            v-if="inherited?.after"
            type="button"
            class="mx-auto block text-xs text-[var(--text-secondary)]"
            @click="loadLaterHistory"
          >
            {{ laterFailure ? '加载失败，重试' : '下方还有对话' }}
          </button>
          <SwitchDivider :source="branch.source" :target="branch.harness_id" />
        </template>
        <SourceQuote
          v-else-if="showSource && !firstQuestion"
          :anchor="branch.source?.anchor"
          class="mb-2!"
        />

        <!-- 1. 历史只读版本视图 -->
        <template v-if="isHistorical && historicalView">
          <MessageBubble
            :branch-id="branch.id"
            :question-message-id="historicalView.question_message_id || 'historical-q'"
            :question-version-id="
              historicalView.question_files?.question_version_id ?? historicalView.version.id
            "
            :question-text="historicalView.question_text || '历史提问'"
            :question-created-at="
              historicalView.question_created_at || historicalView.version.created_at
            "
            :question-files="historicalView.question_files ?? null"
            :version="historicalView.version.role === 'assistant' ? historicalView.version : null"
            :all-versions="historicalTurnAllVersions"
            :can-regenerate="false"
            :is-last-turn="historicalView.subsequent_turns.length === 0"
            :is-historical-mode="true"
            :pane-role="paneRole"
            :compact="compact"
            @jump-child="emit('jump-child', $event)"
            @open-anchor-popover="emit('open-anchor-popover', $event)"
            @switch-version="emit('switch-version', $event)"
          />

          <MessageBubble
            v-for="(sub, idx) in historicalView.subsequent_turns"
            :key="sub.question_message_id"
            :branch-id="branch.id"
            :question-message-id="sub.question_message_id"
            :question-version-id="
              sub.question_files?.question_version_id ?? sub.answer_version?.id ?? null
            "
            :question-text="sub.question_text"
            :question-created-at="sub.question_created_at"
            :question-files="sub.question_files ?? null"
            :version="sub.answer_version"
            :all-versions="sub.answer_version ? [sub.answer_version] : []"
            :can-regenerate="false"
            :is-last-turn="idx === historicalView.subsequent_turns.length - 1"
            :is-historical-mode="true"
            :pane-role="paneRole"
            :compact="compact"
            @jump-child="emit('jump-child', $event)"
            @open-anchor-popover="emit('open-anchor-popover', $event)"
            @switch-version="emit('switch-version', $event)"
          />
        </template>

        <!-- 2. 当前续问路径视图 -->
        <template v-else>
          <MessageBubble
            v-for="(turn, idx) in turns"
            :key="turn.question_message_id"
            :branch-id="branch.id"
            :question-message-id="turn.question_message_id"
            :question-version-id="turn.question_version_id"
            :question-text="turn.question_text"
            :question-created-at="turn.question_created_at"
            :question-files="turn.question_files ?? null"
            :version="
              turn.answer_versions.find((v) => v.id === turn.active_answer_version_id) ??
              turn.answer_versions[turn.answer_versions.length - 1] ??
              null
            "
            :all-versions="versionsOf(turn)"
            :can-regenerate="
              turn.can_regenerate && !branchStore.questionQueues[branch.id]?.items.length
            "
            :regenerate-disabled-reason="turn.regenerate_disabled_reason"
            :is-last-turn="!outgoing && (turn.position ?? idx + 1) === turnCount(branch)"
            :is-historical-mode="false"
            :pane-role="paneRole"
            :compact="compact"
            :active-run="
              activeRun && activeRun.message_id === turn.question_message_id ? activeRun : null
            "
            @jump-child="emit('jump-child', $event)"
            @open-anchor-popover="emit('open-anchor-popover', $event)"
            @branch-source="emit('branch-source', $event)"
            @switch-version="emit('switch-version', $event)"
            @regenerate="
              emit('regenerate', {
                messageId: turn.question_message_id,
                answerVersionId:
                  turn.active_answer_version_id ??
                  turn.answer_versions[turn.answer_versions.length - 1]?.id ??
                  '',
                model: $event.model,
                effort: $event.effort,
                responseVerbosity: $event.responseVerbosity,
              })
            "
            @retry="emit('retry', $event)"
          />
          <div
            v-if="hasAfter"
            :aria-busy="pagePending === 'after'"
            role="status"
            class="h-6 text-center text-xs text-[var(--text-muted)]"
          >
            <ContentSkeleton v-if="pagePending === 'after'" shape="line" class="mx-auto w-1/3 pt-1" />
            <template v-else>{{ pageFailed.after ? '未能加载后续对话' : '下方还有对话' }}</template>
            <button
              v-if="pageFailed.after"
              data-page-retry
              type="button"
              class="ml-2 underline"
              @mousedown.prevent
              @click.stop="pages.load('after', true)"
            >
              重试
            </button>
          </div>
          <MessageBubble
            v-if="outgoing && !hasAfter"
            :branch-id="branch.id"
            :question-message-id="outgoing.messageId || ''"
            :question-version-id="outgoing.receipt?.question_version_id"
            :question-text="outgoing.text || ''"
            :pending-session-message="outgoing.sessionMessage"
            question-created-at=""
            :version="null"
            :compact="compact"
            :delivery="outgoing.receipt ? undefined : 'sending'"
            :active-run="outgoing.receipt ? runStore.runsById[outgoing.receipt.run_id] : null"
            :pane-role="paneRole"
          />
          <QuestionQueue v-if="!hasAfter" :branch-id="branch.id" :compact="compact" />
        </template>
      </div>
    </div>

    <FirstQuestionLayout
      :centered="firstQuestion"
      :compact="compact"
      :anchor="branch.source?.anchor"
      @finish-editing="emit('finish-editing')"
    >
      <div
        ref="composerArea"
        class="pointer-events-none"
        :class="[
          firstQuestion ? 'shrink-0' : 'absolute bottom-0 left-0 z-20',
          { 'composer-dock': !firstQuestion && !isHistorical },
        ]"
        :style="firstQuestion ? undefined : { right: gutter }"
      >
        <!-- 按下时保持焦点，避免输入框失焦收起后按钮移出指针，松开时收不到 click。 -->
        <Transition name="curio-fade">
          <Button
            v-if="!firstQuestion && showBottomButton"
            variant="secondary"
            size="icon"
            data-testid="scroll-to-bottom-button"
            aria-label="回到底部"
            class="group pointer-events-auto absolute inset-x-0 bottom-full mx-auto mb-2.5 flex rounded-full bg-[var(--bg-surface)] shadow-[var(--shadow-popover)] focus-visible:outline-2 focus-visible:outline-[var(--accent-primary)]"
            :class="generating ? 'size-12.75' : 'size-9'"
            @mousedown.left.prevent
            @click="handleReturnToBottom"
          >
            <PulseDots v-if="generating" class="group-hover:hidden group-focus-visible:hidden" />
            <ArrowDown
              aria-hidden="true"
              :size="18"
              :stroke-width="2"
              :class="{ 'hidden group-hover:block group-focus-visible:block': generating }"
            />
          </Button>
        </Transition>
        <slot :on-submitting="onSubmitting" />
      </div>
    </FirstQuestionLayout>
  </div>
</template>

<style scoped>
/* 遮住输入框圆角和底边下滚过的文字，保留侧边空白处的滚轮穿透。 */
.composer-dock::before {
  content: '';
  position: absolute;
  inset: -16px 0 0;
  background: linear-gradient(transparent, var(--bg-canvas) 24px);
}
</style>
