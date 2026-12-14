<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue';
import {
  AlertTriangle,
  RefreshCw,
  Send,
  Square,
} from 'lucide-vue-next';
import Alert from '@/components/ui/Alert.vue';
import Button from '@/components/ui/Button.vue';
import Textarea from '@/components/ui/Textarea.vue';
import ConfirmDialog from '@/components/modals/ConfirmDialog.vue';
import { formatErrorDisplay } from '@/lib/errorMessages';
import { pushToast } from '@/lib/toast';
import { useBranchStore, useRunStore, useSettingsStore } from '@/stores';
import ApprovalCard from './ApprovalCard.vue';
import ContextRemainingBadge from './ContextRemainingBadge.vue';

const props = withDefaults(
  defineProps<{
    branchId: string;
    compact?: boolean;
  }>(),
  {
    compact: false,
  },
);

const emit = defineEmits<{
  'focus-model-picker': [];
}>();

const settingsStore = useSettingsStore();
const branchStore = useBranchStore();
const runStore = useRunStore();

const isSubmitting = ref(false);
const isApproving = ref(false);
const confirmUseDefaultOpen = ref(false);
const isFocused = ref(false);
const composerBoxRef = ref<HTMLElement | null>(null);
const textareaRef = ref<InstanceType<typeof Textarea> | null>(null);

const draft = computed({
  get: () => branchStore.getDraft(props.branchId),
  set: (val: string) => branchStore.setDraft(props.branchId, val),
});

const activeRun = computed(() => runStore.getActiveRunForBranch(props.branchId));
const pendingApproval = computed(() => activeRun.value?.pending_approval ?? null);
const branchError = computed(() => branchStore.branchActionError[props.branchId] ?? null);

// 未点击且无草稿时收起为超紧凑单行，点击/聚焦或存在草稿内容时展开
const isExpanded = computed(
  () => activeRun.value === null && (isFocused.value || draft.value.trim().length > 0),
);

const hasFloatingBanner = computed(() =>
  Boolean(pendingApproval.value || showModelRecovery.value || branchError.value),
);

const floatingWrapperStyle = computed(() => {
  if (isExpanded.value || hasFloatingBanner.value) {
    return { maxWidth: 'var(--reading-max-width)' };
  }
  return { maxWidth: props.compact ? '340px' : '400px' };
});

watch(
  () => props.branchId,
  () => {
    isFocused.value = false;
  },
);

function expandAndFocus() {
  if (activeRun.value !== null) return;
  isFocused.value = true;
  void nextTick(() => {
    textareaRef.value?.focus();
  });
}

function handleBoxFocusIn() {
  if (activeRun.value !== null) return;
  isFocused.value = true;
}

function handleBoxFocusOut(event: FocusEvent) {
  const nextTarget = event.relatedTarget as Node | null;
  if (nextTarget && composerBoxRef.value?.contains(nextTarget)) {
    return;
  }
  isFocused.value = false;
}

const showModelRecovery = computed(() => {
  if (settingsStore.isSelectedModelUnavailable) return true;
  const banner = branchStore.modelRecoveryBanner;
  return Boolean(banner && banner.branchId === props.branchId);
});

const canSend = computed(() => {
  if (isSubmitting.value) return false;
  if (activeRun.value !== null) return false;
  if (!draft.value.trim()) return false;
  if (settingsStore.needsFirstUseConfirmation) return false;
  if (settingsStore.hasEffortMismatch) return false;
  if (settingsStore.isSelectedModelUnavailable) return false;
  return true;
});

const shortcutHint = computed(() =>
  settingsStore.localPrefs.sendShortcut === 'enter'
    ? 'Enter 发送 · Shift+Enter 换行'
    : 'Ctrl/Cmd+Enter 发送 · Enter 换行',
);

async function handleSend() {
  if (!canSend.value) return;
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

function handleTextareaKeydown(event: KeyboardEvent) {
  if (event.isComposing) return;
  if (event.key === 'Escape' && !draft.value.trim()) {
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
</script>

<template>
  <section
    aria-label="对话输入区"
    data-testid="composer-section"
    :data-expanded="String(isExpanded)"
    class="pointer-events-none absolute inset-x-0 bottom-0 z-20"
    :class="compact ? 'px-3 pb-2.5' : 'px-4 pb-3 sm:px-6'"
  >
    <div
      class="mx-auto w-full transition-[max-width] duration-220 ease-[cubic-bezier(0.22,1,0.36,1)] motion-reduce:transition-none"
      :class="hasFloatingBanner ? 'space-y-2' : ''"
      :style="floatingWrapperStyle"
    >
      <!-- 1. 工具审批卡片（pending_approval 时悬浮在输入区上方） -->
      <div v-if="pendingApproval" class="pointer-events-auto">
        <ApprovalCard
          :approval="pendingApproval"
          :submitting="isApproving"
          @reply="handleApprovalReply"
        />
      </div>

      <!-- 2. 模型不可用 / 被 Harness 拒绝的三项恢复操作栏（PRD §5.8 AC-26，绝不静默替换） -->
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

      <!-- 4. 其他分支提交错误提示（保留草稿，如 422 超限 / 联网搜索不可用 / Codex 不可达） -->
      <Alert
        v-if="branchError && !showModelRecovery"
        variant="danger"
        class="pointer-events-auto items-center text-xs shadow-[var(--shadow-popover)]"
      >
        <AlertTriangle :size="15" :stroke-width="1.75" class="shrink-0 text-[var(--status-danger)]" />
        <span class="min-w-0 flex-1">{{ formatErrorDisplay(branchError) }}</span>
      </Alert>

      <!-- 5. 悬浮输入胶囊 / 展开输入卡片（宽高、圆角、底部栏使用同一缓动曲线同步过渡，无布局跳变） -->
      <div
        ref="composerBoxRef"
        data-testid="composer-box"
        class="pointer-events-auto flex flex-col border border-[var(--accent-primary)]/35 ring-1 ring-[var(--accent-primary)]/12 backdrop-blur-md transition-[border-radius,padding,box-shadow,border-color,background-color] duration-220 ease-[cubic-bezier(0.22,1,0.36,1)] motion-reduce:transition-none hover:border-[var(--accent-primary)] hover:ring-[var(--accent-primary)]/30 focus-within:border-[var(--accent-primary)] focus-within:ring-[var(--accent-primary)]/35"
        :class="
          isExpanded
            ? 'rounded-[16px] bg-[var(--bg-surface)]/96 p-2.5 shadow-[var(--shadow-modal)]'
            : 'cursor-text rounded-[20px] bg-[var(--bg-surface)]/92 px-3 py-1 shadow-[var(--shadow-popover)]'
        "
        @click="!isExpanded && expandAndFocus()"
        @focusin="handleBoxFocusIn"
        @focusout="handleBoxFocusOut"
      >
        <!-- 顶行：输入框 +（收起态右侧的）紧凑上下文徽章与取消按钮 -->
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

        <!-- 底部操作栏：通过 CSS Grid 0fr <-> 1fr 与透明度同步丝滑展开/收起 -->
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
              <div class="flex min-w-0 flex-wrap items-center gap-2">
                <!-- 分支级上下文剩余（展开态显示在底部操作栏左侧） -->
                <ContextRemainingBadge v-if="isExpanded" :branch-id="branchId" />
                <span class="text-[11px] text-[var(--text-muted)]">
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
                  :disabled="!canSend"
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
    </div>

    <!-- 显式确认改用 Harness 默认组合弹窗（禁止未经确认静默替换） -->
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
