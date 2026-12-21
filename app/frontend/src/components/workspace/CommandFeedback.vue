<script setup lang="ts">
import { turnCount } from '@/engine/branchSync';
import { computed, ref } from 'vue';
import Button from '@/components/ui/Button.vue';
import { useWaitPhase } from '@/composables/useWaitPhase';
import type { BranchCommand } from '@/composables/useBranchCommands';
import { useBranchStore } from '@/stores';
import { copyToClipboard } from '@/lib/utils';
import { pushToast } from '@/lib/toast';

const props = defineProps<{ action: BranchCommand }>();
const store = useBranchStore();
const phase = useWaitPhase(() => props.action.started);
const otherTurn = computed(() => {
  const { kind, stage, originalCount, branch } = props.action;
  return (
    kind === 'question' &&
    stage === 'sending' &&
    turnCount(store.branchesById[branch]) > originalCount
  );
});
const label = computed(() => {
  const { stage, kind } = props.action;
  if (stage === 'uncertain')
    return kind === 'regenerate' ? '不确定是否已开始重新回答' : '不确定是否已发送成功';
  if (stage === 'checking') return '正在查询状态…';
  if (stage === 'accepted') return '已收到，正在刷新…';
  if (stage === 'syncFailed') return '刷新回答失败';
  if (otherTurn.value || phase.value === 'slow' || phase.value === 'long') {
    return stage === 'saving' ? '正在保存草稿…' : '正在等待服务器响应…';
  }
  return '';
});
const checking = ref(false);
async function readHistory() {
  if (checking.value) return;
  const action = props.action;
  checking.value = true;
  try {
    await store.loadBranch(action.branch, { setCurrent: false, silent: true, fresh: true });
  } catch {
    if (action === props.action && action.stage === 'sending') {
      pushToast('查询失败，仍在等待服务器响应', { variant: 'warning' });
    }
  } finally {
    checking.value = false;
  }
}
async function copy() {
  const copied = await copyToClipboard(props.action.text ?? '').catch(() => false);
  pushToast(copied ? '已复制' : '复制失败，请手动复制', {
    variant: copied ? 'success' : 'warning',
  });
}
async function replay() {
  try {
    await store.replayCommand(props.action.branch);
  } catch (error) {
    if (props.action.stage !== 'uncertain' || props.action.checked) {
      pushToast(error instanceof Error ? error.message : '重试失败', { variant: 'danger' });
    }
  }
}
</script>

<template>
  <div
    v-if="label"
    class="pointer-events-auto flex flex-wrap items-center gap-2 rounded-[var(--radius-lg)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs text-[var(--text-secondary)] shadow-[var(--shadow-bubble)]"
  >
    <span role="status">{{ label }}</span>
    <Button
      v-if="action.stage === 'syncFailed'"
      size="xs"
      variant="secondary"
      @click="store.checkCommand(action.branch)"
      >重试</Button
    >
    <template v-if="action.stage === 'uncertain'">
      <span v-if="action.error" class="text-[var(--status-warning)]">{{ action.error }}</span>
      <Button size="xs" variant="outline" @click="store.checkCommand(action.branch)"
        >重新查询</Button
      >
      <template v-if="action.checked">
        <Button size="xs" @click="replay">重新发送</Button>
        <Button size="xs" variant="ghost" @click="store.endWaiting(action.branch)">不再等待</Button>
        <span>请先查看上方对话确认是否已发出；点「不再等待」不会取消已经发出的请求。</span>
      </template>
    </template>
    <Button
      v-if="phase === 'long' && action.stage === 'sending' && !action.text"
      size="xs"
      variant="outline"
      :disabled="checking"
      @click="readHistory"
      >{{ checking ? '正在查询…' : '刷新查看' }}</Button
    >
    <template v-if="action.stage === 'uncertain' || otherTurn">
      <details v-if="action.text" class="min-w-0">
        <summary class="cursor-pointer">查看已输入内容</summary>
        <p class="max-h-20 overflow-auto whitespace-pre-wrap break-all">{{ action.text }}</p>
      </details>
    </template>
    <Button
      v-if="action.text && (action.stage === 'uncertain' || otherTurn || phase === 'long')"
      size="xs"
      variant="ghost"
      @click="copy"
      >复制</Button
    >
  </div>
</template>
