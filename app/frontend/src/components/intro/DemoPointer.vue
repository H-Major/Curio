<script setup lang="ts">
import { computed } from 'vue';
import { MousePointer2 } from 'lucide-vue-next';
import SessionTag from '../workspace/SessionTag.vue';
import { useDisplayText } from '@/lib/displayText';
import { stories, type StoryId } from './conversation';
import type { TourPointer } from './tour';

const props = defineProps<{ pointer: TourPointer; dragging?: boolean; story?: StoryId }>();
const remote = computed(() => stories[props.story ?? 'preview'].remote);
const tr = useDisplayText();
</script>

<template>
  <span
    v-if="pointer.target"
    class="pointer"
    :style="{ ...pointer.position, '--travel': pointer.travelMs + 'ms' }"
    :class="{ pressing: pointer.pressing, touching: pointer.touching, dragging }"
  >
    <SessionTag
      v-if="dragging"
      class="drag-label"
      :session="{
        name: tr(remote.sessions[0].title),
        model: remote.sessions[0].model,
        icon_color: remote.icon_color,
      }"
      :expanded="false"
      drag-preview
    />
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
/* Align with the sidebar's 8 px drag hotspot. */
.drag-label {
  position: absolute;
  left: -4px;
  top: 4px;
  translate: 0 -50%;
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
