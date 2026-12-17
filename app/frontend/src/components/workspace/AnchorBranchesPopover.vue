<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted } from 'vue';
import { ArrowUpRight, GitBranch } from 'lucide-vue-next';
import type { AnchorRecord } from '@/types/api';

const props = defineProps<{
  anchors: AnchorRecord[];
  rect: { top: number; left: number; width: number; height: number };
}>();

const emit = defineEmits<{
  'select-branch': [branchId: string];
  close: [];
}>();

const positionStyle = computed(() => {
  const left = Math.max(12, Math.min(window.innerWidth - 280, props.rect.left));
  const below = props.rect.top + props.rect.height + 8;
  const fitsBelow = below + 220 < window.innerHeight;
  const top = fitsBelow ? below : Math.max(12, props.rect.top - 180);
  return {
    left: `${left}px`,
    top: `${top}px`,
  };
});

function onKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape') emit('close');
}

function onMousedown(event: MouseEvent) {
  const target = event.target as HTMLElement | null;
  if (!target?.closest('[data-anchor-popover="true"]')) {
    emit('close');
  }
}

onMounted(() => {
  window.addEventListener('keydown', onKeydown);
  setTimeout(() => {
    window.addEventListener('mousedown', onMousedown);
  }, 0);
});

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKeydown);
  window.removeEventListener('mousedown', onMousedown);
});
</script>

<template>
  <Teleport to="body">
    <div
      data-anchor-popover="true"
      role="dialog"
      aria-label="关联子分支列表"
      class="fixed z-50 w-68 rounded-[var(--radius-lg)] border border-[var(--border-default)] bg-[var(--bg-surface)] p-1.5 shadow-[var(--shadow-popover)]"
      :style="positionStyle"
    >
      <div class="px-2 py-1 text-[11px] font-medium text-[var(--text-muted)]">
        该片段关联 {{ anchors.length }} 个子分支
      </div>
      <div class="max-h-56 space-y-0.5 overflow-y-auto">
        <button
          v-for="anchor in anchors"
          :key="anchor.id"
          type="button"
          class="flex w-full items-start justify-between gap-2 rounded-[var(--radius-sm)] px-2 py-1.5 text-left transition-colors hover:bg-[var(--bg-subtle)]"
          @click="emit('select-branch', anchor.child_branch_id)"
        >
          <div class="min-w-0 flex-1">
            <div class="flex items-center gap-1.5 text-xs font-medium text-[var(--text-primary)]">
              <GitBranch :size="13" :stroke-width="1.75" class="shrink-0 text-[var(--accent-primary)]" />
              <span class="truncate">{{ anchor.child_branch_title }}</span>
            </div>
            <p v-if="anchor.kind !== 'answer'" class="mt-0.5 truncate text-[11px] text-[var(--text-secondary)]">
              “{{ anchor.exact_text }}”
            </p>
          </div>
          <ArrowUpRight :size="14" :stroke-width="1.75" class="mt-0.5 shrink-0 text-[var(--text-muted)]" />
        </button>
      </div>
    </div>
  </Teleport>
</template>
