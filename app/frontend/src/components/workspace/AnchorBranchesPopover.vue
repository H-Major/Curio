<script setup lang="ts">
import { useLayer } from '@/remote/controller';
const machineLayer=useLayer();
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { ArrowUpRight, GitBranch } from 'lucide-vue-next';
import { computeFloatingCardPosition } from '@/lib/floatingPosition';
import type { AnchorRecord } from '@/types/api';

const props = defineProps<{
  anchors: AnchorRecord[];
  rect: { top: number; left: number; width: number; height: number };
}>();

const emit = defineEmits<{
  'select-branch': [branchId: string];
  close: [];
}>();

const popoverRef = ref<HTMLElement | null>(null);
const measuredSize = ref<{ width: number; height: number }>({ width: 272, height: 180 });

function measure() {
  const el = popoverRef.value;
  if (!el) return;
  const rect = el.getBoundingClientRect();
  if (rect.width > 0 && rect.height > 0) {
    measuredSize.value = { width: rect.width, height: rect.height };
  }
}

const positionStyle = computed(() => {
  const vw = typeof window !== 'undefined' ? window.innerWidth : 1280;
  const vh = typeof window !== 'undefined' ? window.innerHeight : 800;
  const pos = computeFloatingCardPosition(props.rect, measuredSize.value, { width: vw, height: vh }, {
    gap: 8,
    margin: 12,
  });
  return {
    left: `${pos.left}px`,
    top: `${pos.top}px`,
  };
});

watch(
  () => [props.anchors.length, props.rect],
  () => {
    void nextTick(measure);
  },
);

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
  void nextTick(measure);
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
  <Teleport :to="machineLayer">
    <Transition name="curio-popover" appear>
      <div
        ref="popoverRef"
        data-anchor-popover="true"
        role="dialog"
        aria-label="相关分支列表"
        class="fixed z-50 w-68 rounded-[var(--radius-lg)] border border-[var(--border-default)] bg-[var(--bg-surface)] p-1.5 shadow-[var(--shadow-popover)]"
        :style="positionStyle"
      >
        <div class="px-2 py-1 text-[11px] font-medium text-[var(--text-muted)]">
          从这里新建了 {{ anchors.length }} 个分支
        </div>
        <div class="max-h-56 space-y-0.5 overflow-y-auto">
          <button
            v-for="anchor in anchors"
            :key="anchor.id"
            type="button"
            class="flex w-full cursor-pointer items-start justify-between gap-2 rounded-[var(--radius-sm)] px-2 py-1.5 text-left transition-colors hover:bg-[var(--bg-subtle)]"
            @click="emit('select-branch', anchor.child_branch_id)"
          >
            <div class="min-w-0 flex-1">
              <div class="flex items-center gap-1.5 text-xs font-medium text-[var(--text-primary)]">
                <GitBranch :size="13" :stroke-width="1.75" class="shrink-0 text-[var(--text-secondary)]" />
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
    </Transition>
  </Teleport>
</template>
