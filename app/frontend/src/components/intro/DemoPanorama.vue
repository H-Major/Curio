<script setup lang="ts">
import { onMounted, ref } from 'vue';
import { X } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import PanoramaIcon from '@/components/workspace/PanoramaIcon.vue';
import type { BranchNodeSummary } from '@/types/api';

defineProps<{ root: BranchNodeSummary; branches: BranchNodeSummary[]; currentId?: string }>();
const emit = defineEmits<{ close: []; select: [id: string] }>();
const dialog = ref<HTMLElement>();
onMounted(() => dialog.value?.querySelector('button')?.focus({ preventScroll: true }));
</script>

<template>
  <section
    ref="dialog"
    role="dialog"
    aria-label="对话全景图"
    class="curio-panorama-grid absolute inset-0 z-20 grid place-items-center p-4"
  >
    <div class="absolute inset-x-3 top-3 flex items-center justify-between gap-3">
      <div
        class="flex min-w-0 items-center gap-2 rounded-xl border border-[var(--border-default)] bg-[var(--bg-surface)] px-3 py-2 text-xs shadow-[var(--shadow-popover)]"
      >
        <PanoramaIcon class="h-4 w-5 shrink-0 text-[var(--accent-primary)]" />
        <span class="truncate font-semibold">{{ root.title }}</span>
        <span class="shrink-0 text-[var(--text-muted)]">{{ branches.length + 1 }} 个分支</span>
      </div>
      <Button
        variant="secondary"
        size="icon"
        class="rounded-full"
        aria-label="返回对话"
        @click="emit('close')"
        ><X :size="17"
      /></Button>
    </div>
    <div class="grid w-full max-w-md grid-cols-[1fr_16%_1fr] items-center">
      <button class="node" :aria-current="currentId === root.id" @click="emit('select', root.id)">
        {{ root.title }}
      </button>
      <!-- The guided example has one root and one or two direct branches. -->
      <svg
        viewBox="0 0 64 80"
        preserveAspectRatio="none"
        class="h-20 w-full text-[var(--accent-primary)]"
        aria-hidden="true"
      >
        <path
          :d="branches.length === 1 ? 'M0 40H64' : 'M0 40C36 40 28 1 64 1M0 40C36 40 28 79 64 79'"
          stroke="currentColor"
          stroke-width="1.8"
          fill="none"
          vector-effect="non-scaling-stroke"
        />
      </svg>
      <div class="grid gap-8">
        <button
          v-for="node in branches"
          :key="node.id"
          class="node"
          :aria-current="currentId === node.id"
          @click="emit('select', node.id)"
        >
          {{ node.title }}
        </button>
      </div>
    </div>
  </section>
</template>

<style scoped>
.node {
  cursor: pointer;
  height: 48px;
  padding: 0 10px;
  border: 1px solid var(--border-default);
  border-radius: var(--radius-lg);
  background: var(--bg-surface);
  box-shadow: var(--shadow-bubble);
  font-size: 12px;
  font-weight: 500;
}
.node:hover,
.node[aria-current='true'] {
  border-color: var(--accent-primary);
  box-shadow:
    0 0 0 3px var(--accent-primary-soft),
    var(--shadow-popover);
}
</style>
