<script setup lang="ts">
import ContentSkeleton from '@/components/ui/ContentSkeleton.vue';
import { useConversationViewport } from '@/composables/useConversationViewport';
import { computed, ref, watch } from 'vue';
import { turnCount, versionsOf } from '@/engine/branchSync';
import FirstQuestionLayout from './FirstQuestionLayout.vue';
import { ArrowDown } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import PulseDots from '@/components/ui/PulseDots.vue';
import { useBranchStore, useRunStore } from '@/stores';
import type { BranchCommand } from '@/composables/useBranchCommands';
import type { JumpHighlightTarget } from '@/stores/branch';
import type {
  AnchorInput,
  AnchorRecord,
  BranchDetail,
  BranchTurn,
  QuestionEdit,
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
      sideOnly?: boolean;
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
  retry: [runId: string, edit?: QuestionEdit];
}>();

const branchStore = useBranchStore();
const runStore = useRunStore();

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

// 匹配历史版本所属问题轮次的全部版本列表，方便在版本间切换回当前路径
const historicalTurnAllVersions = computed(() => {
  const hist = props.historicalView;
  if (!hist) return [];
  const turn = props.branch.turns.find((t) => versionsOf(t).some((v) => v.id === hist.version.id));
  return turn ? versionsOf(turn) : [hist.version];
});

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

function handleReturnToBottom() {
  void returnToBottom();
  emit('finish-editing');
}

function finishOnContentClick(event: MouseEvent) {
  if (!(event.target instanceof Element && event.target.closest('[data-page-retry]')))
    emit('finish-editing');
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

watch(() => props.branch.id, () => { submitting.value = false; });

const {
  pages,
  scrollContainer,
  gutter,
  conversation,
  contentFrame,
  composerArea,
  showBottomButton,
  handleScroll,
  returnToBottom,
} = useConversationViewport(() => props.branch, isHistorical, firstQuestion, awaitingAnswer, locating);
const { turns, inherited, localBefore, before: hasBefore, after: hasAfter, failed: pageFailed, pending: pagePending } = pages;
// 用同一行承接临时问题与正式回执。只有回执能把本机操作关联到消息 ID。
// WS 先到时按正式历史渲染，不能凭文字或出现顺序认领另一台设备的问题。
interface DisplayRow {
  key: string;
  turn: BranchTurn;
  pending?: BranchCommand;
}
const rows = computed<DisplayRow[]>((previous) => {
  const keys = new Map(
    previous?.map(({ key, turn, pending }) => [
      pending?.receipt?.question_message_id ?? turn.question_message_id,
      key,
    ]),
  );
  const visible: DisplayRow[] = turns.value.map((turn) => ({
    key: keys.get(turn.question_message_id) ?? turn.question_message_id,
    turn,
  }));
  const pending = outgoing.value;
  if (pending && !hasAfter.value) {
    visible.push({
      key: pending.key,
      pending,
      turn: {
        question_message_id: pending.messageId ?? '',
        question_version_id: pending.receipt?.question_version_id ?? '',
        path_spans: pending.path_spans,
        question_text: pending.text ?? '',
        question_created_at: '',
        answer_versions: [],
        active_answer_version_id: null,
        can_regenerate: false,
        regenerate_disabled_reason: null,
      },
    });
  }
  return visible;
});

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
</script>

<template>
  <div class="relative min-h-0 flex-1 overflow-hidden">
    <div
      v-show="!firstQuestion"
      ref="scrollContainer"
      data-message-scroll
      tabindex="0"
      aria-label="对话内容"
      class="h-full overflow-y-auto [overflow-anchor:none] mobile:[touch-action:pan-y_pinch-zoom]"
      :class="compact ? 'px-3.5 py-4' : 'px-4 py-5 sm:px-6'"
      v-on="pages.events"
      @scroll="handleScroll"
      @click.capture="finishOnContentClick"
    >
      <div ref="contentFrame" class="mx-auto w-full" style="max-width: var(--reading-max-width)">
        <div
          ref="conversation"
          data-message-content
          class="space-y-5 transition-none"
          :class="{ 'pb-8': isHistorical }"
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
                  :path-spans="item.path_spans"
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
              :path-spans="historicalView.path_spans"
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
              :path-spans="sub.path_spans"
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
              v-for="({ key, turn, pending }, idx) in rows"
              :key="key"
              :pending-session-message="pending?.sessionMessage"
              :delivery="pending && !pending.receipt ? 'sending' : undefined"
              :branch-id="branch.id"
              :question-message-id="turn.question_message_id"
              :question-version-id="turn.question_version_id || null"
              :path-spans="turn.path_spans"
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
              :is-last-turn="!!pending || (!outgoing && (turn.position ?? idx + 1) === turnCount(branch))"
              :is-historical-mode="false"
              :pane-role="paneRole"
              :compact="compact"
              :active-run="
                pending?.receipt
                  ? runStore.runsById[pending.receipt.run_id]
                  : activeRun?.message_id === turn.question_message_id ? activeRun : null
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
              @retry="(runId, edit) => emit('retry', runId, edit)"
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
            <QuestionQueue v-if="!hasAfter" :branch-id="branch.id" :compact="compact" />
          </template>
        </div>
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
            class="group pointer-events-auto absolute inset-x-0 bottom-full mx-auto mb-2.5 flex rounded-full bg-[var(--bg-surface)] shadow-[var(--shadow-popover)] focus-visible:outline-2 focus-visible:outline-[var(--control-outline)]"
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
