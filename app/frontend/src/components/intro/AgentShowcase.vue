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
const zoom = computed(() =>
  Math.min(1, Math.max(1, width.value) / (width.value < 690 ? 712 : 970)),
);
const { scene, pointer } = usePreviewTour(
  stage,
  () => props.playing && ready.value,
  () => 'paging',
);
</script>

<template>
  <div ref="stage" class="exchange">
    <div class="screen-crop">
      <div
        class="computer"
        :style="{
          zoom,
          width: Math.max(970, width / zoom) + 'px',
          height: Math.min(850, 560 / zoom) + 'px',
        }"
        :class="{
          follow:
            width < 690 &&
            !scene.selectingChat &&
            (scene.dragging || scene.reference || scene.asked),
        }"
      >
        <DemoWorkspace :scene="scene" paging @ready="ready = true" />
      </div>
    </div>
    <DemoPointer :pointer="pointer" :dragging="scene.dragging" />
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
  overflow: hidden;
  margin-inline: calc(-1 * var(--gutter));
  padding: 10px var(--gutter);
  mask-image: linear-gradient(transparent 39px, #0002 47px, black 74px);
}
.computer {
  height: clamp(450px, 100svh - 108px, 600px);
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
    transition: translate 340ms var(--ease-standard);
  }
}
.follow {
  translate: -260px;
}
</style>
