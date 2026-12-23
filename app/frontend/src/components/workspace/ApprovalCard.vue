<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue';
import { Clock, ShieldAlert } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import type { PendingApproval } from '@/types/api';

const props = defineProps<{
  approval: PendingApproval;
  submitting?: boolean;
  readonly?: boolean;
}>();

const emit = defineEmits<{
  reply: [decision: 'allow_once' | 'deny'];
}>();

const nowMs = ref(Date.now());
let timer: ReturnType<typeof setInterval> | null = null;

const remainingSeconds = computed(() => {
  const expiresMs = new Date(props.approval.expires_at).getTime();
  if (Number.isNaN(expiresMs)) return 0;
  return Math.max(0, Math.ceil((expiresMs - nowMs.value) / 1000));
});

const isExpired = computed(() => remainingSeconds.value <= 0);

onMounted(() => {
  timer = setInterval(() => {
    nowMs.value = Date.now();
  }, 500);
});

onBeforeUnmount(() => {
  if (timer) {
    clearInterval(timer);
    timer = null;
  }
});
</script>

<template>
  <div
    role="region"
    aria-label="操作确认"
    class="rounded-[var(--radius-xl)] border border-[var(--status-warning)]/45 bg-[var(--bg-surface)] px-4 py-3 shadow-[var(--shadow-popover)]"
  >
    <div class="flex flex-wrap items-start justify-between gap-3">
      <div class="flex min-w-0 flex-1 items-start gap-2.5">
        <div
          class="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-[var(--status-warning-soft)] text-[var(--status-warning)]"
        >
          <ShieldAlert :size="17" :stroke-width="1.75" />
        </div>
        <div class="min-w-0 flex-1">
          <div class="flex flex-wrap items-center gap-2">
            <h3 class="text-sm font-semibold text-[var(--text-primary)]">
              AI 请求执行操作：{{ approval.capability }}
            </h3>
            <span
              class="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium"
              :class="
                isExpired
                  ? 'bg-[var(--status-danger-soft)] text-[var(--status-danger)]'
                  : 'bg-[var(--status-warning-soft)] text-[var(--status-warning)]'
              "
              data-testid="approval-countdown"
            >
              <Clock :size="12" :stroke-width="1.75" />
              {{ isExpired ? '已超时（已自动拒绝）' : `剩余 ${remainingSeconds} 秒` }}
            </span>
          </div>
          <p class="mt-1 text-xs leading-relaxed text-[var(--text-secondary)]">
            {{
              approval.description ||
              '为了安全，此类操作每次都需要你手动确认；超时或断网会自动拒绝。'
            }}
          </p>
        </div>
      </div>

      <div class="flex shrink-0 items-center gap-2">
        <Button
          variant="outline"
          size="sm"
          :disabled="readonly || isExpired || submitting"
          @click="emit('reply', 'deny')"
        >
          拒绝
        </Button>
        <Button
          variant="default"
          size="sm"
          :disabled="readonly || isExpired || submitting"
          @click="emit('reply', 'allow_once')"
        >
          仅本次允许
        </Button>
      </div>
    </div>
  </div>
</template>
