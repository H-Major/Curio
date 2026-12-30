<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';

import { onMounted, ref } from 'vue';
import { X } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import PanoramaIcon from '@/components/workspace/PanoramaIcon.vue';
import type { BranchNodeSummary } from '@/types/api';

const tr = useDisplayText();

defineProps<{ root: BranchNodeSummary; branches: BranchNodeSummary[]; currentId?: string }>();
const emit = defineEmits<{ close: []; select: [id: string] }>();
const dialog = ref<HTMLElement>();
onMounted(() => dialog.value?.querySelector('button')?.focus({ preventScroll: true }));
</script>

<template>
  <section
    ref="dialog"
    role="dialog"
    :aria-label="tr('对话全景图')"
    class="curio-panorama-grid absolute inset-0 z-20 grid place-items-center p-4"
  >
    <div class="absolute inset-x-3 top-3 flex items-center justify-between gap-3">
      <div
        class="flex min-w-0 items-center gap-2 rounded-xl border border-[var(--border-default)] bg-[var(--bg-surface)] px-3 py-2 text-xs shadow-[var(--shadow-popover)]"
      >
        <PanoramaIcon class="h-4 w-5 shrink-0 text-[var(--accent-primary)]" />
        <span class="truncate font-semibold">{{ tr(root.title) }}</span>
        <span class="shrink-0 text-[var(--text-muted)]">{{ branches.length + 1 }} {{ tr('个分支') }}</span>
      </div>
      <Button
        variant="secondary"
        size="icon"
        class="rounded-full"
        :aria-label="tr('返回对话')"
        @click="emit('close')"
        ><X :size="17"
      /></Button>
    </div>
    <div
      class="grid w-full max-w-md items-center"
      :class="branches.length ? 'grid-cols-[1fr_16%_1fr]' : 'justify-center'"
    >
      <button class="node" :aria-current="currentId === root.id" @click="emit('select', root.id)">
        {{ tr(root.title) }}
      </button>
      <svg
        v-if="branches.length"
        :viewBox="`0 0 64 ${branches.length * 80}`"
        preserveAspectRatio="none"
        class="w-full text-[var(--accent-primary)]"
        :style="{ height: branches.length * 80 + 'px' }"
        aria-hidden="true"
      >
        <path
          v-for="(node, i) in branches"
          :key="node.id"
          :d="`M0 ${branches.length * 40} C36 ${branches.length * 40} 28 ${i * 80 + 40} 64 ${i * 80 + 40}`"
          stroke="currentColor"
          stroke-width="1.8"
          fill="none"
          vector-effect="non-scaling-stroke"
        />
      </svg>
      <div v-if="branches.length" class="grid gap-8">
        <button
          v-for="node in branches"
          :key="node.id"
          :data-tour-node="node.id"
          class="node"
          :aria-current="currentId === node.id"
          @click="emit('select', node.id)"
        >
          {{ tr(node.title) }}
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
