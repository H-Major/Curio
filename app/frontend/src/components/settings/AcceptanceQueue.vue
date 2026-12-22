<script setup lang="ts">
import { ListChecks } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import { harnessLabel } from '@/lib/harnessLabel';
import type { Job } from '@/composables/useAcceptance';
import { pendingStage, type AcceptanceQueueState } from '@/composables/useAcceptanceQueue';

defineProps<{ queue: AcceptanceQueueState; selected: string }>();
defineEmits<{ open: [target: string] }>();
const name = (scope: string) => (scope === 'all' ? '批量验收' : harnessLabel(scope));
function progress(job: Job) {
  const queued = job.items.filter((item) => item.stage === 'queued').length;
  const waiting = job.items.filter((item) => item.stage === 'needs_choice').length;
  const done = job.items.filter((item) => !pendingStage(item.stage)).length;
  const running = job.items.length - queued - waiting - done;
  return [
    done && done + ' 项已结束',
    running && running + ' 项进行中',
    queued && queued + ' 项排队中',
    waiting && waiting + ' 项待确认',
  ]
    .filter(Boolean)
    .join(' · ');
}
</script>

<template>
  <section
    v-if="queue.active.length || queue.starting || queue.error"
    aria-label="验收队列"
    class="space-y-1 rounded-xl bg-[var(--bg-subtle)] px-3 py-2 text-xs"
  >
    <div class="flex items-center gap-2 font-medium"><ListChecks :size="15" />验收队列</div>
    <div aria-live="polite">
      <p v-if="queue.starting">正在创建任务 · {{ name(queue.starting) }}</p>
      <div v-for="job in queue.active" :key="job.id" class="flex flex-wrap items-center gap-x-2">
        <span>{{ name(queue.scope(job)) }}</span>
        <span class="text-[var(--text-secondary)]">{{ progress(job) }}</span>
        <Button
          v-if="queue.scope(job) !== selected"
          variant="ghost"
          size="xs"
          @click="$emit('open', queue.scope(job))"
          >查看进度</Button
        >
      </div>
    </div>
    <p v-if="queue.error" role="alert" class="text-[var(--status-danger)]">{{ queue.error }}</p>
  </section>
</template>
