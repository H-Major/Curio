<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';

const tr = useDisplayText();

defineProps<{ workDir?: string }>();

const diffLines = [
  { kind: 'ctx', num: '11', text: '   })' },
  { kind: 'del', num: '12', text: '-  return res.json()' },
  { kind: 'add', num: '12', text: '+  return current === seq' },
  { kind: 'add', num: '13', text: '+    ? res.json()' },
  { kind: 'add', num: '14', text: '+    : null' },
  { kind: 'ctx', num: '15', text: ' }' },
];
</script>

<template>
  <div class="mb-3 rounded-lg border border-[var(--border-default)] bg-[var(--bg-surface)] p-2.5">
    <div class="flex items-center justify-between gap-2">
      <span class="font-medium text-[var(--text-primary)]">feat/search-debounce</span>
      <span
        class="rounded bg-[var(--accent-primary-soft)] px-1.5 py-0.5 text-[11px] text-[var(--accent-primary)]"
      >
        {{ tr('当前工作树') }}
      </span>
    </div>
    <p class="mt-1 truncate text-[11px] text-[var(--text-muted)]">{{ workDir }}</p>
  </div>
  <p class="mb-1.5 font-medium text-[var(--text-secondary)]">{{ tr('已修改（2）') }}</p>
  <ul class="mb-3 space-y-1">
    <li class="flex items-center justify-between rounded-md bg-[var(--bg-subtle)] px-2 py-1.5">
      <span class="truncate font-mono text-[11px]">src/search.ts</span>
      <span class="shrink-0 font-mono text-[11px] text-[var(--status-success)]"
        >+3 <span class="text-[var(--status-danger)]">-1</span></span
      >
    </li>
    <li
      class="flex items-center justify-between rounded-md px-2 py-1.5 text-[var(--text-secondary)]"
    >
      <span class="truncate font-mono text-[11px]">tests/search.test.ts</span>
      <span class="shrink-0 font-mono text-[11px] text-[var(--status-success)]">+6</span>
    </li>
  </ul>
  <div
    class="overflow-hidden rounded-lg border border-[var(--border-default)] bg-[var(--bg-surface)] font-mono text-[11px]"
  >
    <div class="border-b border-[var(--border-default)] px-2.5 py-1.5 text-[var(--text-secondary)]">
      src/search.ts
    </div>
    <div class="space-y-0.5 py-1.5">
      <div
        v-for="(line, i) in diffLines"
        :key="i"
        :style="{ '--step': i }"
        class="diff-line flex gap-2 px-2 py-0.5 whitespace-pre-wrap break-all"
        :class="{
          'bg-[var(--status-success-soft)] text-[var(--status-success)]': line.kind === 'add',
          'bg-[var(--status-danger-soft)] text-[var(--status-danger)]': line.kind === 'del',
          'text-[var(--text-secondary)]': line.kind === 'ctx',
        }"
      >
        <span class="w-4 shrink-0 text-right text-[var(--text-muted)] select-none">{{
          line.num
        }}</span>
        <span>{{ line.text }}</span>
      </div>
    </div>
  </div>
</template>
