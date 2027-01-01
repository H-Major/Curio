<script setup lang="ts">
import { useLayer } from '@/remote/controller';
const machineLayer=useLayer();
import { AlertTriangle, CheckCircle2, Info, X, XCircle } from 'lucide-vue-next';
import { dismissToast, useToasts } from '@/lib/toast';

const toasts = useToasts();
</script>

<template>
  <Teleport :to="machineLayer">
    <TransitionGroup
      name="curio-toast"
      tag="div"
      aria-live="polite"
      class="curio-toasts pointer-events-none fixed right-4 bottom-4 z-[90] flex max-w-sm flex-col gap-2"
    >
      <div
        v-for="item in toasts.items"
        :key="item.id"
        class="pointer-events-auto flex items-start gap-2.5 rounded-[var(--radius-lg)] border bg-[var(--bg-surface)] px-3.5 py-2.5 text-sm shadow-[var(--shadow-popover)]"
        :class="{
          'border-[var(--border-default)]': item.variant === 'info' || item.variant === 'neutral',
          'border-[var(--status-success)]/45': item.variant === 'success',
          'border-[var(--status-warning)]/45': item.variant === 'warning',
          'border-[var(--status-danger)]/50': item.variant === 'danger',
        }"
      >
        <CheckCircle2
          v-if="item.variant === 'success'"
          :size="16"
          :stroke-width="1.75"
          class="mt-0.5 shrink-0 text-[var(--status-success)]"
        />
        <AlertTriangle
          v-else-if="item.variant === 'warning'"
          :size="16"
          :stroke-width="1.75"
          class="mt-0.5 shrink-0 text-[var(--status-warning)]"
        />
        <XCircle
          v-else-if="item.variant === 'danger'"
          :size="16"
          :stroke-width="1.75"
          class="mt-0.5 shrink-0 text-[var(--status-danger)]"
        />
        <Info
          v-else
          :size="16"
          :stroke-width="1.75"
          class="mt-0.5 shrink-0"
          :class="
            item.variant === 'neutral'
              ? 'text-[var(--text-secondary)]'
              : 'text-[var(--text-secondary)]'
          "
        />
        <div class="min-w-0 flex-1">
          <p
            :class="
              item.variant === 'neutral'
                ? 'text-[var(--text-secondary)]'
                : 'font-medium text-[var(--text-primary)]'
            "
          >
            {{ item.title }}
          </p>
          <p v-if="item.description" class="mt-0.5 text-xs text-[var(--text-secondary)]">
            {{ item.description }}
          </p>
        </div>
        <button
          type="button"
          class="inline-flex h-5 w-5 shrink-0 cursor-pointer items-center justify-center rounded-[var(--radius-sm)] text-[var(--text-muted)] transition-colors hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]"
          aria-label="关闭通知"
          @click="dismissToast(item.id)"
        >
          <X :size="14" :stroke-width="1.75" />
        </button>
      </div>
    </TransitionGroup>
  </Teleport>
</template>

<style>
/* 对话页的右下角留给发送和停止。通知放在顶栏下方，避开居中的撤销提示。 */
body:has(.composer-box) .curio-toasts {
  top: var(--workspace-overlay-top);
  bottom: auto;
  max-width: min(24rem, 100vw - 2rem);
}
</style>
