<script setup lang="ts">
import PathText from './PathText.vue';
import { computed, nextTick, watch } from 'vue';
import { CornerUpLeft, ListRestart, Route } from 'lucide-vue-next';
import { useBranchStore } from '@/stores/branch';
import { useRunStore } from '@/stores/run';
import { pushToast } from '@/lib/toast';
import { harnessLabel } from '@/lib/harnessLabel';
import type { QueueItem, QueueCommand } from '@/types/api';
import FollowupBubble from './FollowupBubble.vue';
import PulseDots from '@/components/ui/PulseDots.vue';

const props = defineProps<{ branchId: string; compact?: boolean }>();
const store = useBranchStore();
const runs = useRunStore();
const queue = computed(() => store.questionQueues[props.branchId]);
const active = computed(() => runs.getActiveRunForBranch(props.branchId));
const sending = computed(() => {
  const pending = store.pendingQueue[props.branchId];
  return pending && pending.revision === store.queueRevisions[props.branchId]
    ? pending.question
    : null;
});
const busy = computed(() => store.queueBusy[props.branchId]);
const empty = computed(() => !store.hasNewInput(props.branchId));
const uncertain = computed(() => queue.value?.items.some((x) => x.state === 'uncertain'));
const paused = computed(() => {
  switch (queue.value?.reason) {
    case 'cancelled':
      return '已停止回答，后续问题已暂停';
    case 'failed':
      return '上一问未完成，后续问题已暂停';
    case 'preparation_failed':
      return '新分支未创建，问题已保留';
    case 'interrupted':
      return '上一次执行已中断';
    case 'ATTACHMENT_MISSING':
      return '资料缺失，请撤回后重新上传';
    case 'INVALID_ANCHOR':
      return '需要一份已完成的回答才能切换工具';
    case 'revoked':
    case 'PERMISSION_DENIED':
    case 'MODEL_UNAVAILABLE':
    case 'HARNESS_UNAVAILABLE':
      return '连接或权限已变化，请检查后继续';
    default:
      return '队列已暂停';
  }
});
watch(
  () => [
    active.value?.run_id,
    active.value?.accepting_guidance,
    active.value?.pending_approval?.approval_id,
  ],
  () => {
    if (queue.value?.items.length) void store.refreshQueue(props.branchId, true);
  },
);

async function act(command: QueueCommand, item?: QueueItem) {
  const id = props.branchId;
  const focus = document.activeElement;
  const scope = focus?.closest('[data-question-queue]');
  const panel = scope?.closest('[data-message-scroll]')?.parentElement;
  try {
    await store.changeQueue(id, command, item);
    await nextTick();
    if (scope && focus && !focus.isConnected && document.activeElement === document.body)
      (
        scope.querySelector<HTMLButtonElement>('button:not(:disabled)') ??
        panel?.querySelector<HTMLTextAreaElement>('textarea')
      )?.focus({ preventScroll: true });
  } catch (error) {
    if (props.branchId === id)
      pushToast(error instanceof Error ? error.message : '排队操作失败', { variant: 'danger' });
  }
}
async function cancel(id: string) {
  const branch = props.branchId;
  try {
    await store.cancelQueuePreparation(branch, id);
  } catch {
    if (props.branchId === branch)
      pushToast('未能取消分支准备，正在同步状态', { variant: 'warning' });
  }
}
</script>

<template>
  <section
    v-if="queue && (queue.items.length || queue.withdrawn.length)"
    data-question-queue
    aria-label="排队问题"
    class="flex flex-col gap-4"
  >
    <div v-if="queue.paused && !uncertain && queue.items.length" class="queue-row" role="status">
      <span>{{ paused }}</span>
      <button
        v-if="queue.items[0]?.can_control"
        type="button"
        :disabled="!!busy || !!active"
        @click="
          act({
            action: 'resume',
            body: { after_run_id: queue.after_run_id, tip_version_id: queue.tip_version_id },
          })
        "
      >
        <ListRestart :size="15" aria-hidden="true" />继续排队
      </button>
    </div>
    <FollowupBubble
      v-for="(item, index) in queue.items"
      :key="item.item_id"
      :item="item"
      :branch-id="branchId"
      :compact="compact"
    >
      <div class="queue-row" :aria-busy="busy === item.item_id">
        <PulseDots v-if="busy === item.item_id" />
        <template v-if="item.state === 'uncertain'">
          <span role="status">无法确认是否已送达，未重复发送</span>
          <template v-if="item.can_control">
            <button
              type="button"
              :disabled="!!busy"
              @click="
                act({ action: 'resolve', item: item.item_id, body: { decision: 'skip' } }, item)
              "
            >
              跳过此条
            </button>
            <button
              type="button"
              :disabled="!!busy"
              @click="
                act(
                  {
                    action: 'resolve',
                    item: item.item_id,
                    body: { decision: 'recover_draft', restore_if_empty: empty },
                  },
                  item,
                )
              "
            >
              取回草稿
            </button>
          </template>
        </template>
        <template v-else-if="item.state === 'preparing'">
          <span>正在准备 {{ harnessLabel(item.harness_id) }} 分支</span>
          <button
            v-if="item.can_control && item.preparation_request_id"
            type="button"
            @click="cancel(item.preparation_request_id)"
          >
            取消
          </button>
        </template>
        <span v-else-if="item.state === 'steering'" role="status">正在引导…</span>
        <template v-else>
          <span v-if="item.steer_unavailable_reason === 'different_target'"
            >{{ harnessLabel(item.harness_id) }} · 按所选配置回答</span
          >
          <span v-else-if="item.steer_unavailable_reason === 'ATTACHMENT_MISSING'"
            >资料缺失，请撤回后重新上传</span
          >
          <span v-else-if="item.steer_unavailable_reason === 'INPUT_TOO_LONG'"
            >当前回答的剩余空间不足</span
          >
          <span v-else-if="item.steer_unavailable_reason === 'not_sent'">当前回答未接收引导</span>
          <span
            v-else-if="
              item.steer_unavailable_reason &&
              !['unavailable', 'not_active'].includes(item.steer_unavailable_reason)
            "
            >当前回答无法接收全部资料</span
          >
          <span>{{ queue.paused ? '已暂停' : '排队中' }}</span>
          <button
            v-if="
              item.can_steer &&
              active &&
              !queue.paused &&
              active.accepting_guidance &&
              !active.pending_approval
            "
            type="button"
            :disabled="!!busy"
            :aria-label="`引导第 ${index + 1} 个排队问题`"
            @click="
              act(
                { action: 'steer', item: item.item_id, body: { expected_run_id: active.run_id } },
                item,
              )
            "
          >
            <Route :size="14" aria-hidden="true" />引导
          </button>
          <button
            v-if="item.can_withdraw"
            type="button"
            :disabled="!!busy"
            :aria-label="`撤回第 ${index + 1} 个排队问题`"
            @click="
              act(
                { action: 'withdraw', item: item.item_id, body: { restore_if_empty: empty } },
                item,
              )
            "
          >
            <CornerUpLeft :size="14" aria-hidden="true" />撤回
          </button>
        </template>
      </div>
    </FollowupBubble>
    <details v-if="queue.withdrawn.length" class="text-right">
      <summary class="cursor-pointer text-xs text-[var(--text-muted)]">
        已撤回 · {{ queue.withdrawn.length }}
      </summary>
      <FollowupBubble
        v-for="item in queue.withdrawn"
        :key="item.item_id"
        :item="item"
        :branch-id="branchId"
        :compact="compact"
        class="mt-3"
      >
        <div class="queue-row">
          <span v-if="!empty">当前草稿已保留，清空后可取回</span>
          <button
            type="button"
            :disabled="!empty || !!busy"
            @click="act({ action: 'restore', item: item.item_id, body: {} }, item)"
          >
            放回输入框
          </button>
        </div>
      </FollowupBubble>
    </details>
  </section>
  <div
    v-if="sending"
    data-pending="sending"
    class="ml-auto w-fit max-w-[85%] text-right"
    aria-busy="true"
  >
    <div
      class="whitespace-pre-wrap break-words rounded-[22px] bg-[var(--bg-user-bubble)] px-4 py-2.5 text-left"
      style="font-size: var(--reading-font-size); line-height: var(--reading-line-height)"
    >
      <PathText :text="sending" :spans="store.pendingQueue[branchId]?.path_spans" />
    </div>
    <PulseDots />
  </div>
</template>
<style scoped>
.queue-row {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  align-items: center;
  gap: 0 8px;
  color: var(--text-muted);
  font-size: 12px;
}
.queue-row button {
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  color: var(--text-secondary);
  min-height: 32px;
  padding: 0 4px;
  border-radius: 8px;
}
.queue-row button:hover,
.queue-row button:focus-visible {
  color: var(--accent-primary);
  background: var(--bg-user-bubble);
}
.queue-row button:disabled {
  cursor: default;
  opacity: 0.5;
}
@media (pointer: coarse) {
  .queue-row button {
    min-height: 40px;
  }
}
</style>
