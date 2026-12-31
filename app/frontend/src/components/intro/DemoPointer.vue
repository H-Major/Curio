<script setup lang="ts">
import { MousePointer2 } from 'lucide-vue-next';
import ModelIcon from '../ui/ModelIcon.vue';
import { useDisplayText } from '@/lib/displayText';
import { apiProject, backend } from './conversation';
import type { TourPointer } from './tour';

defineProps<{ pointer: TourPointer; dragging?: boolean }>();
const tr = useDisplayText();
</script>

<template>
  <span
    v-if="pointer.target"
    class="pointer"
    :style="{ ...pointer.position, '--travel': pointer.travelMs + 'ms' }"
    :class="{ pressing: pointer.pressing, touching: pointer.touching, dragging }"
  >
    <span v-if="dragging" class="drag-label" :style="apiProject.color">
      <ModelIcon :model="backend.model" :size="17" />
      <span class="truncate">{{ tr(backend.title) }}</span>
    </span>
    <MousePointer2
      v-if="!pointer.touching"
      :size="25"
      class="fill-white stroke-black drop-shadow-md"
    />
  </span>
</template>

<style scoped>
.pointer {
  position: absolute;
  z-index: 4;
  translate: -4px -4px;
  transition:
    left var(--travel) ease-in-out,
    top var(--travel) ease-in-out,
    scale 0.16s;
}
.dragging {
  transition:
    left var(--travel) cubic-bezier(0.22, 0.65, 0.3, 1),
    top var(--travel) cubic-bezier(0.58, 0.08, 0.45, 1);
}
/* Match the project tint in BranchTreeNode and its 8 px drag hotspot. */
.dark .drag-label {
  --tint: var(--folder-dark);
}
.drag-label {
  --tint: var(--folder-light);
  position: absolute;
  left: -4px;
  top: 4px;
  translate: 0 -50%;
  width: max-content;
  display: flex;
  align-items: center;
  gap: 8px;
  max-width: min(20rem, 80vw);
  padding: 10px 18px;
  border-radius: 16px;
  background: linear-gradient(
    105deg,
    color-mix(in srgb, var(--tint) 35%, var(--bg-surface) 50%),
    color-mix(in srgb, var(--tint) 15%, var(--bg-surface) 55%)
  );
  mask:
    linear-gradient(to right, transparent, black 18px, black calc(100% - 18px), transparent),
    linear-gradient(transparent, black 10px, black calc(100% - 10px), transparent);
  mask-composite: intersect;
  color: var(--text-primary);
  font-size: 14px;
  line-height: 20px;
  font-weight: 500;
}
.touching {
  width: 22px;
  height: 22px;
  translate: -50% -50%;
  border: 1px solid white;
  border-radius: 50%;
  background: #ffffff40;
  opacity: 0;
  transition:
    opacity 0.16s,
    scale 0.16s;
}
.pressing {
  scale: 0.78;
  opacity: 1;
}
.pressing::after {
  content: '';
  position: absolute;
  inset: -10px;
  border: 2px solid #ffffffaa;
  border-radius: 50%;
}
</style>
