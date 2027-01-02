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
const scale = computed(() =>
  Math.min(1, Math.max(1, width.value) / (width.value < 690 ? 712 : 970)),
);
const { scene, pointer } = usePreviewTour(
  stage,
  () => props.playing && ready.value,
  () => 'agents',
);
</script>

<template>
  <div ref="stage" class="exchange">
    <div class="screen-crop" :style="{ '--preview-scale': scale }">
      <div
        class="computer"
        :class="{
          follow:
            width < 690 &&
            !scene.selectingChat &&
            (scene.dragging || scene.reference || scene.asked),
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
  box-sizing: content-box;
  height: min(560px, calc(850px * var(--preview-scale)));
  overflow: hidden;
  margin-inline: calc(-1 * var(--gutter));
  padding: 10px var(--gutter);
  mask-image: linear-gradient(transparent 39px, #0002 47px, black 74px);
}
.computer {
  /* Keep the iframe viewport at desktop size. WebKit also shrinks it under CSS zoom. */
  width: max(970px, 100% / var(--preview-scale));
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
  transform: translateX(-260px);
}
</style>
