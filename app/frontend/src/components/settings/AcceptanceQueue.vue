<script setup lang="ts">
import { computed } from 'vue';
import { ListChecks } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import { harnessLabel } from '@/lib/harnessLabel';
import type { AcceptanceQueueState } from '@/composables/useAcceptanceQueue';
import { text } from './acceptanceLabels';

const props = defineProps<{ queue: AcceptanceQueueState; selected: string }>();
defineEmits<{ open: [target: string] }>();
const name = (scope: string) => (scope === 'all' ? '批量验收' : harnessLabel(scope));
const progress = computed(() => {
  const { queued, entries } = props.queue;
  const waiting = queued.filter(({ item }) => item.stage === 'needs_choice').length;
  const pending = queued.filter(({ item }) => item.stage === 'queued').length;
  const running = queued.length - pending - waiting;
  const done = entries.length - queued.length;
  return [
    running && running + ' 项进行中',
    pending && pending + ' 项排队中',
    waiting && waiting + ' 项待确认',
    done && done + ' 项已结束',
  ]
    .filter(Boolean)
    .join(' · ');
});
</script>

<template>
  <section
    v-if="queue.queued.length || queue.starting.size || queue.errors.size"
    aria-label="验收队列"
    class="space-y-1 rounded-xl bg-[var(--bg-subtle)] px-3 py-2 text-xs"
  >
    <div class="flex flex-wrap items-center gap-x-2 gap-y-1">
      <span class="flex items-center gap-2 font-medium"><ListChecks :size="15" />验收队列</span>
      <span aria-live="polite" class="text-[var(--text-secondary)]">{{ progress }}</span>
      <Button
        v-if="selected !== 'all' && queue.queued.length"
        size="xs"
        variant="ghost"
        @click="$emit('open', 'all')"
        >查看进度</Button
      >
    </div>
    <p v-for="id in queue.starting" :key="id">正在加入队列 · {{ name(id) }}</p>
    <template v-if="selected !== 'all'">
      <div
        v-for="entry in queue.queued"
        :key="entry.item.id"
        class="flex flex-wrap items-center gap-x-2"
      >
        <Button
          size="xs"
          variant="ghost"
          :aria-pressed="selected === entry.item.harness_id"
          @click="$emit('open', entry.item.harness_id)"
          >{{ name(entry.item.harness_id) }}</Button
        >
        <span class="text-[var(--text-secondary)]">{{ text(entry.item.stage) }}</span>
        <Button
          v-if="selected !== entry.item.harness_id && queue.cancellable(entry.item)"
          size="xs"
          variant="ghost"
          :aria-label="'取消 ' + name(entry.item.harness_id) + ' 验收'"
          :disabled="queue.changing.has(entry.item.id)"
          @click="queue.cancel(entry)"
          >取消</Button
        >
      </div>
    </template>
    <p
      v-for="[id, error] in queue.errors"
      :key="id"
      role="alert"
      class="text-[var(--status-danger)]"
    >
      {{ id === 'restore' ? '' : name(id) + ' · ' }}{{ error }}
    </p>
  </section>
</template>
