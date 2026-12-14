<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { ArrowDown, Sparkles } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import { useBranchStore, useRunStore } from '@/stores';
import type { JumpHighlightTarget } from '@/stores/branch';
import type { AnchorInput, AnchorRecord, BranchDetail, VersionLookupResponse } from '@/types/api';
import MessageBubble from './MessageBubble.vue';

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
  'jump-child': [branchId: string];
  'open-anchor-popover': [
    payload: {
      anchors: AnchorRecord[];
      rect: { top: number; left: number; width: number; height: number };
    },
  ];
  'valid-selection': [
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
    },
  ];
  retry: [runId: string];
}>();

const branchStore = useBranchStore();
const runStore = useRunStore();

const scrollContainer = ref<HTMLElement | null>(null);
const autoStickBottom = ref(true);

const activeRun = computed(() => runStore.getActiveRunForBranch(props.branch.id));

const isHistorical = computed(() => Boolean(props.historicalView?.is_historical));

const conversation = ref<HTMLElement | null>(null);
let observer: ResizeObserver | undefined;

// 匹配历史版本所属问题轮次的全部版本列表，方便在版本间切换回当前路径
const historicalTurnAllVersions = computed(() => {
  const hist = props.historicalView;
  if (!hist) return [];
  const turn = props.branch.turns.find((t) =>
    t.answer_versions.some((v) => v.id === hist.version.id),
  );
  return turn?.answer_versions ?? [hist.version];
});

function isNearBottom(el: HTMLElement): boolean {
  return el.scrollHeight - el.scrollTop - el.clientHeight < 84;
}

function handleScroll() {
  const el = scrollContainer.value;
  if (!el) return;
  autoStickBottom.value = isNearBottom(el);
  branchStore.setScrollTop(props.branch.id, el.scrollTop);
  if (branchStore.activeSelection?.branchId === props.branch.id) {
    branchStore.clearActiveSelection();
  }
}

function scrollToBottom(smooth = true) {
  const el = scrollContainer.value;
  if (!el) return;
  autoStickBottom.value = true;
  el.scrollTo({
    top: el.scrollHeight,
    behavior: smooth ? 'smooth' : 'auto',
  });
}

function matchesJumpTarget(target: JumpHighlightTarget | null, branchId: string): boolean {
  if (!target || target.branchId !== branchId) return false;
  const targetPane = target.targetPane ?? 'any';
  return targetPane === 'any' || targetPane === props.paneRole;
}

// 收到指向当前面板的回跳定位或来源问题定位时，暂停吸底避免 ResizeObserver 覆盖定位
watch(
  () => [branchStore.jumpHighlightTarget, branchStore.questionHighlightTarget] as const,
  ([jumpTarget, qTarget]) => {
    if (
      matchesJumpTarget(jumpTarget, props.branch.id) ||
      (qTarget && qTarget.branchId === props.branch.id)
    ) {
      autoStickBottom.value = false;
    }
  },
  { immediate: true },
);

// 切换分支时恢复滚动位置
watch(
  () => props.branch.id,
  (branchId) => {
    // 回跳或来源问题定位时由目标气泡负责滚动，不再恢复上次滚动位置或吸底。
    if (
      matchesJumpTarget(branchStore.jumpHighlightTarget, branchId) ||
      branchStore.questionHighlightTarget?.branchId === branchId
    ) {
      autoStickBottom.value = false;
      return;
    }
    void nextTick(() => {
      if (props.branch.id !== branchId) return;
      if (
        matchesJumpTarget(branchStore.jumpHighlightTarget, branchId) ||
        branchStore.questionHighlightTarget?.branchId === branchId
      ) {
        autoStickBottom.value = false;
        return;
      }
      const el = scrollContainer.value;
      if (!el) return;
      if (branchStore.hasSavedScrollTop(branchId)) {
        el.scrollTop = branchStore.getScrollTop(branchId);
        autoStickBottom.value = isNearBottom(el);
      } else {
        el.scrollTop = el.scrollHeight;
        autoStickBottom.value = true;
      }
    });
  },
  { immediate: true },
);

// 新问题提交后，即使刚从子分支回跳，也要恢复跟随最新一轮。
watch(
  [() => props.branch.id, () => props.branch.turns.length],
  ([id, count], [previousId, previousCount]) => {
    if (id === previousId && count > previousCount && !isHistorical.value) {
      scrollToBottom(false);
    }
  },
  { flush: 'post' },
);

// Markdown 节流、公式和代码高亮都可能晚于流式事件改变正文高度。
onMounted(() => {
  if (!conversation.value || typeof ResizeObserver === 'undefined') return;
  observer = new ResizeObserver(() => {
    const el = scrollContainer.value;
    if (el && autoStickBottom.value && !isHistorical.value) el.scrollTop = el.scrollHeight;
  });
  observer.observe(conversation.value);
});

onBeforeUnmount(() => observer?.disconnect());
</script>

<template>
  <div class="relative min-h-0 flex-1 overflow-hidden">
    <div
      ref="scrollContainer"
      class="h-full overflow-y-auto"
      :class="compact ? 'px-3.5 py-4' : 'px-4 py-5 sm:px-6'"
      @scroll="handleScroll"
    >
      <div
        ref="conversation"
        class="mx-auto w-full space-y-6"
        :class="isHistorical ? 'pb-8' : 'pb-24'"
        style="max-width: var(--reading-max-width)"
      >
        <!-- 1. 历史只读版本视图 -->
        <template v-if="isHistorical && historicalView">
          <MessageBubble
            :branch-id="branch.id"
            :question-message-id="historicalView.question_message_id || 'historical-q'"
            :question-version-id="historicalView.question_files?.question_version_id ?? historicalView.version.id"
            :question-text="historicalView.question_text || '历史提问'"
            :question-created-at="historicalView.question_created_at || historicalView.version.created_at"
            :question-files="historicalView.question_files ?? null"
            :version="historicalView.version"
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
            :question-version-id="sub.question_files?.question_version_id ?? sub.answer_version?.id ?? null"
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
          <div
            v-if="branch.turns.length === 0"
            class="flex flex-col items-center justify-center rounded-[var(--radius-xl)] border border-dashed border-[var(--border-default)] bg-[var(--bg-surface)]/60 px-6 py-12 text-center"
          >
            <div
              class="mb-3 flex h-10 w-10 items-center justify-center rounded-full bg-[var(--accent-primary-soft)] text-[var(--accent-primary)]"
            >
              <Sparkles :size="20" :stroke-width="1.75" />
            </div>
            <h2 class="text-base font-semibold text-[var(--text-primary)]">
              开始探索「{{ branch.title }}」
            </h2>
            <p class="mt-1.5 max-w-md text-xs leading-relaxed text-[var(--text-secondary)]">
              在下方输入你的第一个问题。收到 AI 回答后，可以划选正文中的任意陌生概念，递归创建独立子分支深入钻研。
            </p>
          </div>

          <MessageBubble
            v-for="(turn, idx) in branch.turns"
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
            :all-versions="turn.answer_versions"
            :can-regenerate="turn.can_regenerate"
            :regenerate-disabled-reason="turn.regenerate_disabled_reason"
            :is-last-turn="idx === branch.turns.length - 1"
            :is-historical-mode="false"
            :pane-role="paneRole"
            :compact="compact"
            :active-run="
              activeRun && activeRun.message_id === turn.question_message_id ? activeRun : null
            "
            @jump-child="emit('jump-child', $event)"
            @open-anchor-popover="emit('open-anchor-popover', $event)"
            @valid-selection="emit('valid-selection', $event)"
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
              })
            "
            @retry="emit('retry', $event)"
          />
        </template>
      </div>
    </div>

    <!-- 流式输出且用户手动上滚暂停吸底时，提供一键回到底部按钮 -->
    <div
      v-if="activeRun && !autoStickBottom"
      class="pointer-events-none absolute right-0 bottom-16 left-0 z-10 flex justify-center"
    >
      <Button
        variant="secondary"
        size="xs"
        class="pointer-events-auto shadow-[var(--shadow-popover)]"
        @click="scrollToBottom(true)"
      >
        <ArrowDown :size="13" :stroke-width="1.75" />
        正在生成，回到底部
      </Button>
    </div>
  </div>
</template>
