<script setup lang="ts">
import { ref } from 'vue';
import { ArrowUpLeft, ChevronDown, ChevronUp, Quote } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import type { BranchSourceInfo } from '@/types/api';

defineProps<{
  source: BranchSourceInfo;
}>();

const emit = defineEmits<{
  'jump-parent': [source: BranchSourceInfo];
}>();

const expanded = ref(false);
</script>

<template>
  <section
    aria-label="来源锚点"
    class="shrink-0 border-b border-[var(--border-default)] bg-[var(--bg-surface)]/90 px-4 py-2"
  >
    <div
      class="mx-auto flex w-full flex-col gap-2"
      style="max-width: var(--reading-max-width)"
    >
      <div class="flex items-center justify-between gap-2">
        <div class="flex min-w-0 flex-1 items-center gap-2 text-xs">
          <Quote :size="14" :stroke-width="1.75" class="shrink-0 text-[var(--anchor-line)]" />
          <span class="shrink-0 font-medium text-[var(--text-secondary)]">
            源自「{{ source.parent_branch_title }}」
          </span>
          <span class="text-[var(--text-muted)]">·</span>
          <span
            v-if="!expanded"
            class="min-w-0 flex-1 truncate text-[var(--text-primary)]"
            :title="source.anchor.exact_text"
          >
            “{{ source.anchor.exact_text }}”
          </span>
          <span v-else class="text-[var(--text-muted)]">完整引文已展开</span>
        </div>

        <div class="flex shrink-0 items-center gap-1.5">
          <Button
            variant="ghost"
            size="xs"
            @click="expanded = !expanded"
          >
            <ChevronUp v-if="expanded" :size="13" :stroke-width="1.75" />
            <ChevronDown v-else :size="13" :stroke-width="1.75" />
            {{ expanded ? '收起引文' : '展开完整引文' }}
          </Button>
          <Button
            variant="subtle"
            size="xs"
            @click="emit('jump-parent', source)"
          >
            <ArrowUpLeft :size="13" :stroke-width="1.75" />
            跳回父分支
          </Button>
        </div>
      </div>

      <blockquote
        v-if="expanded"
        class="rounded-[var(--radius-md)] border-l-2 border-[var(--anchor-line)] bg-[var(--bg-subtle)] px-3 py-2 text-xs leading-relaxed whitespace-pre-wrap text-[var(--text-primary)]"
      >
        {{ source.anchor.exact_text }}
      </blockquote>
    </div>
  </section>
</template>
