<script setup lang="ts">
import { computed, ref } from 'vue';
import DemoPointer from './DemoPointer.vue';
import DemoWorkspace from './DemoWorkspace.vue';
import { useCameraWidth } from './tour';
import { usePreviewTour } from './previewTour';

const props = defineProps<{ playing: boolean }>();
const ready = ref(false);
const stage = ref<HTMLElement>();
const width = useCameraWidth(stage);
const narrow = computed(() => width.value < 690);
// On phones, fit the conversation alone and pan to the sidebar for chat selection.
const scale = computed(() => Math.min(1, Math.max(1, width.value) / (narrow.value ? 432 : 840)));
const { scene, pointer } = usePreviewTour(
  stage,
  () => props.playing && ready.value,
  () => 'agents',
);
</script>

<template>
  <div ref="stage" class="exchange">
    <div class="screen-crop" :class="{ narrow }" :style="{ '--preview-scale': scale }">
      <div
        class="computer"
        :class="{
          follow:
            narrow && !scene.selectingChat && (scene.dragging || scene.reference || scene.asked),
        }"
      >
        <DemoWorkspace :scene="scene" story="agents" @ready="ready = true" />
      </div>
    </div>
    <DemoPointer story="agents" :pointer="pointer" :dragging="scene.dragging" />
  </div>
</template>

<style scoped>
.exchange {
  position: relative;
  --gutter: 7cqi;
  margin-inline: var(--gutter);
}
.screen-crop {
  /* Include the frame in the fade without moving the pointer's origin. */
  --pan: 0px;
  box-sizing: content-box;
  height: min(560px, calc(620px * var(--preview-scale)));
  overflow: hidden;
  margin-inline: calc(-1 * var(--gutter));
  padding: 10px var(--gutter);
  mask-image: linear-gradient(transparent 39px, #0002 47px, black min(74px, 17cqi));
}
.narrow {
  /* Move the whole 260px sidebar beyond the left gutter when reading messages. */
  --pan: calc(260px + var(--gutter) / var(--preview-scale));
}
.computer {
  /* Leave room for the sidebar outside the shot. Scale only after iframe layout. */
  width: calc(100% / var(--preview-scale) + var(--pan));
  height: calc(100% / var(--preview-scale));
  transform-origin: top left;
  scale: var(--preview-scale);
  display: flex;
  overflow: hidden;
  border: 1px solid var(--brand-screen-border);
  border-radius: 20px;
  background: var(--bg-canvas);
  box-shadow: var(--brand-screen-shadow);
}

@container (width < 960px) {
  .exchange {
    --gutter: 3cqi;
  }
}
@media (prefers-reduced-motion: no-preference) {
  .exchange:has(.follow) {
    --rail-slide-ms: 340;
  }
  .computer {
    transition: transform 340ms var(--ease-standard);
  }
}
.follow {
  transform: translateX(calc(-1 * var(--pan)));
}
</style>
