<script setup lang="ts">
import ContentSkeleton from '@/components/ui/ContentSkeleton.vue';
import { ref, watch } from 'vue';
import { RefreshCw } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import ConfirmDialog from '@/components/modals/ConfirmDialog.vue';
import type { AccountActions } from './accountActions';
const props = defineProps<{ actions: AccountActions; compact?: boolean; progressive?: boolean }>();
const alert = ref<HTMLElement>();
watch(
  () => props.actions.message,
  (text) => {
    if (text) alert.value?.focus();
  },
  { flush: 'post' },
);
</script>

<template>
  <section
    :aria-busy="actions.busy"
    class="account-panel text-sm"
    :class="compact && $slots.header ? 'flex flex-col gap-3' : 'space-y-4'"
  >
    <slot name="header" />
    <div
      v-if="!compact || (!actions.ready && (!progressive || actions.message))"
      class="flex flex-wrap items-center gap-2"
    >
      <div class="min-w-0 flex-1 text-xs leading-relaxed text-[var(--text-secondary)]">
        <slot name="intro" />
        <ContentSkeleton v-if="!progressive && actions.busy && !actions.ready" class="my-2" />
      </div>
      <Button
        v-if="!compact || !actions.busy"
        variant="ghost"
        size="sm"
        :disabled="actions.busy"
        @click="actions.reload()"
      >
        <RefreshCw :size="15" />刷新
      </Button>
    </div>
    <p v-else-if="actions.busy" role="status" class="sr-only">处理中…</p>
    <p
      v-if="actions.message"
      ref="alert"
      role="alert"
      tabindex="-1"
      class="text-sm text-[var(--status-danger)]"
    >
      {{ actions.message }}
    </p>
    <slot v-if="actions.ready || progressive" />
    <ConfirmDialog
      v-if="actions.pending"
      :open="true"
      :title="actions.pending.title"
      :description="actions.pending.description"
      :detail="actions.pending.target"
      :confirm-label="actions.pending.title"
      :loading="actions.busy"
      :danger="actions.pending.danger ?? true"
      focus-cancel
      @update:open="actions.cancel"
      @confirm="actions.confirm"
    />
  </section>
</template>

<style scoped>
.account-panel :deep(.record) {
  display: flex;
  align-items: center;
  gap: 12px;
  padding-block: 16px;
  border-top: 1px solid var(--border-default);
}
.account-panel :deep(.record > :first-child) {
  flex: 1;
  min-width: 0;
}
.account-panel :deep(.meta) {
  margin-top: 4px;
  font-size: 12px;
  line-height: 1.65;
  color: var(--text-secondary);
}
.account-panel :deep(.controls) {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.account-panel :deep([role='switch']::before) {
  content: '';
  position: absolute;
  inset: -12px -4px;
}
@container (width < 580px) {
  .account-panel :deep(.record) {
    flex-direction: column;
    align-items: stretch;
    background: var(--bg-surface);
    border: 1px solid var(--border-default);
    border-radius: var(--radius-md);
    padding: 12px;
    margin-top: 12px;
  }
  .account-panel :deep(button:not([role='switch'])) {
    min-height: 44px;
    min-width: 44px;
  }
  .account-panel :deep(input),
  .account-panel :deep(select) {
    min-height: 44px;
    font-size: 16px;
  }
}
</style>
